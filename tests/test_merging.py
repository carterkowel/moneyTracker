"""Merging merchant names from the Settings page (core/merging.py), and checking copies left alone."""
import json

import pandas as pd
import pytest

from config import settings
from core import db, duplicates, merchant, merging, repo
from support import transactions

FILES = [{"name": "nov.csv", "sha256": "abc", "card": "scotia_scene",
          "period_start": "2026-11-01", "period_end": "2026-11-30"}]


def load(descriptions):
    repo.import_transactions(FILES, transactions(
        [(f"2026-11-{i + 1:02d}", 10.0 + i, d, "scotia_scene", "Groceries") for i, d in enumerate(descriptions)]))


def names():
    return sorted(set(repo.load_transactions()["Merchant"]))


def test_merging_names(data_dir):
    load(["SAFEWAY #4931 VANCOUVER BC", "DSAFEWAY #4931 VANCOUVER BC", "SAFEWAY GAS VANCOUVER BC",
          "KINS FARM MARKET"])
    assert names() == ["DSAFEWAY", "KINS FARM MARKET", "SAFEWAY", "SAFEWAY GAS"]

    assert merging.merge(["dsafeway"], "Safeway") == 1
    assert names() == ["KINS FARM MARKET", "SAFEWAY", "SAFEWAY GAS"]
    with open(data_dir / "merchant_aliases.json", encoding="utf-8") as f:
        assert json.load(f) == {"names": {"SAFEWAY": ["DSAFEWAY"]}}
    assert merging.merged() == [("SAFEWAY", ["DSAFEWAY"], "SAFEWAY")]

    # Merging the name others are merged into takes them along
    assert merging.merge(["SAFEWAY", "SAFEWAY GAS"], "SAFEWAY STORES") == 3
    assert names() == ["KINS FARM MARKET", "SAFEWAY STORES"]
    assert merchant.name("DSAFEWAY #12 BURNABY BC") == "SAFEWAY STORES", "DSAFEWAY -> SAFEWAY -> SAFEWAY STORES"

    # Merging back the other way doesn't make a loop
    merging.merge(["SAFEWAY STORES"], "SAFEWAY")
    assert names() == ["KINS FARM MARKET", "SAFEWAY"]
    assert merging.merged() == [("SAFEWAY", ["DSAFEWAY", "SAFEWAY STORES"], "SAFEWAY"),
                                ("SAFEWAY STORES", ["SAFEWAY GAS"], "SAFEWAY")]

    assert merging.unmerge("SAFEWAY STORES", "SAFEWAY GAS") == 1
    assert names() == ["KINS FARM MARKET", "SAFEWAY", "SAFEWAY GAS"]

    for args, problem in [((["X"], " "), "Enter the name"), (([], "SAFEWAY"), "Choose the names"),
                          ((["SAFEWAY"], "safeway"), "Choose the names"), ((["X"], "Y" * 61), "60 characters")]:
        with pytest.raises(ValueError, match=problem):
            merging.merge(*args)


def test_a_broken_names_file_is_reported_not_overwritten(data_dir):
    path = data_dir / "merchant_aliases.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="isn't valid JSON"):
        merging.merge(["A B C"], "ABC")
    assert path.read_text(encoding="utf-8") == "{not json"


def test_merging_is_off_in_the_demo(data_dir, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    with pytest.raises(PermissionError, match="off in the demo"):
        merging.merge(["DSAFEWAY"], "SAFEWAY")
    with pytest.raises(PermissionError):
        merging.mark_not_same("A", "B")


@pytest.mark.parametrize("a, b, alike", [
    ("EVO CARSHARE", "EVOCARSHARE", True),            # the same letters
    ("DSAFEWAY", "SAFEWAY", True),                    # a stray first letter
    ("STARBUCKS COFF", "STARBUCKS COFFEE", True),     # cut short
    ("GREEN LETTUCE RESTAURA", "GREEN LETTUCE RESTAURANT", True),
    ("DARBYS PUB", "DARBY'S PUB", True),
    ("FRESH ST MARKET", "FRESH ST MARKETS", True),   # a letter apart
    ("SAFEWAY", "SAFE STORAGE", False),
    ("PHO", "PHO HOA", False),                        # too short to tell
    ("THE KEG", "THE BOXCAR", False),
])
def test_names_that_look_alike(a, b, alike):
    assert merging.look_alike(a, b) is alike


def test_suggestions(data_dir):
    counts = pd.Series({"SAFEWAY": 40, "DSAFEWAY": 3, "STARBUCKS": 10, "STARBUCKS COFF": 2, "THE KEG": 5,
                        "THE BOXCAR": 4, "JJ BEAN": 30})
    assert merging.suggestions(counts) == [("SAFEWAY", "DSAFEWAY", 43), ("STARBUCKS", "STARBUCKS COFF", 12)]

    merging.mark_not_same("STARBUCKS COFF", "starbucks")
    merging.mark_not_same("STARBUCKS", "STARBUCKS COFF")  # twice is the same as once
    assert merging.not_same_pairs() == [("STARBUCKS", "STARBUCKS COFF")]
    assert merging.suggestions(counts, merging.not_same_pairs()) == [("SAFEWAY", "DSAFEWAY", 43)]


def test_checked_copies_stay_checked(data_dir):
    with db.connect() as conn:
        conn.executemany(db.INSERT_TRANSACTION, [
            ("2026-03-14", 450, "JJ BEAN", "JJ BEAN", "scotia_scene", "Restaurants", "legacy",
             None, None, None),
            ("2026-03-14", 450, "PHO HOA", "PHO HOA", "scotia_scene", "Restaurants", "legacy",
             None, None, None),
        ])
        assert duplicates.left_alone(conn) == [("2026-03-14", 4.5, "scotia_scene", ["JJ BEAN", "PHO HOA"])]
    duplicates.mark_checked("2026-03-14", 4.5, "scotia_scene")
    with db.connect() as conn:
        assert duplicates.left_alone(conn) == []
        assert len(duplicates.left_alone(conn, include_checked=True)) == 1
        assert len(duplicates.find(conn)) == 0
