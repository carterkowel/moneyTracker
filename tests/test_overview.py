"""The Overview's numbers (core.overview) and the shared formatting (core.fmt)."""
import pandas as pd
import pytest

from core import fmt, merchant
from core.overview import ALL, ended, group_table, habits, headline, narrow, stack_order, top_merchants, unfinished
from core.periods import filter_period


def frame(rows):
    """Transactions shaped like repo.load_transactions(): (date, amount, merchant, card, category, necessity)."""
    df = pd.DataFrame(rows, columns=["Date", "Amount", "Merchant", "Card", "Category", "Necessity"])
    df["Date"] = pd.to_datetime(df["Date"])
    df["Description"] = df["Merchant"].fillna("") + " #123 VANCOUVER BC"
    df["id"] = range(1, len(df) + 1)
    return df


DATA = frame([
    ("2026-09-03", 300.0, "SAVE ON FOODS", "bmo_cashback", "Groceries", "Needs"),
    ("2026-10-04", 200.0, "SAVE ON FOODS", "bmo_cashback", "Groceries", "Needs"),
    ("2026-10-20", 100.0, "PIZZA PLACE", "scotia_scene", "Restaurants", "Wants"),
    ("2026-10-21", -40.0, "SHOE STORE", "scotia_scene", "Shopping", "Wants"),
    ("2026-12-02", 50.0, None, "bmo_cashback", "Uncategorized", "Unknown"),
])
CATEGORIES = pd.DataFrame({
    "name": ["Restaurants", "Groceries", "Shopping"],  # wants listed first in Settings
    "necessity": ["Wants", "Needs", "Wants"],
})


def test_the_month_still_going_is_left_out_of_the_average():
    today = pd.Timestamp("2026-12-13")
    rows, months = filter_period(DATA, "all")
    assert list(ended(months, today).astype(str)) == ["2026-09", "2026-10", "2026-11"]

    h = headline(rows, months, today)
    assert str(h.month) == "2026-11" and h.month_over and h.month_total == 0
    assert h.average == pytest.approx(560 / 3), "September to November, November's $0 counted"
    assert h.change == pytest.approx(-1.0)
    assert (h.needs, h.wants, h.unsorted) == (500.0, 60.0, 50.0), "refunds count against wants"


def trip_year():
    """Six months: groceries steady, eating out climbing, a trip in March and rides falling."""
    rows = []
    for month, eating_out, trip, rides, transit in [
        ("01", 300, 0, 120, 50), ("02", 320, 0, 100, 60), ("03", 380, 2400, 90, 70),
        ("04", 350, 0, 80, 80), ("05", 330, 0, 60, 90), ("06", 480, 0, 30, 120),
    ]:
        rows += [(f"2026-{month}-05", 300.0, "SAFEWAY", "bmo_cashback", "Groceries", "Needs"),
                 (f"2026-{month}-12", float(eating_out), "SUSHI", "scotia_scene", "Restaurants", "Wants"),
                 (f"2026-{month}-20", float(rides), "EVO CAR SHARE", "scotia_scene", "Rides", "Wants"),
                 (f"2026-{month}-21", float(transit), "COMPASS", "scotia_scene", "Transit", "Needs")]
        if trip:
            rows.append((f"2026-{month}-02", float(trip), "AIR CANADA", "scotia_scene", "Travel", "Wants"))
    return frame(rows)


PAIRS = [{"name": "Food", "good": "Groceries", "bad": "Restaurants", "bad_label": "Eating out"},
         {"name": "Getting around", "good": "Transit", "bad": "Rides"},
         {"name": "Not set up", "good": "Groceries", "bad": "Takeout"}]


def test_a_trip_doesnt_hide_a_month_of_eating_out():
    rows, months = filter_period(trip_year(), "all")
    today = pd.Timestamp("2026-07-10")
    h = headline(rows, months, today, set_aside=["Travel"])
    assert str(h.month) == "2026-06"
    # With the trip in the average, June looks cheap: $930 against $1,218
    assert h.month_total == 930 and h.average == pytest.approx(7310 / 6)
    # Without it, June is a little above a typical month, and the tiles say why
    assert h.everyday == 930 and h.typical == pytest.approx(795)  # the middle of 770, 780, 840, 810, 780, 930
    assert h.typical_change == pytest.approx(930 / 795 - 1)
    assert h.set_aside == ["Travel"] and h.set_aside_month == 0 and h.set_aside_average == 400

    food, around = habits(rows, months, h.month, h.average_months, PAIRS,
                          ["Groceries", "Restaurants", "Transit", "Rides", "Travel"])
    assert (food.name, food.bad_label, food.good_label) == ("Food", "Eating out", "Groceries")
    assert (food.good, food.bad, food.typical_bad) == (300, 480, 340)
    assert food.share == pytest.approx(480 / 780)
    assert food.typical_share == pytest.approx(2160 / (2160 + 1800))
    assert [str(m) for m, _, _ in food.trend] == ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
    assert around.share == pytest.approx(30 / 150) and around.good_label == "Transit"


def test_set_aside_only_when_theres_something_else():
    rows, months = filter_period(trip_year(), "all")
    travel = rows[rows["Category"] == "Travel"]
    h = headline(travel, months, pd.Timestamp("2026-07-10"), set_aside=["Travel"])
    assert h.everyday == h.month_total and h.set_aside == []


def test_a_month_the_data_stops_early_in_isnt_counted_yet():
    today = pd.Timestamp("2026-12-13")
    rows, months = filter_period(DATA, "custom", start="2026-09-01", end="2026-10-31")

    # The latest transaction is from October 21: a statement may still be missing
    october_21 = pd.Timestamp("2026-10-21")
    assert [str(m) for m in unfinished(months, today, october_21)] == ["2026-10"]
    h = headline(rows, months, today, data_end=october_21)
    assert str(h.month) == "2026-09" and h.month_over and h.average == 300.0

    # Data in the month's last week covers it
    assert unfinished(months, today, pd.Timestamp("2026-10-25")) == []
    assert [str(m) for m in unfinished(months, today, pd.Timestamp("2026-10-24"))] == ["2026-10"]
    assert [str(m) for m in ended(months, today, pd.Timestamp("2026-10-25"))] == ["2026-09", "2026-10"]


def test_a_period_with_no_month_over_yet():
    today = pd.Timestamp("2026-12-13")
    rows, months = filter_period(DATA, "custom", start="2026-12-01", end="2026-12-31")
    h = headline(rows, months, today)
    assert str(h.month) == "2026-12" and not h.month_over
    assert h.month_total == h.average == 50.0


def test_narrowing_by_card_or_category():
    assert len(narrow(DATA, card="scotia_scene")) == 2
    assert set(narrow(DATA, category="Needs")["Category"]) == {"Groceries"}
    assert set(narrow(DATA, category="Wants")["Category"]) == {"Restaurants", "Shopping"}
    assert list(narrow(DATA, category="Uncategorized")["Amount"]) == [50.0]
    assert len(narrow(DATA, ALL, ALL)) == len(DATA) == len(narrow(DATA, None, None))


def test_needs_stack_below_wants_whatever_the_settings_order():
    order = stack_order("Category", ["Uncategorized", "Shopping", "Restaurants", "Groceries"], CATEGORIES)
    assert order == ["Groceries", "Restaurants", "Shopping", "Uncategorized"]
    assert stack_order("Card", ["scotia_scene", "bmo_cashback"], CATEGORIES) == ["bmo_cashback", "scotia_scene"]
    assert stack_order("Necessity", ["Unknown", "Wants", "Needs"], CATEGORIES) == ["Needs", "Wants", "Unknown"]


def test_group_table():
    rows, months = filter_period(DATA, "custom", start="2026-09-01", end="2026-10-31")
    order = stack_order("Category", rows["Category"].unique(), CATEGORIES)
    table = group_table(rows, months, "Category", pd.Period("2026-10", "M"), months, order)
    assert table["name"].tolist() == ["Groceries", "Restaurants", "Shopping"]
    assert table["average"].tolist() == [250.0, 50.0, -20.0]
    assert table["month"].tolist() == [200.0, 100.0, -40.0]
    assert table["change"].tolist()[:2] == [pytest.approx(-0.2), pytest.approx(1.0)]
    assert table["change"].tolist()[2] is None, "no change worked out from a negative average"


def test_top_merchants():
    top = top_merchants(DATA)
    assert top.to_dict("records") == [
        {"merchant": "SAVE ON FOODS", "purchases": 2, "total": 500.0, "category": "Groceries"},
        {"merchant": "PIZZA PLACE", "purchases": 1, "total": 100.0, "category": "Restaurants"},
        {"merchant": " #123 VANCOUVER BC", "purchases": 1, "total": 50.0, "category": "Uncategorized"},
    ], "no merchant name falls back to the description; refunds only aren't listed"
    assert top_merchants(DATA, n=1)["merchant"].tolist() == ["SAVE ON FOODS"]
    assert top_merchants(DATA.iloc[0:0]).empty


def test_formatting():
    assert fmt.money(1234.5) == "$1,234.50"
    assert fmt.money(-12) == "-$12.00"
    assert fmt.money(1234.5, cents=False) == "$1,234"  # rounds half to even, like Python
    assert fmt.money(-0.3, cents=False) == "$0"
    assert fmt.money(None) == "" and fmt.money(float("nan")) == ""
    assert fmt.percent(0.4123) == "41%"
    assert (fmt.percent(0.2, signed=True), fmt.percent(-0.2, signed=True), fmt.percent(0.001, signed=True)) == (
        "+20%", "−20%", "0%")
    months = pd.period_range("2025-12", "2026-11", freq="M")
    assert fmt.month_range(months) == "December 2025 – November 2026"
    assert fmt.month_range(months[:1]) == "December 2025" and fmt.month_range(months[:0]) == ""
    assert fmt.month_name(pd.Timestamp("2026-03-15"), short=True) == "Mar 2026"
    assert (fmt.plural(1, "card"), fmt.plural(1184, "transaction")) == ("1 card", "1,184 transactions")


@pytest.mark.parametrize("name, shown", [
    ("SAVE ON FOODS", "Save On Foods"),
    ("JJ BEAN", "JJ Bean"),
    ("A&W", "A&W"),
    ("MCDONALD'S", "Mcdonald's"),
    ("PETRO-CANADA", "Petro-Canada"),
    ("7-ELEVEN", "7-Eleven"),
    ("", ""),
])
def test_merchant_names_for_people(name, shown):
    assert merchant.display(name) == shown
