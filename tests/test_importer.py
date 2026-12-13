"""From uploaded files to transactions ready to import (core/importer.py)."""
import json

import pytest

from core import importer, repo
from core.parsers import StatementError
from support import BMO_CSV, BMO_CSV_EMPTY, BMO_PDF_LINES, SCOTIA_CSV, data_url, make_pdf


def test_size_limit():
    limit = importer.MAX_UPLOAD_BYTES
    assert len(importer.decode_upload(data_url(b"a" * limit))) == limit
    with pytest.raises(StatementError, match="over the 5 MB limit"):
        importer.decode_upload(data_url(b"a" * (limit + 1)))


def test_malformed_uploads_are_reported(data_dir):
    uploads, report = importer.read_uploads(["no-comma-here", "data:text/csv;base64,@@@@"], ["a.csv", "b.csv"])
    assert uploads == []
    assert "a.csv: skipped. The upload was empty or malformed." in report
    assert "b.csv: skipped. The upload couldn't be decoded." in report


def test_refunds_are_kept_and_payments_left_out(data_dir):
    uploads, report = importer.read_uploads([data_url(BMO_CSV)], ["bmo.csv"])
    [upload] = uploads

    assert sorted(upload.kept["Amount"]) == [-20.00, 12.50, 45.67]
    assert sorted(upload.skipped["Description"]) == ["CASHBACK REDEMPTION", "PAYMENT RECEIVED - THANK YOU"]
    assert report.startswith(
        "bmo.csv: BMO CashBack, Nov 03, 2025 to Nov 15, 2025, 3 transactions, $58.17 in purchases."
    )
    assert "Kept 1 refund(s)" in report and "AMAZON.CA RETURN" in report
    assert "Left out 2 payment(s) and reward credit(s) totaling $525.00." in report
    assert "statement_rules.json" in report, "says how to treat a refund as a payment instead"


def test_pdf_report_mentions_the_subtotal(data_dir):
    _, report = importer.read_uploads([data_url(make_pdf(BMO_PDF_LINES), "application/pdf")], ["bmo.pdf"])
    assert "Nov 03, 2025 to Dec 02, 2025" in report
    assert "The transactions add up to the statement's subtotal." in report


def test_a_bad_file_doesnt_stop_the_others(data_dir):
    uploads, report = importer.read_uploads([data_url(b"hello"), data_url(SCOTIA_CSV)], ["notes.txt", "scene.csv"])
    assert [u.name for u in uploads] == ["scene.csv"]
    assert "notes.txt: skipped. Unrecognized file." in report
    assert "scene.csv: Scotia Scene," in report


def test_empty_statement(data_dir):
    _, report = importer.read_uploads([data_url(BMO_CSV_EMPTY)], ["empty.csv"])
    assert "Unexpected error" not in report
    assert "empty.csv: BMO CashBack, no dates, 0 transactions" in report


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
    assert df["File"].tolist() == [0, 0, 0, 1, 1, 1]
    assert str(df["Date"].dtype).startswith("datetime64")


def test_importing_the_same_file_again_is_noticed(data_dir):
    uploads, _ = importer.read_uploads([data_url(BMO_CSV)], ["bmo.csv"])
    repo.import_transactions(*importer.from_store(importer.to_store(uploads)))

    _, report = importer.read_uploads([data_url(BMO_CSV)], ["renamed.csv"])
    assert "You imported this exact file on" in report


def test_import_summary():
    result = {"added": 3, "duplicates": 1, "purchases": 58.17, "refunds": 20.0, "categorized": 2, "uncategorized": 1}
    assert importer.describe_import(result).splitlines() == [
        "Added 3 new transactions: $58.17 in purchases, $20.00 in refunds.",
        "Categorized automatically: 2. Uncategorized: 1 (listed first in the table below).",
        "Skipped 1 already in your data.",
    ]
    assert importer.describe_import({**result, "added": 0, "duplicates": 3}) == (
        "No new transactions found. Skipped 3 already in your data."
    )
