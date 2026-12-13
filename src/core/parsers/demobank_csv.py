"""
Statements from Demo Bank, the live demo's fictional bank (core.demo.bank).

Only read in demo mode, and only if the file's signature shows Demo Bank made
it. With your own data, a Demo Bank file is refused: it's made-up spending.
"""
import pandas as pd

from config import settings
from .common import StatementError, make_statement

FORMAT = "Demo Bank CSV"


def detect(raw, filename=""):
    from core.demo import bank
    return bank.is_statement(raw)


def parse(raw, filename=""):
    from core.demo import bank
    if not settings.DEMO_MODE:
        raise StatementError("This is a statement from the moneyTracker demo's Demo Bank. "
                             "Its spending is made up, so it can't go in your own data.")
    try:
        card, period, rows = bank.read(raw)
    except bank.BankError as e:
        raise StatementError(str(e)) from None

    df = pd.DataFrame(rows, columns=["Date", "Description", "Amount"])
    df["Date"] = pd.to_datetime(df["Date"])
    return make_statement(df, card, FORMAT, period=(pd.Timestamp(period.start), pd.Timestamp(period.through)))
