"""The What-if planner (core/whatif.py, /tools/whatif). Every transaction here is made up."""
import pytest

from core import merchant, repo, trips, whatif
from core.whatif import Basis, Habit
from support import find_props, texts, transactions

FILES = [{"name": "a.csv", "card": None}]
PLACES = ["PHO HOA", "SUSHI BAR", "TACO SPOT", "NOODLE HOUSE"]
BASIS = Basis(months=["2025-01", "2025-02", "2025-03"], eating=Habit("Restaurants", 10, 20.0, 200.0),
              rides=Habit("Rides", 2, 27.5, 50.0), transit=100.0, fare=3.20,
              subscriptions=[{"id": "s0", "name": "Netflix", "monthly": 16.49},
                             {"id": "s1", "name": "Spotify", "monthly": 11.99}])


def first_quarter():
    """
    January to March 2025. Eating out: 10 at $20, 8 at $25, 12 at $20 (and a
    meal on a trip). Rides: 4 at $30, none, 2 at $25. A $100 transit pass and
    two streaming services each month.
    """
    rows = []

    def meals(month, count, each):
        rows.extend((f"2025-{month:02d}-{day:02d}", each, PLACES[day % 4], "scotia_scene", "Restaurants")
                    for day in range(1, count + 1))

    meals(1, 10, 20.0)
    meals(2, 8, 25.0)
    meals(3, 12, 20.0)
    rows += [(f"2025-01-{d:02d}", 30.0, "UBER TRIP", "scotia_scene", "Rides") for d in (3, 5, 18, 27)]
    rows += [("2025-03-09", 25.0, "UBER TRIP", "scotia_scene", "Rides"),
             ("2025-03-24", 25.0, "LYFT RIDE", "scotia_scene", "Rides")]
    for m in (1, 2, 3):
        rows += [(f"2025-{m:02d}-01", 100.0, "COMPASS PASS", "scotia_scene", "Transit"),
                 (f"2025-{m:02d}-02", 11.99, "SPOTIFY", "scotia_scene", "Recreation/entertainment"),
                 (f"2025-{m:02d}-04", 16.49, "NETFLIX", "scotia_scene", "Recreation/entertainment")]
    rows += [("2025-02-15", 90.0, "WHISTLER GRILL", "scotia_scene", "Restaurants"),  # on a trip: travel
             ("2025-03-28", 40.0, "SAFEWAY", "scotia_scene", "Groceries")]            # March's last week
    repo.import_transactions(FILES, transactions(rows))
    repo.add_trip("Whistler", "2025-02-14", "2025-02-16")


# ---------- A typical month ----------

def test_a_typical_month_from_your_spending(data_dir):
    first_quarter()
    categories = repo.categories()
    spend = trips.apply(repo.load_transactions(spending=True), repo.trips(), categories)
    b = whatif.basis(spend, repo.load_transactions(), categories, config=whatif.DEFAULT)

    assert b.months == ["2025-01", "2025-02", "2025-03"]
    assert b.eating == Habit("Restaurants", count=10, each=20.0, total=200.0), "the trip's meal is travel"
    assert b.rides == Habit("Rides", count=2, each=27.5, total=50.0), "each: the middle of $30 and $25"
    assert (b.transit, b.fare) == (100.0, 3.20)
    assert [(s["name"], s["monthly"]) for s in b.subscriptions] == [
        (merchant.display("NETFLIX"), 16.49), (merchant.display("SPOTIFY"), 11.99)], "a transit pass isn't one"
    assert [s["id"] for s in b.subscriptions] == ["s0", "s1"]
    assert Basis.from_dict(b.to_dict()) == b


def test_no_typical_month_before_one_is_over(data_dir):
    categories = repo.categories()
    empty = repo.load_transactions()
    assert whatif.basis(empty, empty, categories, config=whatif.DEFAULT) is None


# ---------- Changes ----------

def test_what_the_changes_save():
    p = whatif.plan(BASIS, fewer_meals=3, swapped_rides=1, cancelled=["s1"], goal=1000)
    assert p.eating == pytest.approx(3 * 20 * 12)
    assert (p.eating_now, p.eating_new) == (200, 140)
    assert p.rides == pytest.approx((27.5 - 3.20) * 12), "a ride's cost, less the fare"
    assert p.share_now == pytest.approx(50 / 150)
    assert p.share_new == pytest.approx(22.5 / (100 + 3.20 + 22.5))
    assert p.subscriptions == pytest.approx(11.99 * 12)
    assert p.total == pytest.approx(720 + 291.6 + 143.88)
    assert p.goal_months == 11, "$1,000 at $96.29 a month"


def test_changes_stay_within_your_habits():
    p = whatif.plan(BASIS, fewer_meals=50, swapped_rides=-3)
    assert p.eating == pytest.approx(10 * 20 * 12) and p.eating_new == 0
    assert p.rides == 0
    assert whatif.plan(BASIS, swapped_rides=9).rides == pytest.approx(2 * (27.5 - 3.20) * 12)
    cheap = Basis(months=BASIS.months, rides=Habit("Rides", 4, 3.00, 12.0), transit=None)
    p = whatif.plan(cheap, swapped_rides=2)
    assert p.rides == 0, "a ride cheaper than a fare saves nothing"
    assert p.share_now is None and p.eating_now is None


def test_a_goal_needs_savings_and_a_cost():
    assert whatif.plan(BASIS, fewer_meals=1).goal_months is None
    assert whatif.plan(BASIS, goal=500).goal_months is None
    assert whatif.plan(BASIS, cancelled=["s0", "s1"], goal=341.76).goal_months == 12, "exactly a year's savings"
    assert whatif.plan(BASIS, cancelled=["s0", "s1"], goal=341.77).goal_months == 13, "a cent more: one more month"


# ---------- The page ----------

def update(client, data, meals=0, rides=0, subs=(), goal=None, goal_name=None):
    return client.call(("whatif-meals", "value"), {
        ("whatif-meals", "value"): meals, ("whatif-rides", "value"): rides, ("whatif-subs", "value"): list(subs),
        ("whatif-goal", "value"): goal, ("whatif-goal-name", "value"): goal_name, ("whatif-basis", "data"): data,
    })


def test_the_page_with_no_data(client):
    words = texts(client.visit("/tools/whatif"))
    assert "What if" in words and "No transactions yet. " in words


def test_the_page(client):
    first_quarter()
    page = client.visit("/tools/whatif")
    data = find_props(page, "whatif-basis")["data"]
    assert Basis.from_dict(data) == whatif.basis(
        trips.apply(repo.load_transactions(spending=True), repo.trips(), repo.categories()),
        repo.load_transactions(), repo.categories())
    words = texts(page)
    assert "You eat out about 10 times a month, at $20 a visit." in words
    assert "You take about 2 rides a month, at $28 each. A transit fare is $3.20." in words
    assert find_props(page, "whatif-meals")["max"] == 10

    out = update(client, data, meals=3, rides=1, subs=["s1"], goal=1000, goal_name="Japan trip")
    assert out["whatif-meals-value"]["children"] == "3 fewer · $720 a year"
    assert out["whatif-rides-value"]["children"] == "1 a month · $292 a year"
    assert out["whatif-subs-value"]["children"] == "$144 a year."
    words = texts(out["whatif-result"]["children"])
    assert ["You'd keep", "$1,155", " a year", "About $96 a month"] == words[1:5]
    assert "7 → 10" in words, "$140 against a typical $200"
    assert "33% → 18%" in words
    assert "Japan trip: about 11 months of these savings." in words

    out = update(client, data)
    assert out["whatif-meals-value"]["children"] == "No change"
    assert "Pick a change and a cost to see how long it would take." in texts(out["whatif-result"]["children"])
