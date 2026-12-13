"""Scotiabank Momentum and Scene Visa: the CSV export from Scotia online banking."""
import io

import pandas as pd

from .common import StatementError, csv_columns, decode_text, is_pdf, make_statement

FORMAT = "Scotia CSV"

# The export doesn't say which card it's from, so the file name has to
CARD_HINTS = (("momentum", "scotia_momentum"), ("scene", "scotia_scene"))


def detect(raw, filename=""):
    return not is_pdf(raw) and {"Date", "Amount", "Description"} <= csv_columns(decode_text(raw))


def card_from_filename(filename):
    name = (filename or "").lower()
    return next((card for hint, card in CARD_HINTS if hint in name), None)


def parse(raw, filename=""):
    card = card_from_filename(filename)
    if card is None:
        raise StatementError(
            "This looks like a Scotia CSV, but the file doesn't say which card it's from. "
            "Put Momentum or Scene in the file name and upload it again."
        )
    df = pd.read_csv(io.StringIO(decode_text(raw)))[["Date", "Amount", "Description"]].copy()
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    df["Amount"] = df["Amount"].astype(float)
    return make_statement(df, card, FORMAT)
