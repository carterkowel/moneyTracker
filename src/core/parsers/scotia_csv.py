"""Scotiabank Momentum and Scene Visa: the CSV export from Scotia online banking."""
import io

import pandas as pd

from .common import StatementError, csv_columns, decode_text, is_pdf, make_statement

FORMAT = "Scotia CSV"

# The export doesn't say which card it's from. The file name may (put Momentum
# or Scene in it); otherwise the import page asks.
CARDS = ("scotia_momentum", "scotia_scene")
CARD_HINTS = (("momentum", "scotia_momentum"), ("scene", "scotia_scene"))


def detect(raw, filename=""):
    return not is_pdf(raw) and {"Date", "Amount", "Description"} <= csv_columns(decode_text(raw))


def card_from_filename(filename):
    name = (filename or "").lower()
    return next((card for hint, card in CARD_HINTS if hint in name), None)


def parse(raw, filename=""):
    """The card is None when the file name doesn't say which one it is."""
    card = card_from_filename(filename)
    try:
        df = pd.read_csv(io.StringIO(decode_text(raw)))[["Date", "Amount", "Description"]].copy()
    except (KeyError, pd.errors.ParserError) as e:
        raise StatementError(f"Couldn't read this Scotia CSV: {e}") from e
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    df["Amount"] = df["Amount"].astype(float)
    return make_statement(df, card, FORMAT)
