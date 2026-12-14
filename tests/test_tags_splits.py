"""Tags (core/tags.py), split transactions (core/splits.py), and how totals count them. Every transaction is made up."""
import datetime as dt
import os

import pandas as pd
import pytest

from config import settings
from core import db, duplicates, overview, repo, score, splits, tags
from support import transactions

FILES = [{"name": "nov.csv", "sha256": "abc", "card": "scotia_scene",
          "period_start": "2026-06-01", "period_end": "2026-12-12"}]


def load(rows):
    repo.import_transactions(FILES, transactions(rows))
    return {row.Description: row.id for row in repo.load_transactions().itertuples()}


def query(sql, *params):
    with db.connect() as conn:
        return [tuple(row) for row in conn.execute(sql, params)]


def spending():
    df = repo.load_transactions(spending=True)
    return sorted(zip(df["Description"], df["Category"], df["Amount"]))


# ---------- The upgrade ----------

def test_a_version_3_database_is_upgraded(data_dir):
    load([("2026-11-03", 45.0, "SUSHI", "scotia_scene", "Restaurants")])
    with db.connect() as conn:
        conn.executescript("DROP TABLE transaction_tags; DROP TABLE tags; DROP TABLE splits; PRAGMA user_version = 3;")
        assert "SELECT" in db.spending_sql(conn) and len(conn.execute(db.spending_sql(conn)).fetchall()) == 1, \
            "the score API can read a database the app hasn't upgraded yet"

    db.init_db()
    assert query("PRAGMA user_version") == [(4,)]
    assert any(name.endswith("-before-upgrade-to-v4.db") for name in os.listdir(settings.BACKUP_DIR))
    df = repo.load_transactions()
    assert (df["Tags"].tolist(), df["Parts"].tolist(), df["Part"].isna().all()) == ([""], [0], True)


# ---------- Tags ----------

def test_tagging(data_dir):
    ids = load([("2026-11-03", 120.0, "FLORIST", "scotia_scene", "Shopping"),
                ("2026-11-05", 80.0, "BAKERY", "scotia_scene", "Restaurants"),
                ("2026-11-07", -20.0, "FLORIST REFUND", "scotia_scene", "Shopping")])
    assert tags.add([ids["FLORIST"], ids["BAKERY"]], "  Wedding   day ") == ("Wedding day", 2)
    assert tags.add([ids["FLORIST"], ids["FLORIST REFUND"]], "WEDDING DAY") == ("Wedding day", 1), \
        "matched ignoring case, spelled as first typed; one already had it"
    tags.add([ids["BAKERY"]], "gifts")

    found = tags.tags()
    assert found[["name", "transactions", "total", "first", "last"]].values.tolist() == [
        ["gifts", 1, 80.0, "2026-11-05", "2026-11-05"],
        ["Wedding day", 3, 180.0, "2026-11-03", "2026-11-07"],
    ], "A to Z, refunds taken off"
    assert tags.of([ids["BAKERY"]]) == {ids["BAKERY"]: ["gifts", "Wedding day"]}
    assert repo.load_transactions().set_index("Description").at["BAKERY", "Tags"] == "gifts, Wedding day"

    for name, problem in [("", "Give the tag a name"), ("a, b", "comma"), ("x" * 31, "30 characters")]:
        with pytest.raises(ValueError, match=problem):
            tags.add([ids["BAKERY"]], name)
    with pytest.raises(ValueError, match="Tick the transactions"):
        tags.add([], "gifts")

    assert tags.remove([ids["BAKERY"]], "GIFTS") == 1
    assert tags.names() == ["Wedding day"], "a tag on nothing is forgotten"


def test_renaming_merging_and_deleting_tags(data_dir):
    ids = load([("2026-11-03", 10.0, "A", "scotia_scene", "Shopping"),
                ("2026-11-04", 20.0, "B", "scotia_scene", "Shopping")])
    tags.add([ids["A"]], "xmas")
    tags.add([ids["A"], ids["B"]], "Gifts")

    assert tags.rename("xmas", "XMAS") == "XMAS", "a change of case alone"
    assert tags.of([ids["A"]])[ids["A"]] == ["Gifts", "XMAS"]
    assert tags.rename("XMAS", "Christmas") == "Christmas"
    assert tags.rename("christmas", "gifts") == "Gifts", "into a tag that's there already: they become one"
    assert tags.tags()[["name", "transactions"]].values.tolist() == [["Gifts", 2]]
    with pytest.raises(ValueError, match="no tag called"):
        tags.rename("nope", "x")

    assert tags.delete("gifts") == 2
    assert tags.names() == [] and tags.of([ids["A"], ids["B"]]) == {}


def test_a_tag_that_is_left_out_of_spending(data_dir):
    ids = load([("2026-11-03", 90.0, "CLIENT LUNCH", "scotia_scene", "Restaurants"),
                ("2026-11-05", 30.0, "SUSHI", "scotia_scene", "Restaurants")])
    tags.add([ids["CLIENT LUNCH"]], "Work")
    tags.set_left_out("work", True)
    assert spending() == [("SUSHI", "Restaurants", 30.0)]
    assert len(repo.load_transactions()) == 2, "the Transactions page still lists it"
    assert tags.tags()["left_out"].tolist() == [True]

    tags.remove([ids["CLIENT LUNCH"]], "Work")
    assert tags.names() == ["Work"], "a tag that's left out is kept for next time"
    tags.set_left_out("Work", False)
    assert tags.names() == []


# ---------- Splits ----------

def test_splitting_a_transaction(data_dir):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries"),
                ("2026-11-09", 120.0, "DINNER", "scotia_scene", "Restaurants")])
    before = splits.split(ids["COSTCO"], [{"category": "shopping", "amount": "50"},
                                          {"category": "Groceries", "amount": ""},  # gets what's left
                                          {"category": None, "amount": None}])       # an empty row
    assert before[0]["splits"] == [] and before[0]["category"] == "Groceries"
    assert splits.parts(ids["COSTCO"]) == [{"category": "Shopping", "amount": 50.0, "note": None},
                                           {"category": "Groceries", "amount": 150.0, "note": None}]
    row = repo.snapshot([ids["COSTCO"]])[0]
    assert (row["category"], row["category_source"], row["reason"]) == ("Groceries", "manual", "Split"), \
        "the biggest part's category"

    splits.split(ids["DINNER"], [{"category": "Restaurants", "amount": 40},
                                 {"category": splits.PAID_BACK, "amount": 80}])
    assert spending() == [("COSTCO", "Groceries", 150.0), ("COSTCO", "Shopping", 50.0),
                          ("DINNER", "Restaurants", 40.0)], "paid back isn't your spending"
    whole = repo.load_transactions().set_index("Description")
    assert whole.loc["COSTCO", ["Amount", "Parts"]].tolist() == [200.0, 2]

    parts = splits.all_parts()
    assert splits.describe(parts[ids["DINNER"]]) == "Restaurants $40.00 · Paid back $80.00"
    usage = repo.category_usage().set_index("name")["transactions"]
    assert (usage["Shopping"], usage["Groceries"]) == (1, 1)

    # Changing the parts, then putting it back in one piece
    splits.split(ids["COSTCO"], [{"category": "Groceries", "amount": 100}, {"category": "Shopping", "amount": 100}])
    assert [p["amount"] for p in splits.parts(ids["COSTCO"])] == [100.0, 100.0]
    splits.unsplit(ids["COSTCO"])
    assert splits.parts(ids["COSTCO"]) == []
    assert repo.snapshot([ids["COSTCO"]])[0]["reason"] is None


@pytest.mark.parametrize("rows, problem", [
    ([{"category": "Groceries", "amount": 200}], "at least two parts"),
    ([{"category": "Groceries", "amount": 150}, {"category": "Shopping", "amount": 40}],
     r"add up to \$190.00, but the transaction is \$200.00"),
    ([{"category": "Groceries", "amount": ""}, {"category": "Shopping", "amount": ""}], "at most one amount empty"),
    ([{"category": "Groceries", "amount": 200}, {"category": "Shopping", "amount": ""}], "nothing left"),
    ([{"category": "Groceries", "amount": 250}, {"category": "Shopping", "amount": -50}], "more than \\$0"),
    ([{"category": "", "amount": 50}, {"category": "Shopping", "amount": 150}], "Choose a category for each part"),
    ([{"category": "Fun", "amount": 50}, {"category": "Shopping", "amount": 150}], "isn't one of your categories"),
    ([{"category": "Groceries", "amount": "lots"}, {"category": "Shopping", "amount": 150}], "isn't an amount"),
    ([{"category": splits.PAID_BACK, "amount": 50}, {"category": splits.PAID_BACK, "amount": 150}],
     "At least one part has to be your spending"),
    ([{"category": "Groceries", "amount": 1}] * 11, "at most 10 parts"),
])
def test_splits_that_dont_add_up(data_dir, rows, problem):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries")])
    with pytest.raises(ValueError, match=problem):
        splits.split(ids["COSTCO"], rows)
    assert splits.parts(ids["COSTCO"]) == []


def test_splitting_a_refund(data_dir):
    ids = load([("2026-11-08", -60.0, "COSTCO REFUND", "scotia_scene", "Groceries")])
    with pytest.raises(ValueError, match="refund is negative too"):
        splits.split(ids["COSTCO REFUND"], [{"category": "Groceries", "amount": 20}, {"category": "Shopping",
                                                                                     "amount": -80}])
    splits.split(ids["COSTCO REFUND"], [{"category": "Groceries", "amount": -20}, {"category": "Shopping"}])
    assert [p["amount"] for p in splits.parts(ids["COSTCO REFUND"])] == [-20.0, -40.0]


def test_one_category_for_the_whole_transaction_ends_its_split_and_undo_brings_it_back(data_dir):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries")])
    splits.split(ids["COSTCO"], [{"category": "Groceries", "amount": 150}, {"category": "Shopping", "amount": 50}])
    tags.add([ids["COSTCO"]], "Party")

    before = repo.set_category([ids["COSTCO"]], "Shopping")
    assert splits.parts(ids["COSTCO"]) == [] and spending() == [("COSTCO", "Shopping", 200.0)]
    assert before[0]["splits"] == [["Groceries", 15000], ["Shopping", 5000]] and before[0]["tags"] == ["Party"]

    tags.remove([ids["COSTCO"]], "Party")
    repo.restore(before)
    assert spending() == [("COSTCO", "Groceries", 150.0), ("COSTCO", "Shopping", 50.0)]
    assert tags.of([ids["COSTCO"]]) == {ids["COSTCO"]: ["Party"]}, "the tag is back, and the tag with it"


def test_editing_a_split_transaction(data_dir):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries")])
    splits.split(ids["COSTCO"], [{"category": "Groceries", "amount": 150}, {"category": "Shopping", "amount": 50}])
    with pytest.raises(ValueError, match="amount has to match its parts"):
        repo.update_transactions([{"id": ids["COSTCO"], "Amount": 210}])
    assert repo.update_transactions([{"id": ids["COSTCO"], "Date": "2026-11-09", "Notes": "big shop"}]) == 1
    assert len(splits.parts(ids["COSTCO"])) == 2

    repo.update_transactions([{"id": ids["COSTCO"], "Category": "Shopping"}])
    assert splits.parts(ids["COSTCO"]) == []


def test_categories_and_splits_stay_in_step(data_dir):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries")])
    splits.split(ids["COSTCO"], [{"category": "Groceries", "amount": 150}, {"category": "Shopping", "amount": 50}])
    repo.add_category("Household", "Needs", db.CATEGORY_PALETTE["Groceries"])
    splits.split(ids["COSTCO"], [{"category": "Groceries", "amount": 150}, {"category": "Household", "amount": 50}])

    with pytest.raises(ValueError, match="1 transaction uses 'Household'"):
        repo.delete_category("Household")
    repo.update_category("Household", "Home", "Needs", db.CATEGORY_PALETTE["Groceries"])
    assert [p["category"] for p in splits.parts(ids["COSTCO"])] == ["Groceries", "Home"]
    repo.update_category("Home", "HOME", "Needs", db.CATEGORY_PALETTE["Groceries"])
    assert [p["category"] for p in splits.parts(ids["COSTCO"])] == ["Groceries", "HOME"], "a change of case too"
    repo.merge_category("HOME", "Groceries")
    assert [p["category"] for p in splits.parts(ids["COSTCO"])] == ["Groceries", "Groceries"]


def test_an_undone_import_takes_its_splits_and_tags_with_it(data_dir):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries")])
    splits.split(ids["COSTCO"], [{"category": "Groceries", "amount": 150}, {"category": "Shopping", "amount": 50}])
    tags.add([ids["COSTCO"]], "Party")
    repo.undo_import(repo.last_import()["batch_id"])
    assert query("SELECT COUNT(*) FROM splits") == [(0,)] and query("SELECT COUNT(*) FROM transaction_tags") == [(0,)]


# ---------- Totals ----------

def test_the_score_counts_your_part_only(data_dir):
    rows = [(f"2026-{m:02d}-12", 300.0, "SUSHI", "scotia_scene", "Restaurants") for m in range(6, 12)]
    rows += [("2026-11-20", 150.0, "BIRTHDAY DINNER", "scotia_scene", "Restaurants"),
             ("2026-11-21", 60.0, "CLIENT LUNCH", "scotia_scene", "Restaurants"),
             ("2026-12-05", 10.0, "COFFEE", "scotia_scene", "Restaurants")]
    ids = load(rows)
    with db.connect() as conn:
        assert score.compute(conn, dt.date(2026, 12, 13))["spent"] == 510.0

    splits.split(ids["BIRTHDAY DINNER"], [{"category": "Restaurants", "amount": 50},
                                          {"category": splits.PAID_BACK, "amount": 100}])
    tags.add([ids["CLIENT LUNCH"]], "Work")
    tags.set_left_out("Work", True)
    with db.connect() as conn:
        assert score.compute(conn, dt.date(2026, 12, 13))["spent"] == 350.0, "$300 + your $50 of the dinner"


def test_top_merchants_count_a_split_purchase_once(data_dir):
    ids = load([("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries"),
                ("2026-11-15", 100.0, "COSTCO", "scotia_scene", "Groceries")])
    splits.split(min(ids.values()), [{"category": "Groceries", "amount": 150}, {"category": "Shopping", "amount": 50}])
    top = overview.top_merchants(repo.load_transactions(spending=True))
    assert top[["merchant", "purchases", "total"]].values.tolist() == [["COSTCO", 2, 300.0]]


def test_removing_a_copy_keeps_its_tags_and_split(data_dir):
    with db.connect() as conn:
        conn.executemany(db.INSERT_TRANSACTION, [
            ("2026-03-14", 6000, name, name, "scotia_scene", "Rides", "legacy", None, None, None)
            for name in ("EVO CAR SHARE", "EVOCARSHARE")
        ])
    with db.connect() as conn:
        [(copy, kept)] = duplicates.find(conn)[["id", "kept_id"]].values.tolist()
    splits.split(copy, [{"category": "Rides", "amount": 40}, {"category": splits.PAID_BACK, "amount": 20}])
    tags.add([kept], "Ski trip")
    with db.connect() as conn:
        assert duplicates.find(conn)[["id", "kept_id"]].values.tolist() == [[kept, copy]], \
            "a split is yours, so that one is kept now"

    assert duplicates.remove([kept]) == 1
    assert len(splits.parts(copy)) == 2 and tags.of([copy]) == {copy: ["Ski trip"]}, "its tags came along"
    assert [(category, amount) for _, category, amount in spending()] == [("Rides", 40.0)]
