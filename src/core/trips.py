"""
Trips: days you were away, added on the Settings page.

On those days, spending in the categories you also spend in at home (eating
out, rides, transit and outings, set in config/habits.json) counts as
travel. A week of restaurant meals on holiday then doesn't make your eating
out look worse than it is: on the Overview (its headline, habits, chart,
tables and budgets) and in the eating-out score. Flights and hotels are
travel already, whenever you pay for them.

Trips only move spending when the category they move it to exists.
"""
import json
import os

import pandas as pd

from config import settings

HABITS_FILE = os.path.join(settings.CONFIG_DIR, "habits.json")
DEFAULT = {"count_as": "Travel", "categories": ["Restaurants", "Rides", "Transit", "Recreation/entertainment"]}
TRIP, MOVED_FROM = "Trip", "MovedFrom"  # columns apply() adds


def load_config():
    """The "trips" part of config/habits.json: {'count_as': category, 'categories': [...]}."""
    try:
        with open(HABITS_FILE, encoding="utf-8") as f:
            config = json.load(f).get("trips", {})
    except FileNotFoundError:
        config = {}
    return {"count_as": config.get("count_as", DEFAULT["count_as"]),
            "categories": list(config.get("categories", DEFAULT["categories"]))}


def _spelled(names, wanted):
    """`wanted` as your categories spell them; names you don't have are left out."""
    have = {name.lower(): name for name in names}
    return [have[w.lower()] for w in wanted if w.lower() in have]


def apply(rows, trips, categories, config=None):
    """
    Count trip days' spending as travel.

    Args:
        rows (pd.DataFrame): Transactions, from repo.load_transactions().
        trips (pd.DataFrame): From repo.trips(): name, first_day and last_day.
        categories (pd.DataFrame): From repo.categories(): name and necessity.
        config (dict): From load_config(); read from the file when None.

    Returns:
        pd.DataFrame: A copy of `rows`. On a trip's days, a transaction in one
        of the trip categories has the travel category (and its need or want);
        the column "Trip" has the trip's name, and "MovedFrom" the category
        it had. Both are None for every other transaction.
    """
    config = config or load_config()
    out = rows.copy()
    out[TRIP] = pd.Series(None, index=out.index, dtype="object")
    out[MOVED_FROM] = pd.Series(None, index=out.index, dtype="object")
    count_as = _spelled(categories["name"], [config["count_as"]])
    moved = _spelled(categories["name"], config["categories"])
    if trips.empty or not count_as or out.empty:
        return out

    travel = count_as[0]
    eligible = out["Category"].isin([c for c in moved if c != travel])
    for trip in trips.itertuples(index=False):
        days = (out["Date"] >= pd.Timestamp(trip.first_day)) & (out["Date"] <= pd.Timestamp(trip.last_day))
        hit = days & eligible & out[TRIP].isna()
        out.loc[hit, TRIP] = trip.name
        out.loc[hit, MOVED_FROM] = out.loc[hit, "Category"]
    on_trips = out[TRIP].notna()
    out.loc[on_trips, "Category"] = travel
    out.loc[on_trips, "Necessity"] = categories.set_index("name").at[travel, "necessity"]
    return out


def sql_outside(conn, config=None):
    """
    A condition for SQL on the transactions table that leaves out what
    apply() counts as travel, with its parameters. ("1", ()) when that's nothing.

    Returns:
        tuple[str, tuple]
    """
    config = config or load_config()
    has_table = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'trips'").fetchone()
    if not has_table:
        return "1", ()  # a database from before trips, read by the score API before the app upgraded it
    names = [row[0] for row in conn.execute("SELECT name FROM categories")]
    count_as = _spelled(names, [config["count_as"]])
    moved = [c for c in _spelled(names, config["categories"]) if c not in count_as]
    if not count_as or not moved:
        return "1", ()
    marks = ", ".join("?" * len(moved))
    return (f"NOT (category IN ({marks}) AND EXISTS "
            f"(SELECT 1 FROM trips WHERE date BETWEEN trips.first_day AND trips.last_day))", tuple(moved))
