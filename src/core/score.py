"""
A spending score from 1 to 10, for a small screen such as a desk gadget: how
this month's spending compares with where your budget says it should be by
now. 10 is well under, 1 is way over.

How it's worked out, with the numbers in config/spending_score.json:

1. "Now" is the date of your newest transaction (never after today), since
   your data only goes as far as your last import. The month is that
   transaction's month.
2. Expected by now = budget x the share of the month gone by. On the 15th of
   a 30-day month, that's half the budget.
3. gap = (spent - expected) / budget: how far ahead of pace you are, as a
   share of the whole month's budget. Negative when you're behind pace.
4. score = on_pace_score - gap / budget_share_per_point, rounded, and kept
   between 1 and 10. With the defaults, on pace is a 7 and each 5% of the
   month's budget over pace costs a point: 15% under pace is a 10, 30% over
   is a 1.

Measuring the gap against the whole month's budget, rather than against
what's expected so far, keeps the first days of a month steady. $200 spent
by the 2nd of a 30-day, $1,500 month is $100 over pace, 7% of the budget: a
6, where comparing $200 with the $100 expected would call it double.

The budget is the one set on the Settings page or, without one, your average
month over the last 12 complete months, months with no spending counted.
Spending is purchases less refunds, on every card and category, as on the
Overview.
"""
import calendar
import datetime as dt
import json
import math
import os
import pathlib
import sqlite3

from config import settings
from core import db

CONFIG_FILE = os.path.join(settings.CONFIG_DIR, "spending_score.json")
BUDGET_SETTING = "monthly_budget"
MAX_LABEL = 12  # characters that fit across a 128-pixel screen
API_FIELDS = ("score", "label", "spent", "budget", "expected", "period", "as_of", "stale")


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def score(spent, budget, elapsed, config):
    """
    The score for `spent` dollars against `budget`, with `elapsed` (0 to 1) of
    the month gone by.
    """
    gap = (spent - budget * elapsed) / budget
    raw = config["on_pace_score"] - gap / config["budget_share_per_point"]
    return int(min(10, max(1, math.floor(raw + 0.5))))


def label(value, config):
    return next(text for lowest, text in config["labels"] if value >= lowest)


def _month_start(day):
    return day.replace(day=1)


def _add_months(day, months):
    index = day.year * 12 + day.month - 1 + months
    return dt.date(index // 12, index % 12 + 1, 1)


def average_month(conn, before, months):
    """
    Average spending a month over the `months` complete months before the
    month `before` is in, from your first transaction on. None without any.
    """
    first = conn.execute("SELECT MIN(date) FROM transactions").fetchone()[0]
    if first is None:
        return None
    start = max(_add_months(before, -months), _month_start(dt.date.fromisoformat(first)))
    end = _month_start(before)
    count = (end.year - start.year) * 12 + end.month - start.month
    if count <= 0:
        return None
    cents = conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM transactions WHERE date >= ? AND date < ?",
                         (start.isoformat(), end.isoformat())).fetchone()[0]
    return cents / 100 / count


def compute(conn, today=None, config=None):
    """
    The spending score, read from an open database connection.

    Returns:
        dict: score (1-10, or None without data or a budget), label, spent,
        budget and expected (dollars), period (YYYY-MM), as_of (the date
        it's measured to, YYYY-MM-DD), stale (True when your newest
        transaction is older than stale_after_days), and average (your
        average month, whether or not it's the budget).
    """
    config = config or load_config()
    today = today or dt.date.today()
    newest = conn.execute("SELECT MAX(date) FROM transactions WHERE date <= ?", (today.isoformat(),)).fetchone()[0]
    if newest is None:
        return {"score": None, "label": config["no_data_label"], "spent": 0.0, "budget": None, "expected": None,
                "period": f"{today:%Y-%m}", "as_of": None, "stale": True, "average": None}

    as_of = dt.date.fromisoformat(newest)
    stale = (today - as_of).days > config["stale_after_days"]
    cents = conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM transactions WHERE date >= ? AND date <= ?",
                         (_month_start(as_of).isoformat(), as_of.isoformat())).fetchone()[0]
    spent = cents / 100

    average = average_month(conn, as_of, config["average_months"])
    budget = db.get_meta(conn, BUDGET_SETTING) or average
    result = {"spent": round(spent, 2), "period": f"{as_of:%Y-%m}", "as_of": as_of.isoformat(), "stale": stale,
              "average": round(average, 2) if average else None}
    if not budget or budget <= 0:
        return {"score": None, "label": config["no_budget_label"], "budget": None, "expected": None, **result}

    elapsed = as_of.day / calendar.monthrange(as_of.year, as_of.month)[1]
    value = score(spent, budget, elapsed, config)
    return {"score": value, "label": config["stale_label"] if stale else label(value, config),
            "budget": round(budget, 2), "expected": round(budget * elapsed, 2), **result}


def for_api(db_path, today=None):
    """
    The score, for the API: opens the database so it can only be read, and
    returns the response's fields in order.

    Raises:
        sqlite3.Error: If there's no database yet, or it has no tables.
    """
    conn = sqlite3.connect(pathlib.Path(db_path).as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        result = compute(conn, today)
    finally:
        conn.close()
    return {k: result[k] for k in API_FIELDS}
