"""Month in review (core/review.py, the /review page) and the month's score. Every transaction here is made up."""
import datetime as dt
from types import SimpleNamespace

import pandas as pd
import pytest

from core import repo, review, score
from core.overview import NEEDS, WANTS
from core.parsers import card_label
from pages.review.components import subtitle
from support import find_props, text_of, texts, transactions

FILES = [{"name": "a.csv", "card": "scotia_scene"}]
PAIRS = [
    {"good": "Groceries", "good_label": "Groceries", "bad": "Restaurants", "bad_label": "Eating out"},
    {"good": "Transit", "bad": "Rides"},
]
CATEGORIES = pd.DataFrame({
    "name": ["Groceries", "Transit", "Wellbeing/Health Care", "Restaurants", "Rides", "Shopping",
             "Recreation/entertainment", "Miscellaneous"],
    "necessity": [NEEDS, NEEDS, NEEDS, WANTS, WANTS, WANTS, WANTS, WANTS],
})


def spending(by_category):
    """Rows for {category: [January, February, March 2026 amounts]}."""
    rows = [(pd.Timestamp(f"2026-{m + 1:02d}-10"), category, float(amount))
            for category, amounts in by_category.items() for m, amount in enumerate(amounts) if amount]
    return pd.DataFrame(rows, columns=["Date", "Category", "Amount"])


# ---------- Which months, and the typical month ----------

def test_only_complete_months_have_a_review():
    dates = pd.Series(pd.to_datetime(["2026-01-05", "2026-02-14", "2026-03-28"]))
    months = review.months(dates, today=dt.date(2026, 4, 10))
    assert [str(m) for m in months] == ["2026-01", "2026-02", "2026-03"]

    # Data that stops before March's last week leaves March open
    dates = pd.Series(pd.to_datetime(["2026-01-05", "2026-03-20"]))
    assert [str(m) for m in review.months(dates, today=dt.date(2026, 4, 10))] == ["2026-01", "2026-02"]
    assert len(review.months(pd.Series([], dtype="datetime64[ns]"))) == 0


def test_the_month_asked_for_or_the_latest():
    available = pd.period_range("2026-01", "2026-03", freq="M")
    assert review.pick("2026-02", available) == pd.Period("2026-02", freq="M")
    assert review.pick("2026-04", available) == pd.Period("2026-03", freq="M"), "not over yet"
    assert review.pick("March", available) == pd.Period("2026-03", freq="M")
    assert review.pick(None, available) == pd.Period("2026-03", freq="M")
    assert review.pick("2026-02", pd.PeriodIndex([], freq="M")) is None
    assert review.note_key(pd.Period("2026-11", freq="M")) == review.note_key("2026-11") == "review_note:2026-11"


def test_the_typical_month_comes_from_the_months_before():
    month = pd.Period("2026-11", freq="M")
    assert [str(m) for m in review.basis(month, pd.Period("2025-01", freq="M"), count=6)] == [
        "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"], "not the month itself"
    assert [str(m) for m in review.basis(month, pd.Period("2026-09", freq="M"), count=6)] == ["2026-09", "2026-10"]
    assert len(review.basis(month, month, count=6)) == 0, "your first month has none before it"
    assert len(review.basis(month, pd.Period("2020-01", freq="M"))) == score.load_config()["typical_months"], \
        "as many as the eating-out score uses"


def test_everyday_spending_leaves_out_travel_unless_its_all_there_is():
    rows = spending({"Groceries": [100, 0, 0], "Travel": [900, 0, 0]})
    assert list(review.everyday(rows, ["Travel"])["Category"]) == ["Groceries"]
    only_travel = spending({"Travel": [900, 0, 0]})
    assert len(review.everyday(only_travel, ["Travel"])) == 1
    assert len(review.everyday(rows, [])) == 2


# ---------- Compared with your typical month ----------

def test_the_habit_pairs_come_first_then_the_biggest_others():
    rows = spending({
        "Restaurants": [100, 200, 300], "Groceries": [400, 400, 400], "Rides": [0, 0, 50], "Transit": [100, 100, 100],
        "Shopping": [300, 300, 0], "Recreation/entertainment": [50, 60, 70], "Wellbeing/Health Care": [20, 20, 20],
        "Miscellaneous": [10, 0, 30],
    })
    january, february, march = pd.period_range("2026-01", "2026-03", freq="M")
    lines, total = review.compare(rows, march, pd.PeriodIndex([january, february]), CATEGORIES, PAIRS)

    assert [line.label for line in lines] == [
        "Eating out", "Groceries", "Rides", "Transit", "Shopping", "Recreation/entertainment", "Everything else"]
    by_label = {line.label: line for line in lines}
    eating = by_label["Eating out"]
    assert (eating.month, eating.typical, eating.change, eating.judged) == (300, 150, 1.0, True), \
        "against January and February, not March itself"
    assert by_label["Groceries"].change == 0 and not by_label["Groceries"].judged, "a need isn't judged"
    assert (by_label["Rides"].typical, by_label["Rides"].change) == (0, None), "none in the months before: new"
    assert by_label["Shopping"].change == -1
    rest = by_label["Everything else"]
    assert rest.categories == ["Wellbeing/Health Care", "Miscellaneous"]
    assert (rest.month, rest.typical, rest.judged) == (50, 25, False), "typical: the middle of 30 and 20"
    assert (total.month, total.typical) == (970, 1030), "the middle of 980 and 1,080"


def test_one_category_left_over_keeps_its_name():
    rows = spending({
        "Restaurants": [100, 200, 300], "Groceries": [400, 400, 400], "Rides": [10, 10, 10], "Transit": [100, 100, 100],
        "Shopping": [300, 300, 0], "Recreation/entertainment": [50, 60, 70], "Wellbeing/Health Care": [20, 20, 20],
    })
    months = pd.period_range("2026-01", "2026-03", freq="M")
    lines, _ = review.compare(rows, months[-1], months[:-1], CATEGORIES, PAIRS)
    assert [line.name for line in lines][-1] == "Wellbeing/Health Care"
    assert review.EVERYTHING_ELSE not in [line.name for line in lines]


def test_your_first_month_has_nothing_to_compare_with():
    rows = spending({"Restaurants": [100, 0, 0], "Groceries": [400, 0, 0]})
    january = pd.Period("2026-01", freq="M")
    lines, total = review.compare(rows, january, review.basis(january, january), CATEGORIES, PAIRS)
    assert [(line.label, line.month, line.typical, line.change) for line in lines] == [
        ("Eating out", 100, None, None), ("Groceries", 400, None, None)]
    assert (total.month, total.typical, total.change) == (500, None, None)


# ---------- Worth a look ----------

def look_data():
    repo.import_transactions(FILES, transactions([
        ("2026-01-10", 50.0, "SAFEWAY", "scotia_scene", "Groceries"),
        ("2026-01-15", 30.0, "PHO HOA", "scotia_scene", "Restaurants"),
        ("2026-02-03", 60.0, "SAFEWAY", "scotia_scene", "Groceries"),
        ("2026-02-05", 25.0, "NEW CAFE", "scotia_scene", "Restaurants"),
        ("2026-02-06", 15.0, "NEW CAFE", "scotia_scene", "Restaurants"),
        ("2026-02-07", 80.0, "BOOK NOOK", "scotia_scene", "Shopping"),
        ("2026-02-09", 700.0, "AIR CANADA", "scotia_scene", "Travel"),
        ("2026-02-11", -30.0, "PHO HOA", "scotia_scene", "Restaurants"),
        ("2026-02-12", -5.0, "SAFEWAY", "scotia_scene", "Groceries"),
        ("2026-03-01", 10.0, "PHO HOA", "scotia_scene", "Restaurants"),
    ]))
    return repo.load_transactions()


def test_whats_worth_a_look(data_dir):
    raw = look_data()
    rise = SimpleNamespace(rise=(11.99, 12.99, dt.date(2026, 2, 2)), cadence="Monthly", merchant="SPOTIFY")
    found = [rise, SimpleNamespace(rise=(5.0, 6.0, dt.date(2026, 1, 2)), cadence="Monthly", merchant="EARLIER"),
             SimpleNamespace(rise=None, cadence="Monthly", merchant="SAME PRICE")]
    look = review.worth_a_look(raw, pd.Period("2026-02", freq="M"), note="  Cook on Sundays ", found=found,
                               set_aside=["Travel"])

    assert look.rises == [rise]
    assert look.new_places == [("BOOK NOOK", 80.0), ("NEW CAFE", 40.0)], "the flight isn't a new place"
    assert look.new_count == 2
    assert look.biggest == {"date": pd.Timestamp("2026-02-09"), "name": "AIR CANADA", "amount": 700.0,
                            "category": "Travel"}
    assert [(r.name, r.amount) for r in look.refunds] == [("PHO HOA", -30.0), ("SAFEWAY", -5.0)]
    assert look.refunds[0].purchase_date == pd.Timestamp("2026-01-15"), "the purchase it paid back"
    assert look.refunds[1].purchase_date is None, "no purchase for that amount"
    assert look.note == "Cook on Sundays"


def test_in_your_first_month_nowhere_is_new(data_dir):
    raw = look_data()
    look = review.worth_a_look(raw, pd.Period("2026-01", freq="M"), found=[])
    assert (look.new_places, look.new_count) == ([], 0)
    assert look.biggest["name"] == "SAFEWAY"
    assert not review.Look(), "nothing stood out"


def test_a_price_rise_reads_as_its_cadence():
    monthly = SimpleNamespace(rise=(11.99, 12.99, dt.date(2026, 2, 2)), cadence="Monthly")
    assert review.rise_text(monthly) == "$11.99 → $12.99 a month"
    assert review.rise_text(SimpleNamespace(rise=(30, 33, None), cadence="Every 3 months")) == "$30.00 → $33.00 every 3 months"


def test_trips_and_cards_in_the_month():
    trips = pd.DataFrame({"name": ["Lisbon", "Victoria", "Japan"],
                          "first_day": ["2026-12-01", "2026-11-07", "2026-10-28"],
                          "last_day": ["2026-12-05", "2026-11-09", "2026-11-02"]})
    november = pd.Period("2026-11", freq="M")
    assert [(name, f"{first:%m-%d}", f"{last:%m-%d}") for name, first, last in review.trips_in(trips, november)] == [
        ("Japan", "10-28", "11-02"), ("Victoria", "11-07", "11-09")]
    assert review.trips_in(trips.iloc[0:0], november) == []

    rows = pd.DataFrame({"Card": ["bmo_cashback", "scotia_scene", "scotia_scene", "scotia_momentum"],
                         "Date": pd.to_datetime(["2026-11-28", "2026-09-10", "2026-11-10", "2026-06-01"])})
    reach = review.card_reach(rows, november)
    assert reach == {"bmo_cashback": pd.Timestamp("2026-11-28"), "scotia_scene": pd.Timestamp("2026-11-10")}
    assert subtitle(november, reach, ["Travel"]) == (
        f"Nov 1–30, 2026 · 2 cards: {card_label('scotia_scene')} only to Nov 10 · travel set aside")


# ---------- The month's score ----------

def half_year(restaurants):
    repo.import_transactions(FILES, transactions([
        (f"2026-{m:02d}-12", float(amount), "SUSHI", "scotia_scene", "Restaurants")
        for m, amount in enumerate(restaurants, start=1)]))


def test_a_months_score_against_the_months_before(data_dir):
    half_year([300, 300, 300, 300, 300, 450])
    june = repo.month_score(dt.date(2026, 6, 1))
    assert (june["spent"], june["typical"], june["target"], june["target_source"]) == (450, 300, 300, "typical")
    assert (june["score"], june["label"]) == (2, "Way over")
    assert june["hits"] == [(dt.date(2026, m, 1), m < 6) for m in range(1, 7)]

    may = repo.month_score(dt.date(2026, 5, 1))
    assert (may["score"], may["label"]) == (7, "On target")
    assert may["hits"] == [(dt.date(2026, m, 1), True) for m in range(1, 6)]

    repo.set_setting(score.TARGET_SETTING, 500.0)
    june = repo.month_score(dt.date(2026, 6, 1))
    assert (june["score"], june["target_source"]) == (8, "set")
    assert all(hit for _, hit in june["hits"]), "all six under $500"


def test_no_score_without_data(data_dir):
    result = repo.month_score(dt.date(2026, 6, 1))
    assert (result["score"], result["label"], result["hits"]) == (None, "No data", [])


# ---------- The page ----------

def year_2025():
    """A finished year, so the page is the same whenever the tests run."""
    rows = []
    for m in range(1, 13):
        rows.append((f"2025-{m:02d}-08", 400.0, "SAFEWAY", "scotia_scene", "Groceries"))
        rows.append((f"2025-{m:02d}-12", 240.0 if m == 12 else 300.0, "PHO HOA", "scotia_scene", "Restaurants"))
    rows += [
        ("2025-11-15", 80.0, "CEDAR OUTFITTERS", "scotia_scene", "Shopping"),
        ("2025-12-03", -80.0, "CEDAR OUTFITTERS", "scotia_scene", "Shopping"),
        ("2025-12-18", 900.0, "AIR CANADA", "scotia_scene", "Travel"),
        ("2025-12-28", 35.0, "BOOK NOOK", "scotia_scene", "Shopping"),
    ]
    repo.import_transactions(FILES, transactions(rows))


def test_the_review_page_with_no_data(client):
    page = client.visit("/review")
    assert "".join(texts(find_props(page, "review-empty"))) == "No transactions yet. Import a statement to get started."


def test_the_review_page(client):
    year_2025()
    page = client.visit("/review")
    words = texts(page)
    assert "December in review" in words
    assert "Month in review" in words and "Dashboard" in words, "the Overview's tabs"
    assert any(w.startswith("Dec 1–31, 2025 · 1 card") for w in words)
    assert "/ 10 · Great month" in words, "$240 against a typical $300"
    assert "12 of 12 months" in words and "Filled squares are the months at or under it, up to December" in words
    assert "Plus $900 of travel, not counted here" in words
    assert "1 place you hadn't been to" in words, "the flight doesn't count"
    assert any("for a purchase on Nov 15" in w for w in words), "the refund found its purchase"
    assert '"href": "/merchant?name=BOOK+NOOK"' in text_of(page)
    assert "January ›" in words and '"href": "/review?month=2025-11"' in text_of(page)

    page = client.visit("/review", "?month=2025-01")
    words = texts(page)
    assert "January in review" in words and "‹ December" in words
    assert "Nothing to compare with yet" in words, "the first month has no months before it"
    assert '"href": "/review?month=2025-02"' in text_of(page)
    assert find_props(page, "review-note-month")["data"] == "2025-02"


def test_the_score_and_the_table_agree_on_the_typical_month(client, monkeypatch):
    real = score.load_config()
    monkeypatch.setattr(score, "load_config", lambda: {**real, "typical_months": 6})
    # Eating out that grows through 2025, with none in September: counting December
    # itself, or a different number of months, would give a different typical month
    rows = [(f"2025-{m:02d}-12", 100.0 * m, "PHO HOA", "scotia_scene", "Restaurants") for m in range(1, 13) if m != 9]
    rows += [(f"2025-{m:02d}-28", 400.0, "SAFEWAY", "scotia_scene", "Groceries") for m in range(1, 13)]  # to December's end
    repo.import_transactions(FILES, transactions(rows))
    assert repo.month_score(dt.date(2025, 12, 1))["typical"] == 750, "the middle of 600, 700, 800, 0, 1,000, 1,100"

    words = texts(client.visit("/review", "?month=2025-12"))
    assert "$1,200 against your typical month, $750." in words, "the score tile"
    row = words.index("Eating out")
    assert words[row:row + 4] == ["Eating out", "$1,200", "$750", "+60%"], "the table"
    assert "39% above your typical month ($1,150)" in words, "everyday spending, from the same six months"


def test_a_note_for_next_month(client):
    year_2025()
    page = client.visit("/review", "?month=2025-11")
    assert find_props(page, "review-note-month")["data"] == "2025-12"

    def save(text, month="2025-12", status=200):
        return client.call(("review-note-save", "n_clicks"), {
            ("review-note-save", "n_clicks"): 1, ("review-note", "value"): text, ("review-note-month", "data"): month,
        }, status=status)

    assert save("  Cook on Sundays  ")["review-note-status"]["children"] == "Saved."
    assert repo.get_setting(review.note_key("2025-12")) == "Cook on Sundays"
    assert find_props(client.visit("/review", "?month=2025-11"), "review-note")["value"] == "Cook on Sundays"
    words = texts(client.visit("/review", "?month=2025-12"))
    assert "Last month's note to yourself" in words and "“Cook on Sundays”" in words

    assert save("")["review-note-status"]["children"] == "Note cleared."
    assert repo.get_setting(review.note_key("2025-12")) is None
    save("x", month="not a month", status=204)


@pytest.mark.parametrize("path", ["/review", "/review?month=2025-06"])
def test_the_review_page_before_a_month_is_over(client, path):
    today = dt.date.today()
    repo.import_transactions(FILES, transactions([(today.isoformat(), 20.0, "PHO HOA", "scotia_scene", "Restaurants")]))
    page, _, search = path.partition("?")
    words = texts(client.visit(page, "?" + search if search else ""))
    assert any(w.startswith("Your first month isn't over yet") for w in words)
