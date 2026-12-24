"""From uploaded files to transactions ready to import (core/importer.py)."""
import json

import pytest
from plotly.utils import PlotlyJSONEncoder

from config import settings
from core import importer, repo
from core.parsers import StatementError
from pages.import_statements.components import file_summary
from support import BMO_CSV, BMO_CSV_EMPTY, BMO_PDF_LINES, SCOTIA_CSV, data_url, make_pdf, texts


def read_one(raw, name, mime="text/csv"):
    uploads, problems = importer.read_uploads([data_url(raw, mime)], [name])
    assert problems == []
    [upload] = uploads
    return upload


def test_size_limit():
    limit = importer.MAX_UPLOAD_BYTES
    assert len(importer.decode_upload(data_url(b"a" * limit))) == limit
    with pytest.raises(StatementError, match="over the 5 MB limit"):
        importer.decode_upload(data_url(b"a" * (limit + 1)))


def test_malformed_uploads_are_reported(data_dir):
    uploads, problems = importer.read_uploads(["no-comma-here", "data:text/csv;base64,@@@@"], ["a.csv", "b.csv"])
    assert uploads == []
    assert problems == ["a.csv: skipped. The upload was empty or malformed.",
                        "b.csv: skipped. The upload couldn't be decoded."]


def test_refunds_are_kept_and_payments_left_out(data_dir):
    upload = read_one(BMO_CSV, "bmo.csv")
    assert sorted(upload.kept["Amount"]) == [-20.00, 12.50, 45.67]
    assert sorted(upload.skipped["Description"]) == ["CASHBACK REDEMPTION", "PAYMENT RECEIVED - THANK YOU"]

    summary = importer.summarize(upload)
    assert summary["refunds"] == [{"date": "2025-11-05", "description": "AMAZON.CA RETURN AMAZON.CA ON",
                                   "amount": -20.0}]
    assert (summary["skipped"], summary["skipped_total"]) == (2, 525.0)

    text = importer.describe(upload)
    assert text.startswith("bmo.csv: BMO CashBack, Nov 03, 2025 to Nov 15, 2025, 3 transactions, $58.17 in purchases.")
    assert "Kept 1 refund(s)" in text and "AMAZON.CA RETURN" in text
    assert "Left out 2 payment(s) and reward credit(s) totaling $525.00." in text
    assert "statement_rules.json" in text, "says how to treat a refund as a payment instead"


def test_the_demo_doesnt_ask_visitors_to_edit_a_file(monkeypatch):
    f = {"name": "demo.csv", "format": "Demo Bank CSV", "period_start": "2026-11-16", "period_end": "2026-12-15",
         "card": "scotia_scene", "refunds": [{"date": "2026-11-20", "description": "CEDAR OUTFITTERS", "amount": -80.0}]}
    rows = [{"Amount": -80.0}, {"Amount": 25.0}]

    def card_text():
        return texts(json.loads(json.dumps(file_summary(0, f, rows), cls=PlotlyJSONEncoder)))

    assert importer.REFUND_HINT in card_text(), "your own copy says how to treat a refund as a payment"
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    words = card_text()
    assert any(w.startswith("Kept 1 refund") and "CEDAR OUTFITTERS -$80.00" in w for w in words), "still listed"
    assert importer.REFUND_HINT not in words, "the demo's visitors can't edit src/config/statement_rules.json"


def test_pdf_summary_mentions_the_subtotal(data_dir):
    upload = read_one(make_pdf(BMO_PDF_LINES), "bmo.pdf", "application/pdf")
    assert importer.summarize(upload)["matches_subtotal"] is True
    text = importer.describe(upload)
    assert "Nov 03, 2025 to Dec 02, 2025" in text
    assert "The transactions add up to the statement's subtotal." in text


def test_a_bad_file_doesnt_stop_the_others(data_dir):
    uploads, problems = importer.read_uploads([data_url(b"hello"), data_url(SCOTIA_CSV)], ["notes.txt", "scene.csv"])
    assert [u.name for u in uploads] == ["scene.csv"]
    assert len(problems) == 1 and problems[0].startswith("notes.txt: skipped. Unrecognized file.")
    assert importer.describe(uploads[0]).startswith("scene.csv: Scotia Scene,")


def test_empty_statement(data_dir):
    upload = read_one(BMO_CSV_EMPTY, "empty.csv")
    assert importer.describe(upload).startswith("empty.csv: BMO CashBack, no dates, 0 transactions")


def test_skip_phrases_ignore_case_and_spacing():
    phrases = importer.load_skip_phrases()
    assert importer.is_payment_or_reward("payment   received -  thank you", phrases)
    assert importer.is_payment_or_reward("MB-CREDIT CARD/LOC PAY.", phrases)
    assert not importer.is_payment_or_reward("AMAZON.CA RETURN", phrases)


def test_store_round_trip(data_dir):
    uploads, _ = importer.read_uploads([data_url(BMO_CSV), data_url(SCOTIA_CSV)], ["bmo.csv", "momentum.csv"])
    store = importer.to_store(uploads)
    json.dumps(store)  # a dcc.Store only holds JSON

    files, df = importer.from_store(store)
    assert [f["card"] for f in files] == ["bmo_cashback", "scotia_momentum"]
    assert (files[0]["period_start"], files[0]["period_end"]) == ("2025-11-03", "2025-11-15")
    assert files[1]["card_choices"] == ["scotia_momentum", "scotia_scene"] and files[1]["card_from"] == "file name"
    assert df["File"].tolist() == [0, 0, 0, 1, 1, 1]
    assert str(df["Date"].dtype).startswith("datetime64")


def test_importing_the_same_file_again_is_noticed(data_dir):
    upload = read_one(BMO_CSV, "bmo.csv")
    repo.import_transactions(*importer.from_store(importer.to_store([upload])))

    again = read_one(BMO_CSV, "renamed.csv")
    assert importer.summarize(again)["imported_before"] is not None
    assert "You imported this exact file on" in importer.describe(again)


# ---------- Which card a Scotia CSV is from ----------

def test_a_scotia_csv_without_a_card_waits_for_your_choice(data_dir):
    upload = read_one(SCOTIA_CSV, "statement.csv")
    assert upload.statement.card is None and upload.card_from is None
    assert "card not chosen yet" in importer.describe(upload)

    store = importer.to_store([upload])
    assert not importer.ready_to_import(store)
    with pytest.raises(ValueError, match="Choose one of the cards offered"):
        importer.set_card(store, 0, "bmo_cashback")

    chosen = importer.set_card(store, 0, "scotia_scene")
    assert importer.ready_to_import(chosen)
    assert {row["Card"] for row in chosen["transactions"]} == {"scotia_scene"}
    assert chosen["files"][0]["card_from"] == "you"

    # Next time, the same card is suggested
    later = read_one(SCOTIA_CSV, "another statement.csv")
    assert (later.statement.card, later.card_from) == ("scotia_scene", "last time")


def test_a_card_in_the_file_name_wins_over_the_last_choice(data_dir):
    repo.set_setting(importer.SCOTIA_CARD_SETTING, "scotia_scene")
    upload = read_one(SCOTIA_CSV, "Momentum Nov 2025.csv")
    assert (upload.statement.card, upload.card_from) == ("scotia_momentum", "file name")


def test_scotia_card_payments_are_left_out(data_dir):
    """Scotiabank prints a payment from your bank account as a "scotiabank transit" credit."""
    upload = read_one(SCOTIA_CSV, "scene.csv")
    assert sorted(upload.skipped["Description"]) == ["PAYMENT FROM - *****12*3456", "SCOTIABANK TRANSIT"]
    assert upload.kept["Amount"].tolist() == [54.32, 18.20, -15.00]


# ---------- The preview ----------

def test_prepare_marks_duplicates_and_suggests_categories(data_dir):
    first = read_one(BMO_CSV, "bmo.csv")
    repo.import_transactions(*importer.from_store(importer.to_store([first])))

    uploads, _ = importer.read_uploads([data_url(BMO_CSV), data_url(SCOTIA_CSV)], ["bmo.csv", "scene.csv"])
    prepared = importer.prepare(importer.to_store(uploads))
    json.dumps(prepared)
    rows = {row["Description"]: row for row in prepared["transactions"]}
    assert rows["SAVE ON FOODS #2231 VANCOUVER BC"]["Duplicate"] is True
    assert rows["LOBLAWS 1234"]["Duplicate"] is False
    assert rows["LOBLAWS 1234"]["Category"] == "Groceries", "a seed keyword"
    assert rows["LOBLAWS 1234"]["Source"] == "seed" and rows["LOBLAWS 1234"]["Reason"]
    assert all(set(row) >= {"Category", "Source", "Confidence", "Reason", "Suggestions"} for row in rows.values())

    files, df = importer.to_import(prepared)
    assert "Duplicate" not in df and "Suggestions" not in df
    result = repo.import_transactions(files, df)
    assert (result["added"], result["duplicates"]) == (3, 3), "the Scotia file's three; the BMO file's are already in"
    loblaws = repo.load_transactions().set_index("Description").loc["LOBLAWS 1234"]
    assert loblaws[["Category", "Source"]].tolist() == ["Groceries", "seed"]


def test_import_summary():
    result = {"added": 3, "duplicates": 1, "purchases": 58.17, "refunds": 20.0, "categorized": 2, "uncategorized": 1}
    assert importer.describe_import(result).splitlines() == [
        "Added 3 new transactions: $58.17 in purchases, $20.00 in refunds.",
        "Skipped 1 already in your data.",
    ]
    assert importer.describe_import({**result, "duplicates": 0, "refunds": 0.0}) == (
        "Added 3 new transactions: $58.17 in purchases."
    )
    assert importer.describe_import({**result, "added": 0, "duplicates": 3}) == (
        "No new transactions found. Skipped 3 already in your data."
    )
