"""
A merchant's page (core/merchant_stats.py, /merchant) and the links to it
from the Overview, Transactions and Recurring charges. Every transaction
here is made up.
"""
import datetime as dt
from urllib.parse import urlencode

import pandas as pd
import pytest

from components.links import merchant_href
from components.period_filter import period_ids
from core import merchant, merchant_stats, repo
from support import find_props, id_key, text_of, texts, transactions

FILES = [{"name": "a.csv", "card": None}]


def two_years():
    """
    Uber Eats: $20 and $30 in 2024; in 2025, $20 on each month's first
    Friday and $30 the day after, and a $30 refund in December. Plus one big
    dinner elsewhere, and groceries in December's last week.
    """
    rows = [("2024-06-14", 20.0, "UBER* EATS", "scotia_scene", "Restaurants"),
            ("2024-07-12", 30.0, "UBER* EATS", "scotia_scene", "Restaurants")]
    for m in range(1, 13):
        friday = next(d for d in pd.date_range(f"2025-{m:02d}-01", periods=7) if d.weekday() == 4)
        saturday = friday + pd.Timedelta(days=1)
        rows += [(friday.date().isoformat(), 20.0, "UBER* EATS", "scotia_scene", "Restaurants"),
                 (saturday.date().isoformat(), 30.0, "UBER *EATS PENDING", "scotia_scene", "Restaurants")]
    rows += [("2025-12-20", -30.0, "UBER* EATS", "scotia_scene", "Restaurants"),
             ("2025-01-15", 430.0, "PHO HOA", "scotia_scene", "Restaurants"),
             ("2025-12-28", 40.0, "SAFEWAY", "scotia_scene", "Groceries"),
             ("2025-11-08", 25.0, "UBR EATS", "scotia_scene", "Restaurants")]
    repo.import_transactions(FILES, transactions(rows))
    return repo.load_transactions()


# ---------- The numbers ----------

def test_finding_a_merchant(data_dir):
    raw = two_years()
    assert merchant_stats.find(raw, " uber eats ") == "UBER EATS"
    assert merchant_stats.find(raw, "UBER") is None and merchant_stats.find(raw, "") is None
    assert {"UBER EATS", "PHO HOA", "SAFEWAY", "UBR EATS"} <= merchant_stats.names(raw)


def test_a_merchants_past_year(data_dir):
    raw = two_years()
    s = merchant_stats.stats(raw, "UBER EATS", today=dt.date(2026, 1, 10))
    assert [str(m) for m in s.months][::11] == ["2025-01", "2025-12"]
    assert list(s.totals) == [50.0] * 11 + [20.0], "December's refund comes off"
    assert (s.typical, s.total, s.count, s.average, s.average_before) == (50, 570, 24, 25, 25)
    assert s.category == "Restaurants"
    assert s.category_share == pytest.approx(570 / (570 + 430 + 25))
    assert s.weekdays == [0, 0, 0, 0, 12, 12, 0]
    assert s.busiest == (["Fri", "Sat"], 1.0)
    assert (s.all_count, s.first) == (27, pd.Timestamp("2024-06-14"))
    assert s.spellings == [("UBER* EATS", 15), ("UBER *EATS PENDING", 12)]
    assert (s.latest["Date"].iloc[0], s.latest["Amount"].iloc[0]) == (pd.Timestamp("2025-12-20"), -30.0)
    assert len(s.latest) == merchant_stats.LATEST
    assert s.month == pd.Period("2025-12", freq="M")
    assert merchant_stats.stats(raw, "NOBODY") is None


def test_the_past_year_is_twelve_complete_months(data_dir):
    raw = two_years()
    early = raw[raw["Date"] <= "2025-12-06"]  # December isn't over in this data
    s = merchant_stats.stats(early, "UBER EATS", today=dt.date(2025, 12, 8))
    assert (str(s.months[0]), str(s.months[-1]), len(s.months)) == ("2024-12", "2025-11", 12)


def test_too_few_purchases_for_busiest_days(data_dir):
    raw = two_years()
    assert merchant_stats.stats(raw, "PHO HOA", today=dt.date(2026, 1, 10)).busiest is None


# ---------- The page ----------

def visit(client, name):
    return client.visit("/merchant", "?" + urlencode({"name": name}))


def test_the_merchant_page(client):
    two_years()
    page = visit(client, "uber eats")
    words = texts(page)
    assert "Uber Eats" in words
    assert ["Past 12 months", "$570", "24 purchases · 56% of your restaurants"] == \
        words[words.index("Past 12 months"):][:3]
    assert "About the same as the year before ($25.00)" in words
    assert ["Busiest days", "Fri and Sat", "100% of purchases"] == words[words.index("Busiest days"):][:3]
    assert ["December 2025", "$20", "Your lowest month of the past year"] == \
        words[words.index("December 2025"):][:3]
    assert "All 27 in Transactions →" in words
    assert "UBER* EATS (15); UBER *EATS PENDING (12)" in words
    assert '"href": "/transactions?q=UBER+EATS"' in text_of(page)
    assert "Which card to use →" in words, "you hold a card from the catalog"
    assert find_props(page, "merchant-category")["value"] == "Restaurants"
    assert "UBR EATS" in [o["value"] for o in find_props(page, "merchant-merge")["options"]]

    data = find_props(page, "merchant-data")["data"]
    assert (data["name"], data["typical"], data["totals"][-1]) == ("UBER EATS", 50, 20)
    out = client.call(("merchant-data", "data"), {("merchant-data", "data"): data, ("mt-theme", "data"): None})
    assert out["merchant-chart"]["figure"]["data"]


def test_changing_a_merchants_category(client):
    two_years()
    data = find_props(visit(client, "UBER EATS"), "merchant-data")["data"]

    def change(category):
        return client.call(("merchant-category-apply", "n_clicks"), {
            ("merchant-category-apply", "n_clicks"): 1, ("merchant-category", "value"): category,
            ("merchant-data", "data"): data})["merchant-message"]["children"]

    assert change("Not a category") == "Choose one of your categories."
    assert change("Groceries") == ("Set 27 transactions to Groceries. New rule: UBER EATS is always Groceries, "
                                   "in future imports too.")
    df = repo.load_transactions()
    assert set(df.loc[df["Merchant"] == "UBER EATS", "Category"]) == {"Groceries"}
    assert len(repo.rules()) == 1


def test_merging_a_name_into_a_merchant(client):
    two_years()
    data = find_props(visit(client, "UBER EATS"), "merchant-data")["data"]
    out = client.call(("merchant-merge-apply", "n_clicks"), {
        ("merchant-merge-apply", "n_clicks"): 1, ("merchant-merge", "value"): "UBR EATS",
        ("merchant-data", "data"): data})
    assert out["merchant-message"]["children"] == (
        f"Merged {merchant.display('UBR EATS')} into Uber Eats: 1 transaction renamed. Reload the page to see them "
        "here.")
    words = texts(visit(client, "UBER EATS"))
    assert "Names merged here" in words and "All 28 in Transactions →" in words


def test_a_merchant_thats_not_there(client):
    two_years()
    assert texts(find_props(visit(client, "nobody"), "merchant-missing"))[0] == "There are no transactions from “nobody”."
    assert texts(find_props(client.visit("/merchant"), "merchant-missing"))[0] == "No merchant picked."


# ---------- Links to it ----------

def test_a_search_for_a_merchant_links_to_its_page(client):
    two_years()
    link = find_props(client.visit("/transactions", "?q=uber+eats"), "tx-merchant-link")["children"]
    assert link["props"]["href"] == "/merchant?name=UBER+EATS"
    assert link["props"]["children"] == "Uber Eats has a page of its own →"

    def search(text):
        return client.call(("tx-search", "value"), {("tx-search", "value"): text})["tx-merchant-link"]["children"]

    assert search("Pho Hoa")["props"]["href"] == "/merchant?name=PHO+HOA"
    assert search("pho") is None and search("") is None and search(None) is None


def test_the_overview_links_a_merchant_to_its_page(client):
    two_years()
    ids = {name: id_key(component_id) for name, component_id in period_ids("overview").items()}
    button = {"type": "ov-drill", "kind": "merchant", "value": "UBER EATS"}
    out = client.call((button, "n_clicks"), {
        (id_key(button), "n_clicks"): 1, (ids["preset"], "value"): "by_year", (ids["year"], "value"): 2025,
        (ids["dates"], "start_date"): None, (ids["dates"], "end_date"): None, ("ov-card", "value"): "all",
        ("ov-category", "value"): "all", ("ov-group", "value"): "Category"})
    body = out["ov-detail-body"]["children"]
    assert "More about Uber Eats →" in texts(body)
    assert '"href": "/merchant?name=UBER+EATS"' in text_of(body)


def test_recurring_charges_link_to_their_merchants(client):
    repo.import_transactions(FILES, transactions([
        (f"2026-{m:02d}-03", 20.99, "NETFLIX.COM", "scotia_scene", "Recreation/entertainment") for m in range(1, 7)]))
    assert f'"href": "{merchant_href("NETFLIX.COM")}"' in text_of(client.visit("/tools/recurring"))


@pytest.mark.parametrize("path", ["/review", "/tools/whatif", "/tools/cards/yours", "/merchant"])
def test_the_new_pages_work_with_no_data(client, path):
    assert client.visit(path)
