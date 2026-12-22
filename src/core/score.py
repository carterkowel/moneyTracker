"""
The eating-out score, from 1 to 10, for a small screen such as a desk gadget:
how last month's eating out compared with your target. 10 is well under, 7 is
on target, 1 is far over.

How it's worked out, with the numbers in config/spending_score.json:

1. The month is the latest one your data covers in full, which is last month
   once its statement is imported. As on the Overview, your data covers a
   month when it reaches that month's last week. Statements come in once or
   twice a month, so a finished month is a verdict that holds until the next.
2. Spent is that month's total in the score's categories (Restaurants), with
   refunds taken off. Travel, groceries and everything else are left out, and
   so are meals on the trips you've added (core/trips.py), so a trip can't
   make a month look good or bad.
3. score = on_target_score + (1 - spent / target) / target_share_per_point,
   rounded and kept between 1 and 10. With the defaults, on target is a 7 and
   each 10% of the target under or over moves it a point: 30% under is a 10,
   60% over is a 1.

The target is the one set on the Settings page or, without one, your typical
month: the middle of the typical_months complete months before, months with
nothing counted as $0.

Also reported, for the screen: last month's score against the same target,
how many months in a row have been at or under it, this month so far, whether
a statement is due, and rides for the same month.
"""
import calendar
import datetime as dt
import json
import math
import os
import pathlib
import sqlite3
import statistics

from config import settings
from core import db, trips

CONFIG_FILE = os.path.join(settings.CONFIG_DIR, "spending_score.json")
TARGET_SETTING = "score_target"
MAX_LABEL = 12  # characters that fit across a 128-pixel screen
LAST_WEEK = 7  # as on the Overview: data this close to a month's end covers the month
API_FIELDS = ("score", "label", "period", "spent", "target", "prev_score", "streak", "so_far", "as_of",
              "import_due", "rides")


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def score(spent, target, config):
    """The score for `spent` dollars against `target`."""
    raw = config["on_target_score"] + (1 - spent / target) / config["target_share_per_point"]
    # Half a point rounds up, as people expect. round(raw, 6) first, so 6.4999999 from
    # floating point (5% over a $400 target) counts as the 6.5 it is.
    return int(min(10, max(1, math.floor(round(raw, 6) + 0.5))))


def label(value, config):
    return next(text for lowest, text in config["labels"] if value >= lowest)


def _month(day):
    return day.replace(day=1)


def _add_months(day, months):
    index = day.year * 12 + day.month - 1 + months
    return dt.date(index // 12, index % 12 + 1, 1)


def scored_month(newest, today):
    """The latest month the data covers in full: the first day of it."""
    this_month = _month(today)
    if _month(newest) >= this_month:
        return _add_months(this_month, -1)
    last_day = newest.replace(day=calendar.monthrange(newest.year, newest.month)[1])
    covered = newest > last_day - dt.timedelta(days=LAST_WEEK)
    return _month(newest) if covered else _add_months(_month(newest), -1)


def _totals(conn, categories, until):
    """
    {first day of month: dollars} for `categories`, up to and including
    `until`. Trips, parts of a split someone paid you back for, and tags
    that are left out aren't counted.
    """
    if not categories:
        return {}
    marks = ", ".join("?" * len(categories))
    outside, params = trips.sql_outside(conn)
    rows = conn.execute(
        f"SELECT substr(date, 1, 7), SUM(amount_cents) FROM ({db.spending_sql(conn)}) "
        f"WHERE category COLLATE NOCASE IN ({marks}) AND date <= ? AND {outside} GROUP BY 1",
        (*categories, until.isoformat(), *params))
    return {dt.date.fromisoformat(month + "-01"): cents / 100 for month, cents in rows}


def _have_category(conn, names):
    marks = ", ".join("?" * len(names))
    return bool(names) and conn.execute(
        f"SELECT COUNT(*) FROM categories WHERE name IN ({marks})", tuple(names)).fetchone()[0] > 0


def compute(conn, today=None, config=None):
    """
    The score, read from an open database connection.

    Returns:
        dict: score (1-10, or None without a full month of data or a target),
        label, period (YYYY-MM, the month scored), spent and target
        (dollars), target_source ('set' or 'typical'), prev_score (the
        month before, against the same target), streak (months in a row at
        or under the target, up to the one scored), so_far (dollars since
        the month scored, to as_of), as_of (your newest transaction,
        YYYY-MM-DD), import_due (True when last month isn't in your data
        yet), rides (dollars in the month scored, or None without a Rides
        category), what (what's counted, for people).
    """
    config = config or load_config()
    today = today or dt.date.today()
    first, newest = conn.execute("SELECT MIN(date), MAX(date) FROM transactions WHERE date <= ?",
                                 (today.isoformat(),)).fetchone()
    blank = {"score": None, "label": config["no_data_label"], "period": None, "spent": None, "target": None,
             "target_source": None, "typical": None, "prev_score": None, "streak": 0, "so_far": 0.0,
             "as_of": newest, "import_due": True, "rides": None, "what": config["what"]}
    if newest is None:
        return blank

    first, newest = _month(dt.date.fromisoformat(first)), dt.date.fromisoformat(newest)
    period = scored_month(newest, today)
    totals = _totals(conn, config["categories"], newest)
    so_far = sum(amount for month, amount in totals.items() if month > period)
    blank.update(so_far=round(so_far, 2), import_due=period < _add_months(_month(today), -1))
    if period < first:
        return blank  # not a whole month of data yet

    spent = totals.get(period, 0.0)
    before = [_add_months(period, -n) for n in range(1, config["typical_months"] + 1)]
    before = [month for month in before if month >= first]
    typical = statistics.median([totals.get(month, 0.0) for month in before]) if before else None
    set_target = db.get_meta(conn, TARGET_SETTING)
    target = set_target or typical
    rides = None
    if _have_category(conn, config["rides_categories"]):
        rides = round(_totals(conn, config["rides_categories"], newest).get(period, 0.0), 2)
    result = {**blank, "period": f"{period:%Y-%m}", "spent": round(spent, 2), "rides": rides,
              "typical": round(typical, 2) if typical is not None else None}
    if not target or target <= 0:
        return {**result, "label": config["no_target_label"]}

    value = score(spent, target, config)
    previous = _add_months(period, -1)
    streak, month = 0, period
    while month >= first and totals.get(month, 0.0) <= target:
        streak, month = streak + 1, _add_months(month, -1)
    return {
        **result,
        "score": value, "label": label(value, config),
        "target": round(target, 2), "target_source": "set" if set_target else "typical",
        "prev_score": score(totals.get(previous, 0.0), target, config) if previous >= first else None,
        "streak": streak,
    }


def for_month(conn, month, config=None, shown=12):
    """
    The score for one month, worked out as compute() works out the month it
    scores, for the Month in review page.

    Args:
        month (dt.date): The month's first day.
        shown (int): How many months, up to this one, to say were at or under
            the target.

    Returns:
        dict: score (or None without a target or the score's categories),
        label, spent, target, target_source ('set' or 'typical'), typical,
        streak (months in a row at or under the target, up to this one), and
        hits: (first day, at or under the target) for up to `shown` months
        ending with this one, from your first month of data, oldest first.
    """
    config = config or load_config()
    first = conn.execute("SELECT MIN(date) FROM transactions").fetchone()[0]
    result = {"score": None, "label": config["no_data_label"], "spent": None, "target": None,
              "target_source": None, "typical": None, "streak": 0, "hits": []}
    if first is None or not _have_category(conn, config["categories"]):
        return result

    first = _month(dt.date.fromisoformat(first))
    last_day = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    totals = _totals(conn, config["categories"], last_day)
    before = [_add_months(month, -n) for n in range(1, config["typical_months"] + 1)]
    before = [m for m in before if m >= first]
    typical = statistics.median([totals.get(m, 0.0) for m in before]) if before else None
    set_target = db.get_meta(conn, TARGET_SETTING)
    target = set_target or typical
    spent = totals.get(month, 0.0)
    result.update(spent=round(spent, 2), typical=round(typical, 2) if typical is not None else None)
    if not target or target <= 0:
        return {**result, "label": config["no_target_label"]}

    value = score(spent, target, config)
    streak, m = 0, month
    while m >= first and totals.get(m, 0.0) <= target:
        streak, m = streak + 1, _add_months(m, -1)
    months = [_add_months(month, -n) for n in reversed(range(shown))]
    return {
        **result,
        "score": value, "label": label(value, config),
        "target": round(target, 2), "target_source": "set" if set_target else "typical",
        "streak": streak,
        "hits": [(m, totals.get(m, 0.0) <= target) for m in months if m >= first],
    }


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
