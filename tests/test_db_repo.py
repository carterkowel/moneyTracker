"""The database (core/db.py) and reading and changing it (core/repo.py)."""
import io
import json
import os
import re
import sqlite3

import pandas as pd
import pytest

from config import settings
from core import db, repo
from support import transactions, write_root_csv, year_of_data

FILES = [{"name": "nov.csv", "sha256": "abc", "card": "bmo_cashback",
          "period_start": "2025-11-01", "period_end": "2025-11-30"}]


def query(sql, *params):
    with db.connect() as conn:
        return [tuple(row) for row in conn.execute(sql, params)]


def table_rows():
    """Every transaction as rows of a table, with every editable field."""
    df = repo.load_transactions()
    df["Date"] = df["Date"].dt.strftime("%Y-%m-%d")
    return df.drop(columns=["Necessity", "Source", "Confidence", "Reason"]).to_dict("records")


def guessed(rows, sources, confidences):
    """transactions(rows) as the categorizer labeled them."""
    batch = transactions(rows)
    batch["Source"], batch["Confidence"] = sources, confidences
    return batch


# ---------- Creating the database ----------

def test_new_database(data_dir):
    assert query("PRAGMA user_version") == [(db.SCHEMA_VERSION,)]
    categories = repo.categories()
    assert dict(zip(categories["name"], categories["color"])) == db.CATEGORY_PALETTE
    assert categories["name"].tolist() == list(db.CATEGORY_PALETTE), "palette order: needs first"
    assert dict(zip(categories["name"], categories["necessity"]))["Restaurants"] == "Wants"
    assert repo.load_transactions().empty


def test_starting_again_changes_nothing(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "X", "bmo_cashback", "Groceries")]))
    db.init_db()
    db.init_db()
    assert len(repo.categories()) == len(db.CATEGORY_PALETTE)
    assert len(repo.load_transactions()) == 1


def test_a_newer_database_is_refused(data_dir):
    with db.connect() as conn:
        conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer version of moneyTracker"):
        db.init_db()


def test_categories_come_from_the_config_once(data_dir):
    """After the first start, categories are yours to change on the Settings page."""
    repo.update_category("Groceries", "Food", "Needs", "#5A8F29")
    repo.delete_category("Travel")
    db.init_db()
    names = repo.category_names()
    assert "Food" in names and "Groceries" not in names and "Travel" not in names


# Version 1's tables (Phase 1), to check the upgrade
SCHEMA_V1 = """
CREATE TABLE categories (name TEXT PRIMARY KEY COLLATE NOCASE,
    necessity TEXT NOT NULL CHECK (necessity IN ('Needs', 'Wants')), color TEXT NOT NULL, sort_order INTEGER NOT NULL);
CREATE TABLE imports (id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, filename TEXT NOT NULL, sha256 TEXT, card TEXT,
    period_start TEXT, period_end TEXT, rows_added INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE transactions (id INTEGER PRIMARY KEY, date TEXT NOT NULL, amount_cents INTEGER NOT NULL,
    description_raw TEXT NOT NULL, merchant TEXT, card TEXT NOT NULL,
    category TEXT REFERENCES categories (name) ON UPDATE CASCADE,
    category_source TEXT CHECK (category_source IN ('rule', 'memory', 'model', 'manual', 'legacy')),
    confidence REAL, import_id INTEGER REFERENCES imports (id) ON DELETE CASCADE, notes TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO categories VALUES ('Groceries', 'Needs', '#5A8F29', 0), ('Pets', 'Needs', '#6E6E6E', 1);
INSERT INTO imports VALUES (1, 'b1', 'nov.csv', 'abc', 'bmo_cashback', NULL, NULL, 2, 0, '2025-12-01T10:00:00');
INSERT INTO transactions VALUES
    (1, '2025-11-03', 4567, 'SAVE ON FOODS #2231', NULL, 'bmo_cashback', 'Groceries', 'legacy', NULL, NULL, 'weekly'),
    (2, '2025-11-04', 999, 'PET STORE', NULL, 'bmo_cashback', 'Pets', 'rule', NULL, 1, NULL),
    (3, '2025-11-05', 500, 'MYSTERY', NULL, 'bmo_cashback', NULL, 'legacy', NULL, 1, NULL);
PRAGMA user_version = 1;
"""


def test_a_version_1_database_is_upgraded(data_dir):
    os.remove(settings.DB_PATH)
    conn = sqlite3.connect(settings.DB_PATH)
    conn.executescript(SCHEMA_V1)
    conn.close()

    db.init_db()
    assert query("PRAGMA user_version") == [(db.SCHEMA_VERSION,)]
    df = repo.load_transactions().set_index("id")
    assert df.loc[1, ["Category", "Source", "Notes", "Merchant"]].tolist() == ["Groceries", "legacy", "weekly",
                                                                              "SAVE ON FOODS"]
    assert df.loc[3, ["Category", "Source"]].tolist() == ["Uncategorized", None], "no source without a category"
    assert repo.category_names() == ["Groceries", "Pets"], "your categories, not the config's"
    assert any(name.endswith(f"-before-upgrade-to-v{db.SCHEMA_VERSION}.db") for name in os.listdir(settings.BACKUP_DIR))

    # Version 2 can do what version 1 couldn't
    rule_id = repo.add_rule("pet store", "Pets")
    repo.set_category([3], "Pets", source="seed", confidence=0.6)
    assert repo.rules()["id"].tolist() == [rule_id]
    assert repo.undo_import("b1") == 2, "imports still own their transactions"


# ---------- Moving root.csv into the database ----------

def test_root_csv_moves_into_the_database(data_dir):
    rows = year_of_data(2024) + [
        ["2024-03-02", 10.0, "PHARMACY   ONE", "bmo_cashback", "wellbeing/health care", "Needs"],
        ["2024-03-03", 5.0, "MYSTERY", "bmo_cashback", "Uncategorized", "Unknown"],
        ["2024-03-04", 7.5, "PET STORE", "scotia_scene", "Pets", "Needs"],
        ["2024-03-05", -4.0, "REFUND", None, None, None],
    ]
    write_root_csv(data_dir, rows)
    db.init_db()

    df = repo.load_transactions().set_index("Description")
    assert len(df) == len(rows)
    expected = pd.DataFrame(rows, columns=["Date", "Amount", "d", "c", "k", "n"])
    expected = expected.groupby(expected["Date"].str[:7])["Amount"].sum().round(2)
    assert df.groupby(df["Date"].dt.strftime("%Y-%m"))["Amount"].sum().round(2).to_dict() == expected.to_dict()

    assert df.loc["PHARMACY ONE", "Category"] == "Wellbeing/Health Care", "respelled; spaces collapsed"
    assert df.loc["MYSTERY", ["Category", "Necessity", "Source"]].tolist() == ["Uncategorized", "Unknown", None]
    assert df.loc["PET STORE", ["Category", "Necessity"]].tolist() == ["Pets", "Needs"], "a new category is added"
    assert df.loc["REFUND", ["Card", "Category"]].tolist() == ["", "Uncategorized"]

    assert not (data_dir / "root.csv").exists()
    assert len(list(data_dir.glob("root.migrated-*.csv"))) == 1
    assert json.loads(query("SELECT value FROM meta WHERE key = 'migrated_from_csv'")[0][0])["rows"] == len(rows)

    db.init_db()
    assert len(repo.load_transactions()) == len(rows), "moved once"


def test_root_csv_is_ignored_once_the_database_has_data(data_dir, capsys):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "X", "bmo_cashback")]))
    write_root_csv(data_dir, year_of_data(2024))
    db.init_db()
    assert len(repo.load_transactions()) == 1
    assert (data_dir / "root.csv").exists()
    assert "Ignoring" in capsys.readouterr().out


def test_unreadable_root_csv_changes_nothing(data_dir):
    rows = year_of_data(2024)
    rows[3][1] = "12,50"
    write_root_csv(data_dir, rows)
    with pytest.raises(RuntimeError, match="Row 5 of root.csv"):
        db.init_db()
    assert repo.load_transactions().empty
    assert (data_dir / "root.csv").exists()


# ---------- Importing ----------

def test_import_adds_new_transactions_and_skips_ones_already_there(data_dir):
    batch = transactions([
        ("2025-11-03", 45.67, "SAVE ON FOODS #2231 VANCOUVER BC", "bmo_cashback", "groceries"),
        ("2025-11-05", -20.0, "AMAZON.CA RETURN", "bmo_cashback", "Uncategorized"),
        ("2025-11-12", 12.5, "STARBUCKS", "bmo_cashback", None),
        ("2025-11-12", 12.5, "STARBUCKS", "bmo_cashback", None),  # two coffees in one day: both kept
    ])
    result = repo.import_transactions(FILES, batch)
    assert (result["added"], result["duplicates"]) == (4, 0)
    assert result["purchases"] == pytest.approx(70.67) and result["refunds"] == pytest.approx(20.0)
    assert (result["categorized"], result["uncategorized"]) == (1, 3)

    groceries = repo.load_transactions().set_index("Description").loc["SAVE ON FOODS #2231 VANCOUVER BC"]
    assert groceries[["Category", "Necessity", "Source", "Merchant"]].tolist() == [
        "Groceries", "Needs", "manual", "SAVE ON FOODS"], "a category without a source was set by hand"

    # The same statement again, its descriptions printed a little differently
    again = batch.assign(Description=batch["Description"].str.replace(" VANCOUVER BC", ""))
    result = repo.import_transactions(FILES, again)
    assert (result["added"], result["duplicates"]) == (0, 4)


def test_a_purchase_printed_another_way_is_still_a_duplicate(data_dir):
    repo.import_transactions(FILES, transactions([
        ("2025-11-15", 20.0, "COMPASS CARD", "bmo_cashback"),
        ("2025-11-15", 4.5, "JJ BEAN", "bmo_cashback"),
    ]))
    result = repo.import_transactions(FILES, transactions([
        ("2025-11-15", 20.0, "COMPASS WEB BURNABY BC", "bmo_cashback"),  # the same purchase, another export
        ("2025-11-15", 4.5, "SQ *JJ BEAN #23 VANCOUVER BC", "bmo_cashback"),
        ("2025-11-15", 4.5, "SQ *JJ BEAN #23 VANCOUVER BC", "bmo_cashback"),  # a second coffee that day
        ("2025-11-15", 20.0, "COMPASS WEB BURNABY BC", "scotia_scene"),  # another card
    ]))
    assert (result["added"], result["duplicates"]) == (2, 2)


def test_files_imported_together_are_checked_against_each_other(data_dir):
    files = [dict(FILES[0], name="a.csv"), dict(FILES[0], name="b.csv")]
    batch = pd.concat([
        transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback")], file=0),
        transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback"),
                      ("2025-11-04", 9.99, "NETFLIX", "bmo_cashback")], file=1),
    ], ignore_index=True)

    result = repo.import_transactions(files, batch)
    assert result["files"] == [{"name": "a.csv", "added": 1, "duplicates": 0},
                               {"name": "b.csv", "added": 1, "duplicates": 1}]
    assert len(repo.load_transactions()) == 2


def test_the_same_purchase_on_another_card_is_kept(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback")]))
    result = repo.import_transactions(FILES, transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "scotia_scene")]))
    assert result["added"] == 1


def test_undo_removes_one_import_and_its_edits(data_dir):
    first = repo.import_transactions(FILES, transactions([("2025-10-03", 10.0, "A", "bmo_cashback")]))
    second = repo.import_transactions(FILES, transactions([("2025-11-03", 20.0, "B", "bmo_cashback"),
                                                           ("2025-11-04", 30.0, "C", "bmo_cashback")]))
    edited = next(row for row in table_rows() if row["Description"] == "B")
    repo.update_transactions([{"id": edited["id"], "Notes": "edited after importing"}])

    assert repo.last_import()["batch_id"] == second["batch_id"]
    assert repo.undo_import(second["batch_id"]) == 2
    assert repo.load_transactions()["Description"].tolist() == ["A"]
    assert repo.last_import()["batch_id"] == first["batch_id"]
    assert query("SELECT COUNT(*) FROM imports") == [(1,)]


# ---------- Editing ----------

def test_edits_are_saved_by_id_and_only_when_changed(data_dir):
    repo.import_transactions(FILES, guessed([
        ("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback", "Groceries"),
        ("2025-11-04", 9.99, "NETFLIX", "bmo_cashback"),
    ], ["seed", None], [0.9, None]))
    rows = table_rows()
    netflix = next(row for row in rows if row["Description"] == "NETFLIX")
    netflix.update(Category="recreation/entertainment", Notes="  shared   with Sam ")

    assert repo.update_transactions(rows) == 1
    df = repo.load_transactions().set_index("Description")
    assert df.loc["NETFLIX", ["Category", "Necessity", "Source", "Notes"]].tolist() == [
        "Recreation/entertainment", "Wants", "manual", "shared with Sam"]
    assert df.loc["SAVE ON FOODS", ["Source", "Confidence"]].tolist() == ["seed", 0.9], \
        "rows that didn't change are left alone"

    backups = len(os.listdir(settings.BACKUP_DIR))
    assert repo.update_transactions(table_rows()) == 0
    assert len(os.listdir(settings.BACKUP_DIR)) == backups, "no backup when nothing changed"


@pytest.mark.parametrize("field, value, message", [
    ("Amount", "12,50", "the amount '12,50' isn't a number"),
    ("Date", "2025-13-01", "'2025-13-01' isn't a date. Use YYYY-MM-DD."),
    ("Category", "Pets", "'Pets' isn't one of your categories"),
])
def test_bad_values_are_refused_and_nothing_is_saved(data_dir, field, value, message):
    repo.import_transactions(FILES, transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback"),
                                                  ("2025-11-04", 9.99, "NETFLIX", "bmo_cashback")]))
    rows = table_rows()
    rows[0]["Notes"] = "would be saved"
    rows[1][field] = value
    with pytest.raises(ValueError, match=re.escape(message)):
        repo.update_transactions(rows)
    assert repo.load_transactions()["Notes"].isna().all()


def test_one_rows_problem_needs_no_row_label(data_dir):
    """The details dialog edits one transaction, so its errors don't name the row."""
    repo.import_transactions(FILES, transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback")]))
    [row] = table_rows()
    with pytest.raises(ValueError, match=r"^The amount 'x' isn't a number\.$"):
        repo.update_transactions([{"id": row["id"], "Date": "2025-11-03", "Amount": "x"}])


def test_editing_the_description_cleans_the_merchant_again(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "SQ *JJ BEAN #23 VANCOUVER BC", "bmo_cashback")]))
    [row] = table_rows()
    assert row["Merchant"] == "JJ BEAN"
    repo.update_transactions([{"id": row["id"], "Description": "SQ *MATCHSTICK COFFEE VANCOUVER BC"}])
    assert repo.load_transactions()["Merchant"].tolist() == ["MATCHSTICK COFFEE"]


def test_merchant_names_are_worked_out_again_when_the_cleaner_changes(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "SQ *JJ BEAN #23 VANCOUVER BC", "bmo_cashback")]))
    with db.connect() as conn:
        conn.execute("UPDATE transactions SET merchant = 'SQ JJ BEAN'")  # as an older cleaner had it
        db.set_meta(conn, "merchant_cleaner", 1)
    version = repo.labels_version()

    db.init_db()
    assert repo.load_transactions()["Merchant"].tolist() == ["JJ BEAN"]
    assert repo.labels_version() > version, "merchant memory groups by these names, so the categorizer learns again"

    db.init_db()
    assert repo.labels_version() == version + 1, "nothing to redo the next time the app starts"


def test_rows_that_are_gone_are_refused(data_dir):
    with pytest.raises(ValueError, match="Reload the page"):
        repo.update_transactions([{"id": 12345, "Notes": "x"}])


def test_set_category_and_undo(data_dir):
    repo.import_transactions(FILES, guessed([
        ("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback", "Groceries"),
        ("2025-11-04", 9.99, "NETFLIX", "bmo_cashback"),
    ], ["model", None], [0.7, None]))
    ids = repo.load_transactions()["id"].tolist()
    version = repo.labels_version()

    before = repo.set_category(ids, "restaurants")
    df = repo.load_transactions()
    assert df["Category"].tolist() == ["Restaurants"] * 2 and df["Source"].tolist() == ["manual"] * 2
    assert repo.labels_version() > version, "the categorizer learns again"

    assert repo.restore(before) == 2
    df = repo.load_transactions().set_index("Description")
    assert df.loc["SAVE ON FOODS", ["Category", "Source", "Confidence"]].tolist() == ["Groceries", "model", 0.7]
    assert df.loc["NETFLIX", ["Category", "Source"]].tolist() == ["Uncategorized", None]

    repo.set_category(ids, "Uncategorized")
    assert repo.load_transactions()["Source"].isna().all(), "no source without a category"
    with pytest.raises(ValueError, match="isn't one of your categories"):
        repo.set_category(ids, "Pets")
    assert repo.set_category([], "Groceries") == []


def test_review_holds_uncategorized_and_unsure_guesses(data_dir):
    repo.import_transactions(FILES, guessed([
        ("2025-11-01", 1.0, "SURE GUESS", "bmo_cashback", "Groceries"),
        ("2025-11-02", 1.0, "UNSURE GUESS", "bmo_cashback", "Groceries"),
        ("2025-11-03", 1.0, "YOURS", "bmo_cashback", "Groceries"),
        ("2025-11-04", 1.0, "UNKNOWN", "bmo_cashback"),
    ], ["memory", "model", "manual", None], [0.95, 0.7, None, None]))
    ids = repo.load_transactions().set_index("Description")["id"]

    assert repo.needs_review(0.85) == [ids["UNKNOWN"], ids["UNSURE GUESS"]], "newest first"
    assert repo.needs_review(0.6) == [ids["UNKNOWN"]]
    assert repo.needs_review(0.99) == [ids["UNKNOWN"], ids["UNSURE GUESS"], ids["SURE GUESS"]]

    before = repo.confirm_categories(repo.needs_review(0.99))
    assert [row["id"] for row in before] == sorted([ids["UNSURE GUESS"], ids["SURE GUESS"]])
    assert repo.needs_review(0.99) == [ids["UNKNOWN"]], "accepted guesses are yours now"
    assert repo.load_transactions().set_index("Description").loc["UNSURE GUESS", "Source"] == "manual"


# ---------- Categories and rules ----------

def test_add_rename_merge_and_delete_categories(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "VET", "bmo_cashback")]))
    [vet] = repo.load_transactions()["id"].tolist()

    assert repo.add_category("  Pets ", "Needs", "#6e6e6e") == "Pets"
    assert repo.categories().set_index("name").loc["Pets", "color"] == "#6E6E6E"
    for name, necessity, color, message in [("pets", "Needs", "#6E6E6E", "already a category"),
                                            ("Uncategorized", "Needs", "#6E6E6E", "kept for transactions"),
                                            ("Kids", "Maybe", "#6E6E6E", "Needs or Wants"),
                                            ("Kids", "Needs", "grey", "Choose a color"),
                                            ("", "Needs", "#6E6E6E", "Give the category a name")]:
        with pytest.raises(ValueError, match=message):
            repo.add_category(name, necessity, color)

    repo.set_category([vet], "Pets")
    rule_id = repo.add_rule("vet", "Pets")
    repo.update_category("Pets", "Animals", "Wants", "#6E6E6E")
    assert repo.load_transactions()["Category"].tolist() == ["Animals"], "transactions follow a new name"
    assert repo.rules()["category"].tolist() == ["Animals"], "and so do rules"
    repo.update_category("Animals", "animals", "Wants", "#6E6E6E")
    assert repo.load_transactions()["Category"].tolist() == ["animals"], "a change of case too"
    with pytest.raises(ValueError, match="Merge into it instead"):
        repo.update_category("animals", "Groceries", "Needs", "#6E6E6E")

    with pytest.raises(ValueError, match="1 transaction uses 'animals'"):
        repo.delete_category("animals")
    assert repo.merge_category("animals", "Miscellaneous") == 1
    assert repo.load_transactions()["Category"].tolist() == ["Miscellaneous"]
    assert repo.rules().set_index("id").loc[rule_id, "category"] == "Miscellaneous"
    assert "animals" not in repo.category_names()

    repo.add_category("Unused", "Wants", "#6E6E6E")
    repo.add_rule("something", "Unused")
    assert repo.delete_category("unused") == "Unused"
    assert "Unused" not in repo.category_names()
    assert repo.rules()["category"].tolist() == ["Miscellaneous"], "its rules went with it"


def test_category_usage_counts_transactions_and_rules(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "A", "bmo_cashback", "Groceries"),
                                                  ("2025-11-04", 5.0, "B", "bmo_cashback", "Groceries")]))
    repo.add_rule("a", "Groceries")
    usage = repo.category_usage().set_index("name")
    assert usage.loc["Groceries", ["transactions", "rules"]].tolist() == [2, 1]
    assert usage.loc["Travel", ["transactions", "rules"]].tolist() == [0, 0]


@pytest.mark.parametrize("kwargs, message", [
    ({"pattern": "   "}, "Enter the words to look for"),
    ({"pattern": "*!"}, "at least one letter or number"),
    ({"pattern": "([", "is_regex": True}, "isn't a valid regular expression"),
    ({"pattern": "x", "min_amount": 20, "max_amount": 10}, "smallest amount is more than the largest"),
    ({"pattern": "x", "category": "Pets"}, "Choose one of your categories"),
])
def test_bad_rules_are_refused(data_dir, kwargs, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        repo.add_rule(**{"category": "Groceries", **kwargs})
    assert repo.rules().empty


def test_rules_are_stored_newest_first(data_dir):
    first = repo.add_rule("jj bean", "restaurants")
    second = repo.add_rule(r"^UBER\b", "Rides", is_regex=True, card="scotia_scene", min_amount="5",
                           max_amount=40.5)
    df = repo.rules()
    assert df["id"].tolist() == [second, first]
    assert df.iloc[0][["pattern", "is_regex", "category", "card", "min_cents", "max_cents"]].tolist() == [
        r"^UBER\b", True, "Rides", "scotia_scene", 500, 4050]
    assert df.iloc[1]["category"] == "Restaurants", "spelled as the category is"
    repo.delete_rule(second)
    assert repo.rules()["id"].tolist() == [first]


def test_cards_in_your_data(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "A", "scotia_scene"),
                                                  ("2025-11-04", 5.0, "B", "bmo_cashback"),
                                                  ("2025-11-05", 5.0, "C", "bmo_cashback")]))
    assert repo.cards() == ["bmo_cashback", "scotia_scene"]


def test_settings_are_kept(data_dir):
    assert repo.get_setting("auto_threshold", 0.85) == 0.85
    version = repo.labels_version()
    repo.set_setting("auto_threshold", 0.9)
    assert repo.get_setting("auto_threshold") == 0.9
    assert repo.labels_version() > version, "the review list depends on it"


# ---------- Backups and export ----------

def test_backups_before_changes_keep_the_newest(data_dir, monkeypatch):
    monkeypatch.setattr(db, "KEEP_BACKUPS", 3)
    for day in range(1, 6):
        repo.import_transactions(FILES, transactions([(f"2025-11-{day:02d}", 1.0, f"T{day}", "bmo_cashback")]))

    backups = sorted(os.listdir(data_dir / "backups"))
    assert len(backups) == 3 and all(name.endswith("-import.db") for name in backups)

    conn = sqlite3.connect(data_dir / "backups" / backups[-1])
    try:
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 4, "taken before the last import"
    finally:
        conn.close()


def test_export_csv(data_dir):
    repo.import_transactions(FILES, transactions([("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback", "Groceries"),
                                                  ("2025-11-04", -9.99, "REFUND", "bmo_cashback")]))
    df = pd.read_csv(io.StringIO(repo.export_csv()))
    assert df.columns.tolist() == ["Date", "Amount", "Description", "Card", "Category", "Necessity", "Tags",
                                   "Split", "Notes"]
    assert df["Date"].tolist() == ["2025-11-04", "2025-11-03"]
    assert df["Amount"].tolist() == [-9.99, 45.67]
    assert df["Category"].tolist() == ["Uncategorized", "Groceries"]


def test_demo_mode_refuses_changes(data_dir, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    with pytest.raises(PermissionError):
        repo.import_transactions(FILES, transactions([("2025-11-03", 1.0, "X", "bmo_cashback")]))
    with pytest.raises(PermissionError):
        repo.update_transactions([{"id": 1, "Notes": "x"}])
    with pytest.raises(PermissionError):
        repo.undo_import("any")
    for change in (lambda: repo.set_category([1], "Groceries"), lambda: repo.confirm_categories([1]),
                   lambda: repo.restore([{"id": 1}]), lambda: repo.add_rule("x", "Groceries"),
                   lambda: repo.delete_rule(1), lambda: repo.add_category("X", "Needs", "#6E6E6E"),
                   lambda: repo.update_category("Groceries", "Food", "Needs", "#5A8F29"),
                   lambda: repo.merge_category("Travel", "Groceries"), lambda: repo.delete_category("Travel"),
                   lambda: repo.set_setting("auto_threshold", 0.9)):
        with pytest.raises(PermissionError):
            change()
    assert db.backup("test") is None
