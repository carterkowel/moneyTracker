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
    """Every transaction as the Edit & Upload table holds it."""
    df = repo.load_transactions()
    df["Date"] = df["Date"].dt.strftime("%Y-%m-%d")
    return df.drop(columns=["Necessity", "Source"]).to_dict("records")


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


def test_respelling_a_category_reaches_its_transactions(data_dir, monkeypatch):
    repo.import_transactions(FILES, transactions([("2025-11-03", 5.0, "X", "bmo_cashback", "Groceries")]))
    config = [("groceries" if name == "Groceries" else name, necessity) for name, necessity in db.load_category_config()]
    monkeypatch.setattr(db, "load_category_config", lambda: config)

    db.init_db()
    assert "groceries" in repo.category_names() and "Groceries" not in repo.category_names()
    assert repo.load_transactions()["Category"].tolist() == ["groceries"]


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
    assert df.loc["MYSTERY", ["Category", "Necessity", "Source"]].tolist() == ["Uncategorized", "Unknown", "legacy"]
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
    assert groceries[["Category", "Necessity", "Source"]].tolist() == ["Groceries", "Needs", "rule"]

    # The same statement again, its descriptions printed a little differently
    again = batch.assign(Description=batch["Description"].str.replace(" VANCOUVER BC", ""))
    result = repo.import_transactions(FILES, again)
    assert (result["added"], result["duplicates"]) == (0, 4)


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
    repo.import_transactions(FILES, transactions([
        ("2025-11-03", 45.67, "SAVE ON FOODS", "bmo_cashback", "Groceries"),
        ("2025-11-04", 9.99, "NETFLIX", "bmo_cashback"),
    ]))
    rows = table_rows()
    netflix = next(row for row in rows if row["Description"] == "NETFLIX")
    netflix.update(Category="recreation/entertainment", Notes="  shared   with Sam ")

    assert repo.update_transactions(rows) == 1
    df = repo.load_transactions().set_index("Description")
    assert df.loc["NETFLIX", ["Category", "Necessity", "Source", "Notes"]].tolist() == [
        "Recreation/entertainment", "Wants", "manual", "shared with Sam"]
    assert df.loc["SAVE ON FOODS", "Source"] == "rule", "rows that didn't change are left alone"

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


def test_rows_that_are_gone_are_refused(data_dir):
    with pytest.raises(ValueError, match="Reload the page"):
        repo.update_transactions([{"id": 12345, "Notes": "x"}])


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
    assert df.columns.tolist() == ["Date", "Amount", "Description", "Card", "Category", "Necessity", "Notes"]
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
    assert db.backup("test") is None
