"""Finding and removing transactions that are in the data twice. Every transaction here is made up."""
import os

import pytest

from core import db, duplicates, repo, tags
from support import id_key, texts


def add(date, amount, name, card="scotia_scene", import_id=None, source="legacy", category="Transit"):
    with db.connect() as conn:
        if import_id is not None:
            conn.execute("INSERT OR IGNORE INTO imports (id, batch_id, filename, created_at) VALUES (?, 'b', 'f.csv', '')",
                         (import_id,))
        return conn.execute(
            "INSERT INTO transactions (date, amount_cents, description_raw, merchant, card, category, "
            "category_source, import_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (date, round(amount * 100), name, name, card, category, source, import_id)).lastrowid


def found():
    with db.connect() as conn:
        return duplicates.find(conn)


@pytest.mark.parametrize("a, b, same", [
    ("EVO CAR SHARE", "EVOCARSHARE", True),
    ("COMPASS CARD", "COMPASS WEB", True),
    ("R & B ALE & PIZZA HOUSE", "R&B ALE AND PIZZA HOUSE", True),
    ("AIR CAN", "AIR CANADA", True),
    ("JJ BEAN", "PHO HOA", False),
    ("RE", "SAKU ROBSON", False),
])
def test_names_that_look_alike(a, b, same):
    assert duplicates.alike(a, b) is same


def test_one_purchase_printed_two_ways_is_one_copy(data_dir):
    kept = add("2025-03-09", 14.41, "EVO CAR SHARE")
    copy = add("2025-03-09", 14.41, "EVOCARSHARE")
    add("2025-03-09", 14.41, "EVOCARSHARE", card="bmo_cashback")  # another card: a purchase of its own
    result = found()
    assert result["id"].tolist() == [copy]
    assert result.iloc[0][["name", "same_as"]].tolist() == ["EVOCARSHARE", "EVO CAR SHARE"]
    assert kept not in result["id"].tolist()


def test_repeats_that_may_be_real_are_kept(data_dir):
    add("2025-04-12", 4.50, "JJ BEAN", category="Restaurants")  # two shops, the same price
    add("2025-04-12", 4.50, "PHO HOA", category="Restaurants")
    add("2025-06-02", 3.20, "CALGARY TRANSIT")  # two fares
    add("2025-06-02", 3.20, "CALGARY TRANSIT")
    assert found().empty
    with db.connect() as conn:
        assert duplicates.left_alone(conn) == [("2025-04-12", 4.5, "scotia_scene", ["JJ BEAN", "PHO HOA"])]


def test_two_purchases_printed_two_ways_leave_two(data_dir):
    ids = [add("2025-11-25", 103.95, name) for name in ["EVO CAR SHARE", "EVOCARSHARE", "EVOCARSHARE", "EVO CAR SHARE"]]
    # One spelling is kept whole, so the two left can't look like copies of each other
    assert sorted(found()["id"]) == [ids[1], ids[2]]


def test_an_import_with_more_purchases_wins(data_dir):
    add("2025-01-21", 11.98, "THE SALVATION ARMY", category="Shopping")
    copy = add("2025-01-21", 11.98, "SALARMY WHITE ROCK THRIFT", import_id=3, source="memory", category="Shopping")
    old = add("2025-02-08", 20.0, "COMPASS CARD")
    first = add("2025-02-08", 20.0, "COMPASS WEB BURNABY BC", import_id=3, source="memory")
    second = add("2025-02-08", 20.0, "COMPASS WEB BURNABY BC", import_id=3, source="memory")  # a second load that day
    # One each: root.csv's is kept. The statement has two loads where root.csv had one: the statement's are kept
    assert sorted(found()["id"]) == sorted([copy, old])
    duplicates.remove(found()["id"])
    left = repo.load_transactions().set_index("id")
    assert {first, second} <= set(left.index)
    assert left.loc[first, "Source"] == "legacy", "root.csv's category goes with it"


def test_the_one_you_labeled_is_kept(data_dir):
    guessed = add("2025-04-04", 450.0, "AIR CANADA", source="seed", category="Travel")
    mine = add("2025-04-04", 450.0, "AIR CAN", source="manual", category="Travel")
    assert found()["id"].tolist() == [guessed]
    assert mine


def test_your_category_and_note_move_to_the_one_kept(data_dir):
    kept = add("2025-04-13", 40.0, "BC FERRIES", category="Travel")
    mine = add("2025-04-13", 40.0, "BCF-SWB SELF SERVE TICKET", import_id=3, source="manual", category="Recreation/entertainment")
    with db.connect() as conn:
        conn.execute("UPDATE transactions SET notes = 'Ferry to the island' WHERE id = ?", (mine,))
    assert found()["id"].tolist() == [mine]
    duplicates.remove([mine])
    row = repo.load_transactions().set_index("id").loc[kept]
    assert (row["Category"], row["Source"], row["Notes"]) == ("Recreation/entertainment", "manual", "Ferry to the island")


def test_running_it_again_finds_nothing(data_dir):
    add("2025-04-04", 1311.97, "AIR CANADA", category="Travel")  # two tickets on the statement, one in root.csv
    add("2025-04-04", 1311.97, "AIR CAN* 0142118939370", import_id=3, source="memory", category="Travel")
    add("2025-04-04", 1311.97, "AIR CAN* 0142118939371", import_id=3, source="memory", category="Travel")
    for name in ["COMPASS WEB", "COMPASS CARD", "COMPASS WEB"]:  # two loads, one printed two ways
        add("2025-04-04", 20.15, name)
    for name in ["EVO CAR SHARE", "EVOCARSHARE", "EVO CAR SHARE", "EVOCARSHARE", "EVOCARSHARE"]:
        add("2025-11-25", 103.95, name)
    add("2025-12-16", 36.75, "AIR CANADA", category="Travel")  # one purchase, in both
    add("2025-12-16", 36.75, "AIR CAN* 0144299309674", import_id=3, source="memory", category="Travel")
    add("2025-12-16", 36.75, "AIR CAN* 0144299309674", import_id=2, source="memory", category="Travel")
    add("2025-06-02", 3.20, "CALGARY TRANSIT", import_id=3, source="seed")  # two fares on one statement
    add("2025-06-02", 3.20, "CALGARY TRANSIT", import_id=3, source="seed")
    duplicates.remove(found()["id"])
    assert found().empty
    left = repo.load_transactions()["Date"].dt.strftime("%Y-%m-%d").value_counts().to_dict()
    assert left == {"2025-04-04": 4, "2025-11-25": 3, "2025-12-16": 1, "2025-06-02": 2}


def test_remove_backs_up_first(data_dir):
    add("2025-03-09", 14.41, "EVO CAR SHARE")
    copy = add("2025-03-09", 14.41, "EVOCARSHARE")
    with db.connect() as conn:
        before = db.get_meta(conn, "labels_version", 0)
    assert duplicates.remove(found()["id"]) == 1
    assert found().empty
    assert copy not in repo.load_transactions()["id"].tolist()
    assert any("remove-duplicates" in name for name in os.listdir(data_dir / "backups"))
    with db.connect() as conn:
        assert db.get_meta(conn, "labels_version", 0) == before + 1, "the categorizer learns again"


# ---------- Keep one ----------

def one_purchase_two_names():
    """JJ BEAN and PHO HOA, the same day, amount and card: left alone, since the names don't look alike."""
    guessed = add("2025-04-12", 4.50, "JJ BEAN", category="Restaurants")
    mine = add("2025-04-12", 4.50, "PHO HOA", source="manual", category="Recreation/entertainment")
    with db.connect() as conn:
        conn.execute("UPDATE transactions SET notes = 'Coffee with Sam' WHERE id = ?", (guessed,))
    tags.add([guessed], "work")
    return guessed, mine


def test_keep_one_when_a_set_left_alone_is_one_purchase(data_dir):
    guessed, mine = one_purchase_two_names()
    other_day = add("2025-04-13", 4.50, "JJ BEAN", category="Restaurants")
    with db.connect() as conn:
        assert duplicates.one_purchase(conn, "2025-04-12", 4.5, "scotia_scene")["id"].tolist() == [mine, guessed], \
            "the one you labeled is kept"

    assert duplicates.keep_one("2025-04-12", 4.5, "scotia_scene") == 1
    left = repo.load_transactions().set_index("id")
    assert sorted(left.index) == sorted([mine, other_day])
    row = left.loc[mine]
    assert (row["Category"], row["Source"], row["Notes"]) == ("Recreation/entertainment", "manual", "Coffee with Sam")
    assert tags.of([mine]) == {mine: ["work"]}, "the tag moved too"
    assert any("keep-one" in name for name in os.listdir(data_dir / "backups"))
    with db.connect() as conn:
        assert duplicates.left_alone(conn) == []
    assert duplicates.keep_one("2025-04-12", 4.5, "scotia_scene") == 0, "one left: nothing to do"


def test_keep_one_from_settings(client, data_dir):
    guessed, mine = one_purchase_two_names()
    page = client.visit("/settings")
    assert "Keep one" in texts(page) and "They're different" in texts(page)

    button = {"type": "copies-same", "key": duplicates.set_key("2025-04-12", 4.5, "scotia_scene")}
    out = client.call((button, "n_clicks"), {(id_key(button), "n_clicks"): 1})
    assert out["copies-one-confirm"]["displayed"] is True
    assert out["copies-one-confirm"]["message"].startswith(
        "Keep PHO HOA (2025-04-12, $4.50, Scotia Scene) and delete JJ BEAN?")
    assert repo.load_transactions()["id"].tolist() != [mine], "nothing deleted before you say so"

    key = out["copies-one-key"]["data"]
    out = client.call(("copies-one-confirm", "submit_n_clicks"),
                      {("copies-one-confirm", "submit_n_clicks"): 1, ("copies-one-key", "data"): key})
    assert texts(out["copies-message"]["children"]) == ["Kept one and deleted 1 transaction."]
    assert repo.load_transactions()["id"].tolist() == [mine]
    assert "Check these by hand" not in texts(out["copies-body"]["children"])

