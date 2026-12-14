"""The Overview's eating-out panel (core/eating_out.py) and recurring charges (core/recurring.py)."""
import datetime as dt

import pandas as pd
import pytest

from core import eating_out, recurring

CONFIG = {"category": "Restaurants", "big_meal": 40, "delivery": ["UBER EATS*", "DOORDASH*"]}
CATEGORIES = ["Groceries", "Restaurants", "Travel"]


def frame(rows):
    """Transactions from (date, amount, merchant[, category[, trip]]) rows."""
    out = []
    for i, row in enumerate(rows):
        date, amount, name = row[:3]
        category = row[3] if len(row) > 3 else "Restaurants"
        trip = row[4] if len(row) > 4 else None
        out.append({"id": i, "Date": pd.Timestamp(date), "Amount": amount, "Description": name, "Merchant": name,
                    "Card": "scotia_scene", "Category": category, "Trip": trip,
                    "MovedFrom": "Restaurants" if trip else None})
    return pd.DataFrame(out)


# ---------- Eating out ----------

def test_eating_out_against_your_typical_month():
    rows = frame([
        # October: two visits, one of them new
        ("2026-10-02", 20.0, "JJ BEAN"), ("2026-10-09", 30.0, "PHO HOA"),
        # November: five visits, a big meal on a Saturday, delivery, a refund, three new places
        ("2026-11-03", 12.0, "JJ BEAN"), ("2026-11-05", 14.0, "JJ BEAN"),
        ("2026-11-07", 60.0, "ARAXI"),                                      # a Saturday
        ("2026-11-12", 25.0, "UBER EATS"), ("2026-11-20", 9.0, "DOORDASH CHIPOTLE"),
        ("2026-11-21", -5.0, "JJ BEAN"),
        ("2026-11-22", 100.0, "PIKE PLACE CHOWDER", "Travel", "Seattle"),   # on a trip: travel now
        ("2026-11-23", 80.0, "SAFEWAY", "Groceries"),
    ])
    history = pd.concat([frame([("2025-05-01", 10.0, "PHO HOA")]), rows])
    months = pd.PeriodIndex(["2026-10", "2026-11"], freq="M")
    e = eating_out.summary(rows, history, months[-1], months, CATEGORIES, CONFIG)

    now = e.now
    assert (now.spent, now.visits, now.average) == (115.0, 5, 24.0)
    assert (now.big, now.big_share) == (1, 0.5)
    assert now.weekend_share == 0.5
    assert (now.delivery, now.delivery_orders) == (34.0, 2)
    assert now.new_places == 3, "Araxi and both delivery names; JJ Bean was new in October, Pho Hoa long before"
    assert e.favourites == [("JJ BEAN", 2, 26.0)], "one visit isn't a regular"
    assert (e.trip_meals, e.trip_total) == (1, 100.0)

    # Typical: the middle of October and November
    assert e.typical.visits == 3.5 and e.typical.spent == pytest.approx((50 + 115) / 2)
    assert e.typical.new_places == 2.0, "October's 1 (JJ Bean) and November's 3"

    # What counts comes from config/habits.json
    config = eating_out.load_config()
    assert config["category"] == "Restaurants" and config["big_meal"] == 40 and "UBER EATS*" in config["delivery"]

    # Without the category, there's no panel
    assert eating_out.summary(rows, history, months[-1], months, ["Groceries"], CONFIG) is None


# ---------- Recurring charges ----------

END = dt.date(2026, 12, 12)


def monthly(name, amounts, start="2026-01-03", category="Recreation/entertainment"):
    start = pd.Timestamp(start)
    dates = pd.date_range(start.to_period("M").start_time, periods=len(amounts), freq="MS") \
        + pd.Timedelta(days=start.day - 1)
    return [(d, a, name, category) for d, a in zip(dates, amounts)]


def found(rows, end=END):
    return {r.merchant: r for r in recurring.find(frame(rows), pd.Timestamp(end))}


def test_a_subscription_and_its_price_rise():
    rows = monthly("NETFLIX.COM", [20.99] * 9 + [22.99] * 3)
    netflix = found(rows)["NETFLIX.COM"]
    assert (netflix.cadence, netflix.amount, netflix.per_year, netflix.varies) == ("Monthly", 22.99, 12, False)
    assert netflix.yearly == pytest.approx(22.99 * 12)
    assert netflix.rise == (20.99, 22.99, dt.date(2026, 10, 3))
    assert netflix.active and netflix.next_due == dt.date(2027, 1, 2)
    assert recurring.recent_rise(netflix, END)

    # A rise seen once counts when the old price held; a price cut isn't a rise
    assert found(monthly("SPOTIFY", [12.99] * 5 + [13.99]))["SPOTIFY"].rise[:2] == (12.99, 13.99)
    assert found(monthly("SPOTIFY", [13.99] * 5 + [12.99]))["SPOTIFY"].rise is None


def test_shopping_isnt_a_subscription():
    # Weekly, but the amount keeps changing: groceries
    weekly = [(pd.Timestamp("2026-09-05") + pd.Timedelta(weeks=i), a, "SAFEWAY", "Groceries")
              for i, a in enumerate([82.1, 45.3, 120.4, 66.0, 98.7, 51.2, 140.9, 77.7])]
    # The same price, but no rhythm
    coffee = [(d, 5.25, "JJ BEAN", "Restaurants") for d in ["2026-11-01", "2026-11-02", "2026-11-09", "2026-11-10"]]
    assert found(weekly + coffee) == {}


def test_a_membership_among_a_stores_purchases():
    rows = monthly("AMAZON", [9.99] * 6, start="2026-06-14", category="Shopping")
    rows += [(d, a, "AMAZON", "Shopping") for d, a in [("2026-06-20", 35.5), ("2026-08-02", 120.0),
                                                       ("2026-09-15", 18.25), ("2026-11-28", 64.0)]]
    amazon = found(rows)["AMAZON"]
    assert (amazon.amount, amazon.cadence, len(amazon.charges), amazon.others) == (9.99, "Monthly", 6, True)


def test_bills_that_vary_and_ones_that_stopped():
    phone = monthly("FIDO MOBILE", [45.0, 47.31, 44.12, 46.80, 45.55, 48.02], start="2026-06-18")
    gym = monthly("FITNESS WORLD", [54.99] * 5, start="2026-03-01", category="Wellbeing/Health Care")
    old = monthly("OLD GYM", [40.0] * 5, start="2024-01-01")
    result = found(phone + gym + old)
    assert result["FIDO MOBILE"].varies and result["FIDO MOBILE"].rise is None, "currency-like swings aren't rises"
    assert result["FIDO MOBILE"].amount == pytest.approx(46.17, abs=0.01), "the middle of the latest six"
    assert not result["FITNESS WORLD"].active, "last charged in July: overdue since August"
    assert "OLD GYM" not in result, "stopped more than a year ago"
    assert [r.merchant for r in recurring.find(frame(phone + gym), pd.Timestamp(END))] == \
        ["FIDO MOBILE", "FITNESS WORLD"], "active first"


def test_a_missed_month_keeps_the_rhythm():
    rows = monthly("ROGERS INTERNET", [85.0] * 8, start="2026-04-22")
    del rows[3]
    assert found(rows)["ROGERS INTERNET"].cadence == "Monthly"
