"""BMO CashBack Mastercard: the CSV export from BMO online banking."""
import io

import pandas as pd

from .common import decode_text, is_pdf, make_statement

CARD = "bmo_cashback"
FORMAT = "BMO CashBack CSV"


def detect(raw, filename=""):
    if is_pdf(raw):
        return False
    text = decode_text(raw)
    return "Transaction Amount" in text and "Card #" in text


def parse(raw, filename=""):
    df = pd.read_csv(io.StringIO(decode_text(raw)), skiprows=1)  # the first row is a timestamp
    df = df.rename(columns={"Transaction Date": "Date", "Transaction Amount": "Amount"})[["Date", "Amount", "Description"]]
    df["Date"] = pd.to_datetime(df["Date"], format="%Y%m%d")
    return make_statement(df, CARD, FORMAT)
