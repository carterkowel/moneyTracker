"""
Demo Bank, the live demo's fictional bank. It hands out statements of the
demo's simulated spending as CSV files, to download and then import like a
statement from a real bank.

Each file ends with a signature, an HMAC of everything above it, so the demo
only takes files Demo Bank made: nobody can put their own statements, or
anything else, on the demo's server.

Statements close on the 15th. A new sandbox starts with the data up to a
closing date at least two weeks back, so there's always some spending left
to import.
"""
import csv
import datetime as dt
import hashlib
import hmac
import io
import os
import secrets
import threading
from dataclasses import dataclass

from config import settings
from . import generator

FIRST_LINE = "Demo Bank statement: made-up data from the moneyTracker demo"
CLOSING_DAY = 15
LEFT_TO_IMPORT = 14  # a new sandbox's data stops at least this many days before today
STATEMENTS_OFFERED = 4
SECRET_FILE = "demo-bank.key"
SIGNATURE = b"\nSignature,"

_secret = None
_secret_lock = threading.Lock()


class BankError(ValueError):
    """A file that isn't a statement Demo Bank made, or was changed since. The message is shown as is."""


@dataclass(frozen=True)
class Period:
    """One statement's dates. `through` is the last day in it: the closing date, or yesterday if still open."""
    start: dt.date
    end: dt.date
    through: dt.date

    @property
    def is_open(self):
        return self.through < self.end

    @property
    def key(self):
        return self.end.isoformat()


def last_close(day):
    """The latest closing date on or before `day`."""
    if day.day >= CLOSING_DAY:
        return day.replace(day=CLOSING_DAY)
    return (day.replace(day=1) - dt.timedelta(days=1)).replace(day=CLOSING_DAY)


def _next_close(close):
    return (close.replace(day=28) + dt.timedelta(days=4)).replace(day=CLOSING_DAY)


def starting_data_end(today):
    """The last day of the data a new sandbox starts with."""
    return last_close(today - dt.timedelta(days=LEFT_TO_IMPORT))


def statement_periods(today, count=STATEMENTS_OFFERED):
    """
    The statements on offer, newest first: the open one, if it has a day in
    it yet, then the last few closed ones.
    """
    yesterday = today - dt.timedelta(days=1)
    close = last_close(yesterday)
    periods = []
    if yesterday > close:
        periods.append(Period(close + dt.timedelta(days=1), _next_close(close), yesterday))
    while len(periods) < count:
        start = last_close(close - dt.timedelta(days=1)) + dt.timedelta(days=1)
        periods.append(Period(start, close, close))
        close = start - dt.timedelta(days=1)
    return periods


def find_period(key, today):
    """The statement period on offer with this key (its closing date), or None."""
    return next((p for p in statement_periods(today) if p.key == key), None)


# ---------- Signing ----------

def secret():
    """
    The key statements are signed with: MONEYTRACKER_DEMO_SECRET if set,
    otherwise one made once and kept next to the sandboxes, so statements
    stay valid when the app restarts.
    """
    global _secret
    with _secret_lock:
        if _secret is None:
            configured = os.getenv("MONEYTRACKER_DEMO_SECRET")
            if configured:
                _secret = configured.encode()
            else:
                os.makedirs(settings.SANDBOX_DIR, exist_ok=True)
                path = os.path.join(settings.SANDBOX_DIR, SECRET_FILE)
                try:
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as f:
                        f.write(secrets.token_hex(32))
                except FileExistsError:
                    pass
                with open(path, encoding="ascii") as f:
                    _secret = f.read().strip().encode()
        return _secret


def _sign(body):
    return hmac.new(secret(), body, hashlib.sha256).hexdigest()


# ---------- Statements ----------

def statement_rows(card, period):
    """The transactions on one card's statement, payments included."""
    return generator.transactions(period.start, period.through, card=card, payments=True)


def statement_csv(card, period):
    """
    One card's statement as a signed CSV file.

    Returns:
        bytes
    """
    out = io.StringIO()
    out.write(FIRST_LINE + "\n")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Card", generator.CARDS[card], card])
    writer.writerow(["Period", period.start.isoformat(), period.end.isoformat(), period.through.isoformat()])
    writer.writerow(["Date", "Description", "Amount"])
    for t in statement_rows(card, period):
        writer.writerow([t.date.isoformat(), t.description, f"{t.amount:.2f}"])
    body = out.getvalue().encode("utf-8")
    return body + SIGNATURE[1:] + _sign(body).encode("ascii") + b"\n"


def file_name(card, period):
    return f"demobank-{card.removeprefix('demo_')}-{period.key}.csv"


def is_statement(raw):
    """Whether a file says it's a Demo Bank statement (not whether it really is one)."""
    return raw.lstrip(b"\xef\xbb\xbf").startswith(FIRST_LINE.encode())


def read(raw):
    """
    Read a statement, checking it's one Demo Bank made and unchanged.

    Returns:
        tuple: (card, Period, list of (date, description, amount))

    Raises:
        BankError: If it isn't, or can't be read.
    """
    raw = raw.lstrip(b"\xef\xbb\xbf")
    marker = raw.rfind(SIGNATURE)
    if not is_statement(raw) or marker < 0:
        raise BankError("This isn't a Demo Bank statement.")
    body, signature = raw[:marker + 1], raw[marker + len(SIGNATURE):].strip()
    if not hmac.compare_digest(_sign(body).encode("ascii"), signature):
        raise BankError("This Demo Bank statement was changed after it was downloaded, or comes from "
                        "another copy of the demo. Download it again.")

    try:
        lines = list(csv.reader(io.StringIO(body.decode("utf-8"))))
        card_line, period_line, header, rows = lines[1], lines[2], lines[3], lines[4:]
        card = card_line[2]
        period = Period(*(dt.date.fromisoformat(d) for d in period_line[1:4]))
        if card not in generator.CARDS or header != ["Date", "Description", "Amount"]:
            raise ValueError
        transactions = [(dt.date.fromisoformat(d), description, float(amount)) for d, description, amount in rows]
    except (IndexError, ValueError, UnicodeDecodeError):
        raise BankError("This Demo Bank statement couldn't be read.") from None
    return card, period, transactions


def true_categories(card, period):
    """
    The category each purchase and refund on a statement was made with, so the
    demo can say how many the categorizer got right.

    Returns:
        dict: (date YYYY-MM-DD, description, amount in cents) -> category
    """
    return {(t.date.isoformat(), t.description, int(round(t.amount * 100))): t.category
            for t in generator.transactions(period.start, period.through, card=card)}
