"""Trips (core/trips.py), budgets (core/budgets.py), and the database upgrade that added them."""
import datetime as dt
import os
import sqlite3

import pandas as pd
import pytest

from config import settings
from core import budgets, db, repo, score, trips
from support import transactions

FILES = [{"name": "nov.csv", "sha256": "abc", "card": "scotia_scene",
          "period_start": "2026-06-01", "period_end": "2026-12-12"}]


def load(rows):
    repo.import_transactions(FILES, transactions(rows))


def query(sql, *params):
    with db.connect() as conn:
        return [tuple(row) for row in conn.execute(sql, params)]


# ---------- The upgrade ----------

def test_a_version_2_database_is_upgraded(data_dir):
    load([("2026-11-03", 45.0, "SUSHI", "scotia_scene", "Restaurants")])
    with db.connect() as conn:  # back to version 2: no budgets, no trips, and nothing later
        conn.executescript("ALTER TABLE categories DROP COLUMN budget_cents; DROP TABLE trips; "
                           "DROP TABLE transaction_tags; DROP TABLE tags; DROP TABLE splits; "
                           "PRAGMA user_version = 2;")

    db.init_db()
    assert query("PRAGMA user_version") == [(db.SCHEMA_VERSION,)]
    assert any(name.endswith(f"-before-upgrade-to-v{db.SCHEMA_VERSION}.db") for name in os.listdir(settings.BACKUP_DIR))
    assert len(repo.load_transactions()) == 1
    assert repo.categories()["budget"].isna().all() and repo.trips().empty

    repo.set_budget("Restaurants", 400)
    repo.add_trip("Seattle", "2026-07-10", "2026-07-13")
    assert repo.categories().set_index("name").at["Restaurants", "budget"] == 400.0
    assert repo.trips()[["name", "first_day", "last_day"]].values.tolist() == [["Seattle", "2026-07-10", "2026-07-13"]]


# ---------- Trips ----------

def test_adding_and_deleting_trips(data_dir):
    first = repo.add_trip("  Whistler   weekend ", "2026-02-14", "2026-02-15")
    repo.add_trip("Day trip", "2026-03-01T00:00:00", "2026-03-01")
    assert repo.trips()["name"].tolist() == ["Day trip", "Whistler weekend"], "latest first, names tidied"

    for args, problem in [
        (("", "2026-01-01", "2026-01-02"), "Give the trip a name"),
        (("x" * 41, "2026-01-01", "2026-01-02"), "40 characters"),
        (("Trip", None, "2026-01-02"), "Choose the first day"),
        (("Trip", "2026-01-05", "2026-01-02"), "last day is before the first"),
        (("Trip", "2025-01-01", "2026-01-02"), "at most 366 days"),
    ]:
        with pytest.raises(ValueError, match=problem):
            repo.add_trip(*args)

    repo.delete_trip(first)
    assert repo.trips()["name"].tolist() == ["Day trip"]


def trip_rows():
    load([
        ("2026-07-09", 30.0, "PIZZA", "scotia_scene", "Restaurants"),       # the day before
        ("2026-07-10", 60.0, "CHOWDER", "scotia_scene", "Restaurants"),
        ("2026-07-11", 25.0, "UBER TRIP", "scotia_scene", "Rides"),
        ("2026-07-11", 80.0, "SAFEWAY", "scotia_scene", "Groceries"),       # not a trip category
        ("2026-07-13", 40.0, "MUSEUM", "scotia_scene", "Recreation/entertainment"),
        ("2026-07-14", 20.0, "PIZZA", "scotia_scene", "Restaurants"),       # the day after
    ])
    repo.add_trip("Seattle", "2026-07-10", "2026-07-13")


def test_trip_days_count_as_travel(data_dir):
    trip_rows()
    df = trips.apply(repo.load_transactions(), repo.trips(), repo.categories()).set_index("Description")
    moved = df[df["Trip"].notna()]
    assert sorted(moved.index) == ["CHOWDER", "MUSEUM", "UBER TRIP"]
    assert set(moved["Category"]) == {"Travel"} and set(moved["Necessity"]) == {"Wants"}
    assert moved.loc["UBER TRIP", "MovedFrom"] == "Rides" and moved.loc["CHOWDER", "Trip"] == "Seattle"
    assert df.loc["SAFEWAY", "Category"] == "Groceries"
    assert df.loc["PIZZA", "Category"].tolist() == ["Restaurants", "Restaurants"]
    assert df["MovedFrom"].isna().sum() == 3

    # Without a category to move it to, a trip moves nothing
    no_travel = repo.categories().query("name != 'Travel'")
    assert trips.apply(repo.load_transactions(), repo.trips(), no_travel)["Trip"].isna().all()


def test_the_score_leaves_trip_meals_out(data_dir):
    trip_rows()
    with db.connect() as conn:
        spent = score._totals(conn, ["Restaurants"], dt.date(2026, 7, 31))
        rides = score._totals(conn, ["Rides"], dt.date(2026, 7, 31))
    assert spent == {dt.date(2026, 7, 1): 50.0}, "the pizzas, not the chowder"
    assert rides == {}

    # A database from before trips, read by the API before the app upgraded it
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE categories (name TEXT)")
    assert trips.sql_outside(conn) == ("1", ())


# ---------- Budgets ----------

def test_setting_a_budget(data_dir):
    repo.set_budget("restaurants", "400")
    repo.set_budget("Groceries", 612.5)
    assert repo.categories().set_index("name")["budget"].dropna().to_dict() == {"Groceries": 612.5,
                                                                                "Restaurants": 400.0}
    assert repo.category_usage().set_index("name").at["Groceries", "budget"] == 612.5
    repo.set_budget("Groceries", None)
    assert pd.isna(repo.categories().set_index("name").at["Groceries", "budget"])

    for amount, problem in [(0, "more than \\$0"), (-5, "more than \\$0"), ("lots", "has to be an amount"),
                            (2_000_000, "at most")]:
        with pytest.raises(ValueError, match=problem):
            repo.set_budget("Restaurants", amount)
    with pytest.raises(ValueError, match="isn't one of your categories"):
        repo.set_budget("Pets", 50)


def budget_rows():
    rows = []
    for month in range(6, 12):
        rows.append((f"2026-{month:02d}-12", 300.0 + 20 * month, "SUSHI", "scotia_scene", "Restaurants"))
    rows += [("2026-11-20", 40.0, "SUSHI", "scotia_scene", "Restaurants"),
             ("2026-12-05", 160.0, "SUSHI", "scotia_scene", "Restaurants"),
             ("2026-12-10", 50.0, "SAFEWAY", "scotia_scene", "Groceries")]
    load(rows)
    repo.set_budget("Restaurants", 400)
    repo.set_budget("Groceries", 600)


def test_budgets_last_month_and_this_month_so_far(data_dir):
    budget_rows()
    df = repo.load_transactions()
    months = pd.period_range("2026-06", "2026-12", freq="M")
    basis = months[:-1]
    out = budgets.budgets(df, months, pd.Period("2026-11"), basis, pd.Timestamp("2026-12-10"), repo.categories())
    assert [b.category for b in out] == ["Groceries", "Restaurants"], "display order"
    groceries, restaurants = out

    assert (restaurants.spent, restaurants.left) == (520.0 + 40.0, -160.0)
    assert restaurants.typical == 470.0, "the middle of June to November: 420, 440, 460, 480, 500 and 560"
    # December 1 to 10 is a third of the month: the pace is a third of $400
    assert restaurants.current == 160.0 and restaurants.pace == pytest.approx(400 * 10 / 31)
    assert restaurants.over_pace
    assert (groceries.spent, groceries.current, groceries.over_pace) == (0.0, 50.0, False)

    # With the data ending in the headline month, there's no month so far
    out = budgets.budgets(df, months, pd.Period("2026-12"), months, pd.Timestamp("2026-12-30"), repo.categories())
    assert out[1].current is None and out[1].pace is None
    # Nor when the period stops before it
    assert budgets.current_month(basis, pd.Period("2026-11"), pd.Timestamp("2026-12-10")) == (None, None)
