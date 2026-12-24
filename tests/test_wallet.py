"""
Your cards in use (core/cards/wallet.py, /tools/cards/yours). The cards are
made up, so the hand-worked answers don't change when real cards do.
"""
from urllib.parse import urlencode

import pandas as pd
import pytest

from components.period_filter import period_ids
from core import repo
from core.cards import catalog as cat
from core.cards import wallet
from support import find_props, id_key, text_of, texts, transactions

CATEGORIES = {"categories": [
    {"key": "groceries", "name": "Groceries", "from": ["Groceries"]},
    {"key": "sobeys", "name": "Sobeys-family stores", "within": "groceries", "merchants": ["SAFEWAY"]},
    {"key": "dining", "name": "Dining", "from": ["Restaurants"]},
    {"key": "other", "name": "Everything else"},
]}
GROCER = {"id": "grocer", "name": "Grocer Card", "annual_fee": 0, "base": 0.5,
          "tiers": [{"categories": ["groceries"], "rate": 3, "cap": 500, "per": "month"}]}
FLAT = {"id": "flat", "name": "Flat Card", "annual_fee": 0, "base": 1}
MONTHS = pd.period_range("2025-09", "2025-11", freq="M")


def make_catalog(*cards):
    return cat.build({"cards": list(cards), "last_checked": "2026-12-13"}, CATEGORIES)


def three_months():
    """
    (date, amount, description, card, category) rows. Groceries mostly on
    the grocery card, $600 of it in November, past its $500 cap; one grocery
    run a month and dinners on the wrong card; shopping on the right one.
    """
    rows = []
    for m in (9, 10, 11):
        for d in (2, 9, 16, 23, 30):
            rows.append((f"2025-{m:02d}-{d:02d}", 120.0 if m == 11 else 90.0, "SAVE ON FOODS", "grocer", "Groceries"))
        rows += [(f"2025-{m:02d}-05", 70.80, "SAVE ON FOODS", "flat", "Groceries"),
                 (f"2025-{m:02d}-14", 213.33, "CEDAR OUTFITTERS", "flat", "Shopping"),
                 (f"2025-{m:02d}-21", 117.33, "PHO HOA", "grocer", "Restaurants")]
    rows += [("2025-10-18", -20.0, "SAVE ON FOODS", "grocer", "Groceries"),   # refunds aren't counted
             ("2025-10-19", 40.0, "CORNER STORE", "amex_gold", "Shopping")]    # nor cards the catalog lacks
    return rows


def frame(rows):
    df = pd.DataFrame(rows, columns=["Date", "Amount", "Description", "Card", "Category"])
    df["Date"] = pd.to_datetime(df["Date"])
    df["Merchant"] = df["Description"]
    df["id"] = range(1, len(df) + 1)
    return df


# ---------- The guide ----------

def test_the_guide_puts_each_kind_on_your_best_card():
    catalog = make_catalog(GROCER, FLAT)
    w = wallet.compare(frame(three_months()), MONTHS, catalog)
    assert [c.id for c in w.held] == ["grocer", "flat"]
    assert w.primary.id == "flat", "1% on everything no card names, against 0.5%"
    uses = {u.key: u for u in w.uses}
    assert set(uses) == {"groceries", "dining", "other"}
    groceries = uses["groceries"]
    assert (groceries.card.id, groceries.rate, groceries.cap, groceries.per) == ("grocer", 3, 500, "month")
    assert (groceries.then.id, groceries.then_rate) == ("flat", 1), "past the cap, the flat card's 1% beats 0.5%"
    assert (uses["dining"].card.id, uses["dining"].cap) == ("flat", None)


def test_past_a_cap_with_nothing_better_the_same_card_keeps_earning():
    catalog = make_catalog(GROCER)
    rows = frame([r for r in three_months() if r[3] == "grocer"])
    groceries = next(u for u in wallet.compare(rows, MONTHS, catalog).uses if u.key == "groceries")
    assert (groceries.then, groceries.then_rate) == (None, 0.5)


def test_rates_before_and_past_a_cap():
    catalog = make_catalog(GROCER, FLAT)
    grocer, flat = catalog.cards
    assert wallet.rate_for(grocer, "groceries", catalog) == 3
    assert wallet.rate_for(grocer, "groceries", catalog, past_cap=True) == 0.5
    assert wallet.rate_for(grocer, "sobeys", catalog) == 3, "a store counts as its parent unless the card names it"
    assert wallet.rate_for(flat, "dining", catalog) == 1


# ---------- Stores that don't take every card ----------

PICKY = {"categories": [
    *CATEGORIES["categories"][:-1],
    {"key": "warehouse", "name": "Warehouse club", "note": "Takes only Mastercard", "within": "other",
     "takes": ["mastercard"], "merchants": ["COSTCO"]},
    CATEGORIES["categories"][-1],
]}
AMEX = {"id": "amex", "name": "Amex Card", "network": "amex", "base": 2}
MASTERCARD = {"id": "mc", "name": "Mastercard Card", "network": "mastercard", "base": 1}
WAREHOUSE_ROWS = [("2025-09-06", 200.0, "COSTCO WHOLESALE", "mc", "Groceries"),
                  ("2025-09-07", 50.0, "CEDAR OUTFITTERS", "amex", "Shopping"),
                  ("2025-10-07", 30.0, "PHO HOA", "mc", "Restaurants")]


def picky_catalog():
    return cat.build({"cards": [AMEX, MASTERCARD], "last_checked": "2026-12-13"}, PICKY)


def test_a_store_that_takes_one_network_goes_on_a_card_it_takes():
    w = wallet.compare(frame(WAREHOUSE_ROWS), MONTHS, picky_catalog())
    assert w.primary.id == "amex", "2% on everything else"
    assert {u.key: u.card.id for u in w.uses} == {"warehouse": "mc", "dining": "amex", "other": "amex"}
    assert [(m.key, m.used, m.better) for m in w.missed] == [("dining", "mc", "amex")], \
        "Costco on the Mastercard isn't a miss: Costco doesn't take the Amex"
    assert w.best == pytest.approx(w.earned + 30 * 0.01)
    assert wallet.taken(picky_catalog().card("mc"), "warehouse", picky_catalog())
    assert not wallet.taken(picky_catalog().card("amex"), "warehouse", picky_catalog())


def test_the_pages_say_why_a_store_goes_on_another_card(client, monkeypatch):
    monkeypatch.setattr(cat, "load", picky_catalog)
    repo.import_transactions([{"name": "a.csv", "card": None}], transactions(WAREHOUSE_ROWS))
    words = texts(show(client))
    at = words.index("Warehouse club")
    assert words[at:at + 4] == ["Warehouse club", "Mastercard Card", "1% back", "Takes only Mastercard."]

    page = client.visit("/merchant", "?" + urlencode({"name": "COSTCO WHOLESALE"}))
    assert "Mastercard Card, 1%. Takes only Mastercard." in texts(page), "the merchant page's best card"


# ---------- What paying with another card cost ----------

def test_what_you_missed_worked_by_hand():
    w = wallet.compare(frame(three_months()), MONTHS, make_catalog(GROCER, FLAT))

    # Your cards, the bank's way. Sep and Oct: groceries 450 x 3% + 70.80 x 1%, dinners 117.33 x 0.5%,
    # shopping 213.33 x 1%. Nov: the first $500 of groceries at 3%, the last $100 at 0.5%.
    month = 450 * 0.03 + 70.80 * 0.01 + 117.33 * 0.005 + 213.33 * 0.01
    november = 500 * 0.03 + 100 * 0.005 + 70.80 * 0.01 + 117.33 * 0.005 + 213.33 * 0.01
    assert w.earned == pytest.approx(2 * month + november)
    # The guide's way: the grocery card's $500 a month goes to the groceries that gain most, ties to purchases
    # already on it, then the earliest; the rest earn the flat card's 1%. Dinners at 1%.
    best = 500 * 0.03 + 20.80 * 0.01 + 117.33 * 0.01 + 213.33 * 0.01
    best_november = 500 * 0.03 + 100 * 0.01 + 70.80 * 0.01 + 117.33 * 0.01 + 213.33 * 0.01
    assert w.best == pytest.approx(2 * best + best_november)
    assert w.total_missed == pytest.approx(4.25995)
    assert w.spent == pytest.approx(2 * 851.46 + 1001.46), "refunds and unknown cards left out"
    assert w.unknown == pytest.approx(40)

    rows = [(m.key, m.used, m.better, m.past_cap, round(m.spent, 2), round(m.missed, 5), m.count) for m in w.missed]
    assert rows == [
        ("groceries", "flat", "grocer", False, 141.60, 2.0, 2),     # Sep and Oct: $50 of it fit under the cap
        ("dining", "grocer", "flat", False, 351.99, 1.75995, 3),    # 0.5% instead of 1%
        ("groceries", "grocer", "flat", True, 120.0, 0.5, 1),       # Nov 30: $100 past the cap at 0.5%, not 1%
    ]
    assert w.ideal == pytest.approx(w.best), "nothing here needs a purchase split at a cap"

    # Each row's purchases, oldest first, add up to it
    def listed(m):
        return [(f"{p.date:%m-%d}", p.name, p.amount, round(p.missed, 5)) for p in m.purchases]

    groceries, dining, past = w.missed
    assert listed(groceries) == [("09-05", "SAVE ON FOODS", 70.80, 1.0), ("10-05", "SAVE ON FOODS", 70.80, 1.0)]
    assert listed(dining) == [(f"{m}-21", "PHO HOA", 117.33, 0.58665) for m in ("09", "10", "11")]
    assert listed(past) == [("11-30", "SAVE ON FOODS", 120.0, 0.5)]
    assert all(p.id is not None for m in w.missed for p in m.purchases)

    (cap,) = w.caps
    assert (cap.card.id, cap.keys, cap.rate, cap.cap, cap.per, cap.months) == ("grocer", ["groceries"], 3, 500,
                                                                               "month", 3)
    assert cap.months_over == [(pd.Period("2025-11", freq="M"), pd.Timestamp("2025-11-30"))]


def test_the_right_card_every_time_misses_nothing():
    right = [r for r in three_months() if (r[4], r[3]) in {("Groceries", "grocer"), ("Shopping", "flat")}]
    before_november = [r for r in right if r[0] < "2025-11"]
    w = wallet.compare(frame(before_november), MONTHS, make_catalog(GROCER, FLAT))
    assert (w.missed, w.total_missed) == ([], 0)

    # In November the grocery card goes past its cap: the last $100 belonged on the flat card
    w = wallet.compare(frame(right), MONTHS, make_catalog(GROCER, FLAT))
    assert [(m.key, m.used, m.better, m.past_cap, m.spent) for m in w.missed] == [
        ("groceries", "grocer", "flat", True, 120.0)]
    assert w.total_missed == pytest.approx(100 * (0.01 - 0.005))


def test_going_past_a_cap_partway_isnt_a_miss():
    """A payment can't be split, so the guide's way of putting the part past the cap elsewhere isn't counted."""
    rows = frame([("2025-11-02", 460.0, "SAVE ON FOODS", "grocer", "Groceries"),
                  ("2025-11-20", 60.0, "SAVE ON FOODS", "grocer", "Groceries"),  # $40 under the cap, $20 past it
                  ("2025-11-25", 10.0, "CEDAR OUTFITTERS", "flat", "Shopping")])
    w = wallet.compare(rows, MONTHS, make_catalog(GROCER, FLAT))
    assert (w.missed, w.total_missed, w.best) == ([], 0, w.earned)
    assert w.ideal - w.best == pytest.approx(20 * (0.01 - 0.005)), "only by splitting the $60"


def test_no_cards_from_the_catalog():
    rows = frame([("2025-09-02", 40.0, "CORNER STORE", "amex_gold", "Shopping")])
    assert wallet.compare(rows, MONTHS, make_catalog(GROCER, FLAT)) is None


# ---------- The page ----------

PERIOD = period_ids("wallet")


def show(client, preset="all"):
    return client.call((PERIOD["preset"], "value"), {
        (id_key(PERIOD["preset"]), "value"): preset, (id_key(PERIOD["year"]), "value"): None,
        (id_key(PERIOD["dates"]), "start_date"): None, (id_key(PERIOD["dates"]), "end_date"): None,
    })["wallet-body"]["children"]


def test_the_page_with_no_data(client):
    page = client.visit("/tools/cards/yours")
    words = texts(page)
    assert "Your cards in use" in words and "Compare cards" in words, "the card comparison's tabs"
    assert "No transactions yet. " in words


def test_the_page(client, monkeypatch):
    monkeypatch.setattr(cat, "load", lambda: make_catalog(GROCER, FLAT))
    repo.import_transactions([{"name": "a.csv", "card": None}], transactions(three_months()))
    assert find_props(client.visit("/tools/cards/yours"), "wallet-body") is not None

    words = texts(show(client))
    assert "Which card to use" in words
    assert "Groceries, up to $500 a month" in words and "Past $500, switch to Flat Card (1%)." in words
    assert "Everything else" in words
    assert ["Missed in these 3 months", "$4.26"] == words[words.index("Missed in these 3 months"):][:2]
    assert "From 6 purchases on a card that earns less" in words
    assert ["Your cards earned", "$52.78"] == words[words.index("Your cards earned"):][:2]
    assert ["The guide's way", "$57.04"] == words[words.index("The guide's way"):][:2]
    assert "Groceries, past the cap" in words

    # Under each row, its purchases
    assert "3 purchases at Pho Hoa" in words
    assert "2 purchases at Save On Foods" in words and "1 purchase at Save On Foods" in words
    at = words.index("3 purchases at Pho Hoa")
    assert words[at + 1] == "Dining: purchases on Grocer Card that would have earned more on Flat Card"
    assert words[at + 2:at + 7] == ["Date", "Where", "Amount", "Missed", "Nov 21, 2025"]
    assert words[at + 7:at + 10] == ["Pho Hoa", "$117.33", "$0.59"], "the latest first"
    body = text_of(show(client))
    assert '"href": "/merchant?name=PHO+HOA"' in body
    assert any(w.startswith("Grocer Card's 3% stops at $500 of groceries a month. You went past it in 1 of 3 "
                            "months, most recently on Nov 30, 2025") for w in words)
    assert "$40.00 of purchases on cards that aren't in the card catalog aren't counted." in words
    assert "Rates last checked Dec 13, 2026. Confirm them on each issuer's site before changing how you pay." in words


def test_a_long_list_of_purchases(client, monkeypatch):
    monkeypatch.setattr(cat, "load", lambda: make_catalog(GROCER, FLAT))
    places = ["PHO HOA", "SUSHI BAR", "TACO SPOT", "NOODLE HOUSE", "CAFE ONE", "CAFE TWO"]
    dinners = [(f"2025-{9 + i % 3:02d}-{1 + i // 3:02d}", 20.0, places[i % 6], "grocer", "Restaurants")
               for i in range(55)]
    shopping = [("2025-11-28", 30.0, "CEDAR OUTFITTERS", "flat", "Shopping")]
    repo.import_transactions([{"name": "a.csv", "card": None}], transactions(dinners + shopping))
    words = texts(show(client))
    assert "55 purchases at Pho Hoa, Cafe One, Cafe Two and 3 other places" in words, "Pho Hoa 10, the others 9"
    assert "The latest 50 of 55." in words
    assert sum(1 for w in words if w == "$0.10") == 50, "50 listed, each 0.5% short on $20"


def test_the_page_without_catalog_cards(client):
    repo.import_transactions([{"name": "a.csv", "card": None}],
                             transactions([("2025-09-02", 40.0, "CORNER STORE", "amex_gold", "Shopping")]))
    assert "None of the cards in this period are in the card catalog. " in texts(show(client))
