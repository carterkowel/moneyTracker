"""
The card comparison's numbers (core.cards). The cards here are made up, so
the hand-worked answers don't change when real cards do.
"""
import itertools

import numpy as np
import pandas as pd
import pytest

from core.cards import catalog as cat
from core.cards import engine
from core.cards.spending import Spending, classify, monthly_spending, what_if

CATEGORIES = {"categories": [
    {"key": "groceries", "name": "Groceries", "from": ["Groceries"]},
    {"key": "sobeys", "name": "Sobeys-family stores", "within": "groceries", "merchants": ["SAFEWAY"]},
    {"key": "dining", "name": "Dining", "from": ["Restaurants"], "merchants": ["UBER EATS"]},
    {"key": "transit", "name": "Transit", "from": ["Transportation"]},
    {"key": "carshare", "name": "Car share", "merchants": ["EVO", "EVO CAR SHARE"]},
    {"key": "other", "name": "Everything else", "merchants": ["COSTCO WHOLESALE"]},
]}
GROCER = {"id": "grocer", "name": "Grocer Card", "annual_fee": 0, "base": 0.5,
          "tiers": [{"categories": ["groceries"], "rate": 3, "cap": 500, "per": "month"}]}
FLAT = {"id": "flat", "name": "Flat Card", "annual_fee": 0, "base": 1}
DINE = {"id": "dine", "name": "Dine Card", "annual_fee": 120, "first_year_fee": 0,
        "earn": "points", "point_value_cents": 1.25, "base": 1,
        "tiers": [{"categories": ["dining"], "rate": 4, "cap": 2000, "per": "year"}],
        "welcome": {"text": "Made up", "value": 100}}
PICKER = {"id": "picker", "name": "Picker Card", "annual_fee": 0, "base": 0.5,
          "choose": {"count": 2, "rate": 2, "options": ["groceries", "dining", "transit"]}}
PREMIUM = {"id": "premium", "name": "Premium Card", "annual_fee": 120, "base": 4}


def make_catalog(*cards):
    return cat.build({"cards": list(cards)}, CATEGORIES)


def spending(monthly, months=12, by_card=None):
    """Spending from {key: amount per month, or a list of monthly amounts}."""
    keys = [c["key"] for c in CATEGORIES["categories"]]
    total = np.zeros((len(keys), months))
    for key, amounts in monthly.items():
        total[keys.index(key)] = amounts
    cards = {}
    for card, parts in (by_card or {}).items():
        cards[card] = np.zeros((len(keys), months))
        for key, amounts in parts.items():
            cards[card][keys.index(key)] = amounts
    return Spending(keys=keys, months=[f"2026-{m + 1:02d}" for m in range(months)], total=total, by_card=cards)


def transactions(rows):
    """(date, amount, merchant, category, card) rows shaped like repo.load_transactions()."""
    df = pd.DataFrame(rows, columns=["Date", "Amount", "Merchant", "Category", "Card"])
    df["Date"] = pd.to_datetime(df["Date"])
    df["Description"] = df["Merchant"].fillna("") + " #12 VANCOUVER BC"
    return df


# ---------- Sorting spending ----------

def test_spending_is_sorted_by_merchant_first_then_by_category():
    catalog = make_catalog(FLAT)
    rows = transactions([
        ("2026-01-02", 10, "SAFEWAY", "Groceries", "flat"),  # a store with its own rates
        ("2026-01-03", 10, "UBER EATS", "Transportation", "flat"),  # delivery is dining, whatever the category
        ("2026-01-04", 10, "COSTCO WHOLESALE", "Groceries", "flat"),  # cards don't count it as groceries
        ("2026-01-05", 10, "EVO CAR SHARE", "Transportation", "flat"),
        ("2026-01-06", 10, "EVOLVE STRENGTH", "Transportation", "flat"),  # starts with EVO, but a different word
        ("2026-01-07", 10, "SAVE ON FOODS", "groceries", "flat"),  # categories match whatever the case
        ("2026-01-08", 10, "SOMEWHERE", "Uncategorized", "flat"),
        ("2026-01-09", 10, None, "Restaurants", "flat"),  # no merchant name stored: worked out from the description
    ])
    rows.loc[7, "Description"] = "SQ *UBER EATS #55 TORONTO ON"
    assert classify(rows, catalog.categories).tolist() == [
        "sobeys", "dining", "other", "carshare", "transit", "groceries", "other", "dining"]


def test_monthly_spending_counts_empty_months_and_offsets_refunds():
    catalog = make_catalog(FLAT)
    rows = transactions([
        ("2026-01-02", 100, "SAVE ON FOODS", "Groceries", "flat"),
        ("2026-01-09", -30, "SAVE ON FOODS", "Groceries", "flat"),  # a refund lowers the month
        ("2026-03-02", 50, "PIZZA PLACE", "Restaurants", "grocer"),
        ("2026-03-05", -80, "PIZZA PLACE", "Restaurants", "grocer"),  # more refunded than bought: counts as $0
    ])
    months = pd.period_range("2026-01", "2026-03", freq="M")
    result = monthly_spending(rows, months, catalog.categories)

    assert result.months == ["2026-01", "2026-02", "2026-03"]
    assert result.total[result.keys.index("groceries")].tolist() == [70, 0, 0]
    assert result.total[result.keys.index("dining")].tolist() == [0, 0, 0]
    assert set(result.by_card) == {"flat", "grocer"}
    assert result.per_year()[result.keys.index("groceries")] == pytest.approx(70 * 4)


# ---------- What one card earns ----------

def test_a_monthly_cap_counts_in_the_months_you_go_over_it():
    catalog = make_catalog(GROCER)
    # $500 a month on average, but $700 in half the months and $300 in the others
    data = spending({"groceries": [700, 300] * 6, "other": 100})
    rewards = engine.annual_rewards(catalog.card("grocer"), data.total, catalog)

    over = 500 * 0.03 + 200 * 0.005  # a $700 month: $500 at 3%, the rest at the base rate
    under = 300 * 0.03
    assert rewards == pytest.approx(6 * over + 6 * under + 12 * 100 * 0.005)
    assert rewards < 12 * 500 * 0.03 + 12 * 100 * 0.005, "less than averaging first would say"

    detail = engine.detail(catalog.card("grocer"), data.total, catalog)
    (cap,) = detail.caps
    assert (cap.months_over, cap.months, cap.reached) == (6, 12, True)
    assert detail.rewards == pytest.approx(rewards)


def test_points_become_a_percent_and_a_yearly_cap_applies_to_a_typical_year():
    catalog = make_catalog(DINE)
    # Six months of data at $300 a month of dining is $3,600 a year
    data = spending({"dining": 300, "other": 50}, months=6)
    rewards = engine.annual_rewards(catalog.card("dine"), data.total, catalog)

    dining = 2000 * 0.05 + 1600 * 0.0125  # 4 points at 1.25 cents is 5%, then the base 1.25% past the cap
    assert rewards == pytest.approx(dining + 600 * 0.0125)

    (cap,) = engine.detail(catalog.card("dine"), data.total, catalog).caps
    assert cap.yearly_spend == pytest.approx(3600) and cap.reached


def test_a_stores_spending_counts_as_its_parent_unless_the_card_names_it():
    store_card = {"id": "store", "name": "Store Card", "base": 1,
                  "tiers": [{"categories": ["sobeys"], "rate": 5}, {"categories": ["groceries"], "rate": 2}]}
    catalog = make_catalog(GROCER, store_card)
    data = spending({"sobeys": 100})
    assert engine.annual_rewards(catalog.card("grocer"), data.total, catalog) == pytest.approx(1200 * 0.03)
    assert engine.annual_rewards(catalog.card("store"), data.total, catalog) == pytest.approx(1200 * 0.05)


def test_a_card_where_you_choose_categories_picks_your_biggest():
    catalog = make_catalog(PICKER)
    data = spending({"groceries": 400, "dining": 50, "transit": 200})
    variant, rewards = engine.best_variant(catalog.card("picker"), data.total, catalog)
    assert set(variant.chosen) == {"groceries", "transit"}
    assert rewards == pytest.approx(12 * (600 * 0.02 + 50 * 0.005))


# ---------- Combinations ----------

def test_the_best_split_puts_each_kind_of_spending_on_the_card_that_earns_most():
    catalog = make_catalog(GROCER, FLAT, DINE)
    data = spending({"groceries": 400, "dining": 100, "other": 300},
                    by_card={"flat": {"groceries": 400, "dining": 100, "other": 300}})
    result = engine.compare(catalog, data)

    # You hold only the flat card, so there is nothing of yours to split
    assert result.best_split is None
    assert result.now.card_ids == ["flat"] and result.now.rewards == pytest.approx(12 * 800 * 0.01)

    # Grocer for groceries beats 1%; the rest stays on the flat card
    pair = result.best_pair
    assert pair.card_ids == ["grocer", "flat"]
    assert pair.parts[0].keys == ["groceries"] and pair.parts[1].keys == ["dining", "other"]
    assert pair.net == pytest.approx(12 * (400 * 0.03 + 400 * 0.01))
    assert pair.net > result.best_single.net


def test_the_cards_you_hold_are_split_between_too():
    catalog = make_catalog(GROCER, FLAT, PREMIUM)
    data = spending({"groceries": 400, "other": 300},
                    by_card={"grocer": {"groceries": 100}, "flat": {"groceries": 300, "other": 300}})
    result = engine.compare(catalog, data)

    assert [c.id for c in result.held] == ["grocer", "flat"]
    split = result.best_split
    assert {p.card.id: p.keys for p in split.parts} == {"grocer": ["groceries"], "flat": ["other"]}
    assert split.net == pytest.approx(12 * (400 * 0.03 + 300 * 0.01))
    assert split.net > result.now.net


def test_first_year_counts_fee_waivers_and_welcome_offers():
    catalog = make_catalog(FLAT, DINE)
    data = spending({"dining": 100})
    result = engine.compare(catalog, data)
    dine = next(o for o in result.singles if o.card_ids == ["dine"])
    assert dine.net == pytest.approx(1200 * 0.05 - 120)
    assert dine.net_first_year == pytest.approx(1200 * 0.05 + 100)

    first_year = engine.compare(catalog, data, first_year=True)
    assert first_year.singles[0].card_ids == ["dine"], "with the fee waived it comes out ahead"


def test_welcome_offers_you_cant_get_are_left_out():
    bank_card = {**DINE, "id": "bank_two", "name": "Bank Two", "issuer": "Bank",
                 "welcome": {"text": "New customers only", "value": 100, "new_to_issuer": True}}
    other = {**DINE, "id": "elsewhere", "name": "Elsewhere", "issuer": "Other Bank",
             "welcome": {"text": "Anyone", "value": 100, "new_to_issuer": True}}
    held = {**DINE, "issuer": "Bank"}
    catalog = engine.for_you(make_catalog(held, bank_card, other),
                             spending({"dining": 100}, by_card={"dine": {"dining": 100}}))

    mine = catalog.card("dine")
    assert (mine.welcome_value, mine.fee_first_year, mine.welcome_blocked) == (0, 120, "you have this card")
    assert catalog.card("bank_two").welcome_value == 0 and catalog.card("bank_two").fee_first_year == 0
    assert catalog.card("bank_two").welcome_blocked == "you have a Bank card"
    assert catalog.card("elsewhere").welcome_value == 100


def test_spending_on_cards_the_catalog_lacks_is_reported_not_guessed():
    catalog = make_catalog(FLAT)
    data = spending({"other": 100}, by_card={"flat": {"other": 60}, "mystery": {"other": 40}})
    now, unknown = engine.current_setup(data, catalog)
    assert now.rewards == pytest.approx(12 * 60 * 0.01)
    assert unknown == pytest.approx(12 * 40)


def test_no_spending_still_ranks_every_card():
    catalog = make_catalog(FLAT, DINE)
    result = engine.compare(catalog, spending({}))
    assert [o.card_ids for o in result.singles] == [["flat"], ["dine"]]
    assert result.best_pair is None and result.now is None


def test_the_best_assignment_matches_trying_every_one():
    rng = np.random.default_rng(7)
    catalog = make_catalog(GROCER, FLAT, DINE, PICKER)
    data = spending({k: rng.uniform(0, 600, 12) for k in ["groceries", "sobeys", "dining", "transit", "other"]})
    subsets = engine.Subsets(data.total, catalog)
    cards = list(catalog.cards[:3])

    best, masks = engine.best_assignment(subsets, cards)

    n = len(subsets.active)
    brute = max(
        sum(subsets.net(card, False)[sum(1 << b for b in range(n) if owner[b] == j)] for j, card in enumerate(cards))
        for owner in itertools.product(range(len(cards)), repeat=n)
    )
    assert best == pytest.approx(brute)
    assert sum(subsets.net(card, False)[m] for card, m in zip(cards, masks)) == pytest.approx(best)
    assert sorted(b for m in masks for b in range(n) if m >> b & 1) == list(range(n)), "every kind on one card"


def test_break_even_is_where_a_fee_card_starts_paying_for_itself():
    catalog = make_catalog(FLAT, PREMIUM)
    data = spending({"other": 1000})
    monthly = engine.break_even(catalog.card("premium"), data, [catalog.card("flat")], catalog)
    # 3 points more than the flat card pays a $120 fee at $120 / 0.03 a year
    assert monthly == pytest.approx(120 / 0.03 / 12, rel=1e-3)

    assert engine.break_even(catalog.card("flat"), data, [catalog.card("premium")], catalog) is None, "no fee"
    richer = make_catalog(PREMIUM, {"id": "rich", "name": "Rich", "base": 5})
    assert engine.break_even(richer.card("premium"), data, [richer.card("rich")], richer) is None, "never ahead"


# ---------- What-if ----------

def test_what_if_amounts_keep_your_monthly_pattern_and_card_split():
    data = spending({"groceries": [100, 300] * 6},
                    by_card={"grocer": {"groceries": [50, 150] * 6}, "flat": {"groceries": [50, 150] * 6}})
    keys = data.keys
    target = [0.0] * len(keys)
    target[keys.index("groceries")] = 4800  # double
    target[keys.index("dining")] = 1200  # new: none before

    changed = what_if(data, target)
    assert changed.total[keys.index("groceries")].tolist() == [200, 600] * 6
    assert changed.total[keys.index("dining")].tolist() == [100] * 12
    assert changed.per_year()[keys.index("dining")] == pytest.approx(1200)
    assert changed.by_card["grocer"][keys.index("dining")].tolist() == [50] * 12, "split like the rest"


def test_spending_survives_the_trip_through_the_browser():
    data = spending({"groceries": [100.123] * 12}, by_card={"flat": {"groceries": 100}})
    keys = list(reversed(data.keys))  # say the reward categories were reordered since
    back = Spending.from_dict(data.to_dict(), keys)
    assert back.keys == keys
    assert back.total[keys.index("groceries")].tolist() == [100.12] * 12
    assert back.by_card["flat"][keys.index("groceries")].tolist() == [100] * 12


# ---------- The catalog ----------

def test_the_shipped_catalog_loads_and_says_where_each_card_came_from():
    catalog = cat.load()
    assert len(catalog.cards) >= 3
    for card in catalog.cards:
        assert card.source_url.startswith("https://"), card.id
        assert card.last_verified, card.id
        assert card.short, card.id
    for key in ("bmo_cashback", "scotia_momentum", "scotia_scene"):
        assert catalog.card(key) is not None, f"{key} matches the card ids in your data"


@pytest.mark.parametrize("bad, message", [
    ({"id": "x", "name": "X", "tiers": [{"categories": ["nope"], "rate": 1}]}, "unknown reward categories"),
    ({"id": "x", "name": "X", "tiers": [{"categories": ["dining"], "rate": 1, "cap": 100}]}, "needs a period"),
    ({"id": "x", "name": "X", "base": -1}, "can't be negative"),
    ({"id": "x", "name": "X", "annual_fee": "lots"}, "should be a number"),
    ({"id": "", "name": "X"}, "needs an id"),
])
def test_a_card_that_doesnt_make_sense_is_refused(bad, message):
    with pytest.raises(cat.CatalogError, match=message):
        make_catalog(bad)


def test_custom_cards_that_dont_make_sense_are_skipped():
    keys = make_catalog().keys
    saved = [{"id": "custom-1", "name": "Mine", "base": 2},
             {"id": "custom-2", "name": "Broken", "tiers": [{"categories": ["gone"], "rate": 5}]},
             {"name": "No id"}]
    assert [c.name for c in cat.custom_cards(saved, keys)] == ["Mine"]
