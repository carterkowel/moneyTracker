"""The live demo's pieces: the spending generator, Demo Bank's statements, and the sandboxes."""
import collections
import datetime as dt
import os
import sqlite3
import time

import pytest

from config import settings
from core import merchant
from core.demo import bank, generator, sandbox
from core.parsers import StatementError, parse_statement

TODAY = dt.date(2026, 12, 13)


@pytest.fixture
def demo_folder(tmp_path, monkeypatch):
    """Sandboxes and Demo Bank's key in a temporary folder, with a fresh key."""
    monkeypatch.setattr(settings, "SANDBOX_DIR", str(tmp_path))
    monkeypatch.setattr(bank, "_secret", None)
    monkeypatch.delenv("MONEYTRACKER_DEMO_SECRET", raising=False)
    return tmp_path


# ---------- The generator ----------

def test_a_month_always_comes_out_the_same():
    first = generator.month(2026, 3)
    generator.month.cache_clear()
    assert generator.month(2026, 3) == first
    assert generator.month(2026, 4) != first
    # Whatever range it's asked for as part of
    march = [t for t in generator.transactions(dt.date(2025, 6, 1), TODAY) if t.date.month == 3 and t.date.year == 2026]
    assert march == [t for t in first if t.kind != "payment"]


def test_the_last_18_months():
    assert generator.first_day(TODAY) == dt.date(2025, 6, 1)
    assert generator.first_day(dt.date(2027, 1, 2)) == dt.date(2025, 7, 1)


def year_of_months():
    return {(2026, n): generator.month(2026, n) for n in range(1, 13)}


def test_spending_looks_real():
    months = year_of_months()
    totals = {key: sum(t.amount for t in rows if t.kind != "payment") for key, rows in months.items()}
    assert all(1500 < total < 3600 for total in totals.values()), totals
    assert all(45 <= sum(t.kind == "purchase" for t in rows) <= 110 for rows in months.values())

    everything = [t for rows in months.values() for t in rows]
    by_category = collections.Counter(t.category for t in everything if t.kind == "purchase")
    assert by_category.most_common(2)[0][0] in ("Restaurants", "Groceries")
    assert set(by_category) == {"Groceries", "Restaurants", "Transit", "Rides", "Shopping", "Wellbeing/Health Care",
                                "Recreation/entertainment", "Travel", "Miscellaneous"}

    # Bills on the same day every month, for the same amount until the yearly price rise in October
    netflix = [t for t in everything if t.description == "NETFLIX.COM"]
    assert len(netflix) == 12 and {t.date.day for t in netflix} == {3}
    assert [t.amount for t in netflix] == [20.99] * 9 + [22.99] * 3
    assert [t.amount for t in everything if t.description == "FIDO MOBILE"] == [45.00] * 12

    # Coffee on weekdays, more than on weekends
    coffee = [t for t in everything if "JJ BEAN" in t.description]
    weekdays = sum(t.date.weekday() < 5 for t in coffee)
    assert weekdays / 5 > 2 * (len(coffee) - weekdays) / 2

    # More shopping in December; the summer trip in July
    shopping = {key: sum(t.amount for t in rows if t.category == "Shopping" and t.amount > 0)
                for key, rows in months.items()}
    assert shopping[(2026, 12)] > 1.5 * sum(shopping.values()) / 12
    assert any("SEATTLE WA" in t.description for t in months[(2026, 7)])

    # Refunds of something bought, and a payment on each card every month
    refunds = [t for t in everything if t.kind == "refund"]
    assert refunds and all(t.amount < 0 and t.category == "Shopping" for t in refunds)
    assert all(any(p.description == t.description and p.amount == -t.amount for p in everything) for t in refunds)
    for rows in months.values():
        assert sorted(t.card for t in rows if t.kind == "payment") == sorted(generator.CARDS)


def test_descriptions_are_written_like_banks_print_them():
    rows = [t for rows in year_of_months().values() for t in rows]
    assert any(t.description.startswith("SQ *") for t in rows)
    assert any(t.description.startswith("TST* ") for t in rows)
    assert any("#" in t.description and t.description.endswith(" BC") for t in rows)
    jj_bean = next(t.description for t in rows if "JJ BEAN" in t.description)
    assert merchant.clean(jj_bean) == "JJ BEAN"
    assert merchant.clean(next(t.description for t in rows if t.description.startswith("SAFEWAY"))) == "SAFEWAY"


def test_every_month_brings_new_places():
    seen = set()
    for (year, n), rows in sorted(year_of_months().items()):
        names = {merchant.clean(t.description) for t in rows if t.kind == "purchase"}
        if seen:
            assert len(names - seen) >= 2, (year, n)
        seen |= names


def test_payments_only_on_statements():
    rows = generator.transactions(dt.date(2026, 1, 1), dt.date(2026, 1, 31))
    assert not any(t.kind == "payment" for t in rows)
    with_payments = generator.transactions(dt.date(2026, 1, 1), dt.date(2026, 1, 31), payments=True)
    assert sum(t.kind == "payment" for t in with_payments) == 2
    assert all(t.card == generator.GROCERY for t in
               generator.transactions(dt.date(2026, 1, 1), dt.date(2026, 1, 31), card=generator.GROCERY))


# ---------- Demo Bank ----------

@pytest.mark.parametrize("today, start", [
    (dt.date(2026, 12, 13), dt.date(2026, 11, 15)),
    (dt.date(2026, 12, 28), dt.date(2026, 11, 15)),
    (dt.date(2026, 12, 29), dt.date(2026, 12, 15)),
    (dt.date(2027, 1, 3), dt.date(2026, 12, 15)),
])
def test_the_sandbox_starts_two_weeks_or_more_back(today, start):
    assert bank.starting_data_end(today) == start
    assert 14 <= (today - start).days <= 45


def test_statements_on_offer():
    periods = bank.statement_periods(TODAY)
    assert [(p.start, p.end, p.through) for p in periods] == [
        (dt.date(2026, 11, 16), dt.date(2026, 12, 15), dt.date(2026, 12, 12)),
        (dt.date(2026, 10, 16), dt.date(2026, 11, 15), dt.date(2026, 11, 15)),
        (dt.date(2026, 9, 16), dt.date(2026, 10, 15), dt.date(2026, 10, 15)),
        (dt.date(2026, 8, 16), dt.date(2026, 9, 15), dt.date(2026, 9, 15)),
    ]
    assert periods[0].is_open and not periods[1].is_open

    # The day after a statement closes, there's no open one yet
    periods = bank.statement_periods(dt.date(2026, 12, 16))
    assert (periods[0].start, periods[0].through) == (dt.date(2026, 11, 16), dt.date(2026, 12, 15))
    # Over the new year
    periods = bank.statement_periods(dt.date(2027, 1, 5))
    assert (periods[0].start, periods[0].end, periods[0].through) == \
        (dt.date(2026, 12, 16), dt.date(2027, 1, 15), dt.date(2027, 1, 4))
    assert bank.find_period("2026-12-15", TODAY) == bank.statement_periods(TODAY)[0]
    assert bank.find_period("../../etc", TODAY) is None


def test_a_statement_reads_back(demo_folder):
    period = bank.statement_periods(TODAY)[1]
    raw = bank.statement_csv(generator.EVERYDAY, period)
    assert raw.startswith(bank.FIRST_LINE.encode() + b"\n")
    card, read_period, rows = bank.read(raw)
    expected = bank.statement_rows(generator.EVERYDAY, period)
    assert card == generator.EVERYDAY and read_period == period
    assert rows == [(t.date, t.description, t.amount) for t in expected]
    assert os.path.exists(demo_folder / bank.SECRET_FILE)

    truth = bank.true_categories(generator.EVERYDAY, period)
    purchases = [t for t in expected if t.kind != "payment"]
    assert len(truth) == len({(t.date, t.description, t.amount) for t in purchases})
    assert all(truth[(t.date.isoformat(), t.description, int(round(t.amount * 100)))] == t.category for t in purchases)


def test_only_unchanged_statements_are_taken(demo_folder, monkeypatch):
    raw = bank.statement_csv(generator.GROCERY, bank.statement_periods(TODAY)[1])
    with pytest.raises(bank.BankError, match="changed"):
        bank.read(raw.replace(b"\n2026-", b"\n2025-", 1))
    with pytest.raises(bank.BankError, match="isn't"):
        bank.read(raw[:raw.rfind(b"Signature,")])
    with pytest.raises(bank.BankError, match="isn't"):
        bank.read(b"Date,Description,Amount\n2026-01-01,X,1.00\n")

    # Another copy of the demo, with another key, made it
    monkeypatch.setattr(bank, "_secret", b"another key")
    with pytest.raises(bank.BankError, match="another copy"):
        bank.read(raw)


def test_your_own_data_refuses_demo_statements(demo_folder):
    raw = bank.statement_csv(generator.EVERYDAY, bank.statement_periods(TODAY)[1])
    assert not settings.DEMO_MODE
    with pytest.raises(StatementError, match="made up"):
        parse_statement(raw, "demobank.csv")


# ---------- Sandboxes ----------

def test_the_template(demo_folder):
    path = sandbox.template(TODAY)
    assert path == sandbox.template_path(TODAY) and os.path.dirname(path) == str(demo_folder)
    conn = sqlite3.connect(path)
    try:
        count, first, last, uncategorized = conn.execute(
            "SELECT COUNT(*), MIN(date), MAX(date), SUM(category IS NULL) FROM transactions").fetchone()
        version = conn.execute("SELECT value FROM meta WHERE key = 'labels_version'").fetchone()[0]
        categories = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
        budgets = dict(conn.execute("SELECT name, budget_cents / 100 FROM categories WHERE budget_cents IS NOT NULL"))
        trips = conn.execute("SELECT name, first_day, last_day FROM trips ORDER BY first_day").fetchall()
        gifts = conn.execute("SELECT MIN(t.date), COUNT(*) FROM transaction_tags tt JOIN transactions t "
                             "ON t.id = tt.transaction_id WHERE tt.tag = 'Gifts'").fetchone()
        parts = conn.execute("SELECT t.description_raw, t.amount_cents, t.category, s.category, s.amount_cents "
                             "FROM splits s JOIN transactions t ON t.id = s.transaction_id ORDER BY s.id").fetchall()
    finally:
        conn.close()
    expected = generator.transactions(generator.first_day(TODAY), bank.starting_data_end(TODAY))
    assert count == len(expected) and uncategorized == 0 and categories == 9
    assert first >= "2025-06-01" and last <= "2026-11-15"
    assert int(version) == sandbox.TEMPLATE_LABELS_VERSION
    assert budgets == generator.BUDGETS
    # The generator's trips that fall inside the data
    assert trips == [("Seattle", "2025-07-10", "2025-07-13"), ("Whistler weekend", "2026-02-14", "2026-02-15"),
                     ("Seattle", "2026-07-10", "2026-07-13")]
    # December's bigger shopping is tagged Gifts; a Costco run and a shared dinner are split
    assert gifts[0].startswith("2025-12") and gifts[1] >= 3
    costco, dinner = parts[:2], parts[2:]
    assert costco[0][0].startswith("COSTCO") and [p[3] for p in costco] == ["Groceries", "Shopping"]
    assert sum(p[4] for p in costco) == costco[0][1] and costco[0][2] == "Groceries"
    assert [p[3] for p in dinner] == ["Restaurants", None] and sum(p[4] for p in dinner) == dinner[0][1]

    # A new day's template replaces the old one
    newer = sandbox.template(TODAY + dt.timedelta(days=1))
    assert os.path.exists(newer) and not os.path.exists(path)


def test_cleanup(demo_folder, monkeypatch):
    monkeypatch.setattr(settings, "MAX_SANDBOXES", 3)
    now = time.time()
    ages = {"old": 25 * 3600, "a": 4000, "b": 3000, "c": 2000, "d": 1000}
    for name, age in ages.items():
        path = demo_folder / f"sandbox-{name}.db"
        path.write_bytes(b"x")
        os.utime(path, (now - age, now - age))
    stale_tmp = demo_folder / "sandbox-e.db.1234.tmp"
    stale_tmp.write_bytes(b"x")
    os.utime(stale_tmp, (now - 120, now - 120))
    fresh_tmp = demo_folder / "sandbox-f.db.5678.tmp"
    fresh_tmp.write_bytes(b"x")

    sandbox.cleanup(now=now)
    left = sorted(p.name for p in demo_folder.iterdir())
    # Expired and the oldest past the limit are gone; a copy being made right now stays
    assert left == ["sandbox-b.db", "sandbox-c.db", "sandbox-d.db", "sandbox-f.db.5678.tmp"]
