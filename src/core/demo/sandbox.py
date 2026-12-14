"""
A private copy of the demo data for each visitor, so the demo can be used for
real: importing, categorizing, changing settings. Nobody else sees the
changes, and the copy is deleted a day later.

A visitor is told apart by a cookie holding a random token. Their copy is
sandbox-<token>-s<database version>.db in settings.SANDBOX_DIR, made on their
first request that reads data, from the day's template: the generator's data
up to Demo Bank's starting point, categorized, with a few budgets and trips.
The database version is in the name, so after an upgrade a visitor gets a new
copy instead of one the app can no longer read; the old one expires.

A request without the cookie (cookies blocked, say) reads the template
itself, and can't change anything.
"""
import datetime as dt
import glob
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time

import flask

from config import settings
from core import merchant
from . import bank, generator

COOKIE = "mt_demo"
LIFETIME = dt.timedelta(hours=24)
TOKEN = re.compile(r"[A-Za-z0-9_-]{22}")
INTERNAL_PATHS = ("/_dash", "/assets", "/_favicon", "/_reload")
CLEANUP_EVERY = 600  # seconds between sweeps for expired sandboxes
TEMPLATE_LABELS_VERSION = 1  # a sandbox still at this labels version has the template's labels

_lock = threading.Lock()
_last_cleanup = 0.0


# ---------- The template ----------

def _schema():
    from core import db  # db imports this module
    return db.SCHEMA_VERSION


def template_path(today=None):
    today = today or dt.date.today()
    return os.path.join(settings.SANDBOX_DIR, f"template-v{generator.VERSION}-s{_schema()}-{today:%Y%m%d}.db")


def template(today=None):
    """Today's template, built if it isn't there yet. Returns its path."""
    path = template_path(today)
    if not os.path.exists(path):
        with _lock:
            if not os.path.exists(path):
                _build_template(path, today or dt.date.today())
    return path


def _build_template(path, today):
    from core import db  # db imports this module

    os.makedirs(settings.SANDBOX_DIR, exist_ok=True)
    tmp = f"{path}.{secrets.token_hex(4)}.tmp"
    conn = sqlite3.connect(tmp)
    try:
        db.create_tables(conn)
        rows = generator.transactions(generator.first_day(today), bank.starting_data_end(today))
        with conn:
            conn.executemany(db.INSERT_TRANSACTION, [
                (t.date.isoformat(), int(round(t.amount * 100)), t.description, merchant.name(t.description),
                 t.card, t.category, "manual", None, None, None)
                for t in rows
            ])
            db.set_meta(conn, "merchant_cleaner", merchant.version())
            db.set_meta(conn, "labels_version", TEMPLATE_LABELS_VERSION)
            db.set_meta(conn, "demo_template", os.path.basename(path))
            _starting_settings(conn, rows)
        conn.execute("VACUUM")
    finally:
        conn.close()
    os.replace(tmp, path)

    for old in glob.glob(os.path.join(settings.SANDBOX_DIR, "template-*.db")):
        if old != path:
            _remove(old)


GIFTS_TAG = "Gifts"


def _starting_settings(conn, rows):
    """
    A few budgets, the generator's trips that fall in the data, a tag and two
    splits, so those features have something to show.
    """
    from core import splits  # splits imports db, which imports this module

    conn.executemany("UPDATE categories SET budget_cents = ? WHERE name = ?",
                     [(dollars * 100, name) for name, dollars in generator.BUDGETS.items()])
    days = {t.date for t in rows}
    first, last = min(days), max(days)
    for year in range(first.year, last.year + 1):
        for name, start, end in generator.TRIP_DAYS:
            start, end = dt.date(year, *start), dt.date(year, *end)
            if first <= start and end <= last:
                conn.execute("INSERT INTO trips (name, first_day, last_day) VALUES (?, ?, ?)",
                             (name, start.isoformat(), end.isoformat()))

    # December's bigger shopping is gifts
    conn.execute("INSERT INTO tags (name) VALUES (?)", (GIFTS_TAG,))
    conn.execute("INSERT INTO transaction_tags (transaction_id, tag) SELECT id, ? FROM transactions "
                 "WHERE category = 'Shopping' AND substr(date, 6, 2) = '12' AND amount_cents >= 2500", (GIFTS_TAG,))

    # The latest Costco run was part shopping, and the biggest dinner of the last three months was shared
    costco = conn.execute("SELECT id, amount_cents FROM transactions WHERE description_raw LIKE 'COSTCO%' "
                          "AND amount_cents > 0 ORDER BY date DESC LIMIT 1").fetchone()
    if costco:
        shopping = costco[1] * 3 // 10 // 100 * 100  # about 30%, in whole dollars
        splits.write(conn, costco[0], [("Groceries", costco[1] - shopping), ("Shopping", shopping)])
    since = (last - dt.timedelta(days=90)).isoformat()
    dinner = conn.execute("SELECT id, amount_cents FROM transactions WHERE category = 'Restaurants' AND date >= ? "
                          "ORDER BY amount_cents DESC LIMIT 1", (since,)).fetchone()
    if dinner:
        yours = dinner[1] // 3
        splits.write(conn, dinner[0], [("Restaurants", yours), (None, dinner[1] - yours)])


# ---------- One visitor's sandbox ----------

def _path(token):
    return os.path.join(settings.SANDBOX_DIR, f"sandbox-{token}-s{_schema()}.db")


def _fresh_copy(path):
    """Copy the template to `path`, unless another request just did."""
    tmp = f"{path}.{secrets.token_hex(4)}.tmp"
    shutil.copyfile(template(), tmp)
    try:
        os.link(tmp, path)
    except FileExistsError:
        pass
    finally:
        _remove(tmp)


def current_path():
    """
    The database of the visitor making this request, made from the template
    if they don't have one yet. None outside demo mode, outside a request, for
    a request without the demo cookie, or if the copy couldn't be made.
    """
    if not settings.DEMO_MODE or not flask.has_request_context():
        return None
    if "demo_path" in flask.g:
        return flask.g.demo_path

    token, path = flask.g.get("demo_token"), None
    if token:
        path = _path(token)
        try:
            if not os.path.exists(path):
                _fresh_copy(path)
                cleanup_now_and_then()
        except OSError as e:
            print(f"[moneyTracker] Couldn't make a demo sandbox: {e}")
            path = None
    flask.g.demo_path = path
    return path


def reset():
    """
    Put the visitor's sandbox back to the demo's starting data.

    Returns:
        bool: Whether there was a sandbox to reset.
    """
    path = current_path()
    if path is None:
        return False
    tmp = f"{path}.{secrets.token_hex(4)}.tmp"
    shutil.copyfile(template(), tmp)
    os.replace(tmp, path)
    return True


# ---------- Cleaning up ----------

def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass  # in use (Windows) or already gone; the next sweep tries again


def cleanup(now=None):
    """Delete sandboxes unchanged for LIFETIME, then the oldest ones past MAX_SANDBOXES."""
    now = time.time() if now is None else now
    sandboxes = []
    for path in glob.glob(os.path.join(settings.SANDBOX_DIR, "sandbox-*")):
        try:
            changed = os.path.getmtime(path)
        except OSError:
            continue
        if path.endswith(".tmp"):
            if now - changed > 60:  # a younger one is being made right now
                _remove(path)
        elif path.endswith(".db"):
            if now - changed > LIFETIME.total_seconds():
                _remove(path)
            else:
                sandboxes.append((changed, path))
    for _, path in sorted(sandboxes)[:max(0, len(sandboxes) - settings.MAX_SANDBOXES)]:
        _remove(path)


def cleanup_now_and_then():
    global _last_cleanup
    if time.time() - _last_cleanup > CLEANUP_EVERY:
        _last_cleanup = time.time()
        cleanup()


def prepare():
    """At startup: make today's template and clear out expired sandboxes."""
    os.makedirs(settings.SANDBOX_DIR, exist_ok=True)
    template()
    cleanup()


# ---------- Cookies ----------

def install(server):
    """Give each visitor a sandbox token: read it from their cookie, or set a new one on a page load."""

    @server.before_request
    def _pick_sandbox():
        token = flask.request.cookies.get(COOKIE, "")
        flask.g.demo_token = token if TOKEN.fullmatch(token) else None
        if flask.g.demo_token is None and flask.request.method == "GET" \
                and not flask.request.path.startswith(INTERNAL_PATHS):
            flask.g.demo_token = secrets.token_urlsafe(16)
            flask.g.demo_new_token = True

    @server.after_request
    def _give_cookie(response):
        if flask.g.get("demo_new_token"):
            response.set_cookie(COOKIE, flask.g.demo_token, max_age=int(LIFETIME.total_seconds()),
                                httponly=True, samesite="Lax", secure=flask.request.is_secure)
        return response
