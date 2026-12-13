"""Pieces shared by the statement readers."""
import functools
import io
from dataclasses import dataclass

import fitz as pymupdf
import pandas as pd

# Every reader returns transactions with these columns. Credits (refunds,
# payments) have negative amounts.
COLUMNS = ["Date", "Amount", "Description", "Card"]

CARD_NAMES = {
    "bmo_cashback": "BMO CashBack",
    "scotia_momentum": "Scotia Momentum",
    "scotia_scene": "Scotia Scene",
    "demo_everyday": "Demo Everyday Visa",
    "demo_grocery": "Demo Grocery Mastercard",
}
DEMO_CARDS = ("demo_everyday", "demo_grocery")  # the live demo's made-up cards (core.demo.generator.CARDS)


def card_label(card):
    """A card's name for people, e.g. 'bmo_cashback' -> 'BMO CashBack'."""
    return CARD_NAMES.get(card) or card or "No card"


class StatementError(ValueError):
    """A statement couldn't be read. The message is shown to the user as is."""


@dataclass
class ParsedStatement:
    """One statement's transactions and what is known about the statement."""
    transactions: pd.DataFrame
    card: str
    format_name: str
    period_start: pd.Timestamp = None
    period_end: pd.Timestamp = None
    matches_subtotal: bool = None  # None if the format has no subtotal to check against


def make_statement(df, card, format_name, period=None, matches_subtotal=None):
    """
    Finish a reader's DataFrame: set the card, clean amounts, drop rows without
    a date or amount, and work out the period from the dates if the statement
    doesn't state one.

    Args:
        df (pd.DataFrame): Date (datetime), Amount and Description columns.
        card (str): e.g. 'bmo_cashback'.
        format_name (str): Shown to the user, e.g. 'BMO CashBack PDF'.
        period (tuple): (first day, last day) printed on the statement, if any.
        matches_subtotal (bool): Whether the transactions add up to the statement's subtotal.
    """
    df = df.copy()
    df["Card"] = card
    df["Amount"] = pd.to_numeric(df["Amount"], errors="coerce").astype("float64").round(2)
    df["Description"] = df["Description"].fillna("").astype(str)
    df = df.dropna(subset=["Date", "Amount"])[COLUMNS].reset_index(drop=True)

    if period is None and len(df):
        period = (df["Date"].min(), df["Date"].max())
    start, end = period if period else (None, None)
    return ParsedStatement(df, card, format_name, start, end, matches_subtotal)


def is_pdf(raw):
    return b"%PDF-" in raw[:1024]


def decode_text(raw):
    """Decode a CSV's bytes, allowing for a byte order mark and non-UTF-8 exports."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def csv_columns(text):
    """The column names in a CSV's first row, or an empty set if it isn't a readable CSV."""
    try:
        return {str(c).strip() for c in pd.read_csv(io.StringIO(text), nrows=0).columns}
    except (ValueError, pd.errors.ParserError):
        return set()


@functools.lru_cache(maxsize=4)
def pdf_text(raw):
    """
    The text of every page of a PDF. Cached, because a PDF is read once to
    recognize it and again to parse it.

    Raises:
        StatementError: If the file can't be opened as a PDF.
    """
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            return "".join(page.get_text() + "\n" for page in doc)
    except Exception as e:
        raise StatementError(f"Couldn't open this PDF ({e}).") from e
