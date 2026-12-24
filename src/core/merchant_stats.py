"""
A merchant's page: what you spend there and when, against a typical month.

The past year is the 12 complete months up to your latest one, as on the
Month in review. A merchant is a cleaned name (core/merchant.py), so every
spelling on your statements that cleans to it, or that you merged into it,
counts as the same place.
"""
from dataclasses import dataclass, field

import pandas as pd

from core.overview import ended, merchant_names

MONTHS = 12
LATEST = 8          # purchases listed
SPELLINGS = 5       # spellings on statements listed
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass
class Stats:
    name: str
    category: str                     # the one most of its transactions have
    months: pd.PeriodIndex            # the past year: complete months, oldest first
    totals: pd.Series                 # spent each month, by months
    typical: float                    # the middle month
    total: float                      # in the past year
    count: int                        # purchases in the past year
    category_share: float = None      # of the category's spending in the past year
    average: float = None             # a purchase, in the past year
    average_before: float = None      # in the 12 months before
    weekdays: list = field(default_factory=list)  # purchases on each day of the week, Monday first
    latest: pd.DataFrame = None       # the latest purchases and refunds: Date, Description, Card, Amount
    all_count: int = 0                # every transaction, ever
    spellings: list = field(default_factory=list)  # (as printed, how many), most first
    first: pd.Timestamp = None        # the first transaction
    sources: pd.Series = None         # how its categories were set: Source -> transactions

    @property
    def month(self):
        """The latest complete month."""
        return self.months[-1] if len(self.months) else None

    @property
    def busiest(self):
        """(the two busiest days, their share of purchases), or None with too few purchases."""
        total = sum(self.weekdays)
        if total < 4:
            return None
        top = sorted(range(7), key=lambda d: (-self.weekdays[d], d))[:2]
        return [WEEKDAYS[d] for d in sorted(top)], (self.weekdays[top[0]] + self.weekdays[top[1]]) / total


def names(rows):
    """Every merchant name in your transactions."""
    return set(merchant_names(rows))


def find(rows, name):
    """The name as your transactions have it, matched without regard to case; None if there's none."""
    wanted = (name or "").strip().upper()
    if not wanted:
        return None
    return next((n for n in names(rows) if n.upper() == wanted), None)


def stats(rows, name, today=None):
    """
    Args:
        rows (pd.DataFrame): All your transactions, from repo.load_transactions().
        name (str): The merchant, as find() returns it.

    Returns:
        Stats, or None when there are no transactions with that name.
    """
    rows = rows.assign(Name=merchant_names(rows))
    mine = rows[rows["Name"] == name]
    if mine.empty:
        return None

    data_end = rows["Date"].max()
    last = data_end.to_period("M")
    span = pd.period_range(last - MONTHS, last, freq="M")  # one more, in case the latest isn't over
    complete = ended(span, today=today, data_end=data_end)
    months = complete[-MONTHS:] if len(complete) else span
    first_month = rows["Date"].min().to_period("M")
    months = months[months >= first_month]

    period = mine["Date"].dt.to_period("M")
    in_year = mine[period.isin(months)]
    totals = in_year.groupby(in_year["Date"].dt.to_period("M"))["Amount"].sum().reindex(months, fill_value=0.0)
    buys = in_year[in_year["Amount"] > 0]
    before = mine[(period < months[0]) & (period >= months[0] - MONTHS) & (mine["Amount"] > 0)] \
        if len(months) else mine.iloc[0:0]

    category = mine["Category"].value_counts().index[0]
    same = rows[(rows["Category"] == category) & rows["Date"].dt.to_period("M").isin(months)]
    whole = float(same["Amount"].sum())
    spelled = mine["Description"].value_counts()
    return Stats(
        name=name, category=category, months=months, totals=totals,
        typical=float(totals.median()) if len(totals) else 0.0,
        total=float(in_year["Amount"].sum()), count=len(buys),
        category_share=float(in_year["Amount"].sum()) / whole if whole > 0 else None,
        average=float(buys["Amount"].mean()) if len(buys) else None,
        average_before=float(before["Amount"].mean()) if len(before) else None,
        weekdays=[int((buys["Date"].dt.weekday == d).sum()) for d in range(7)],
        latest=mine.sort_values(["Date", "id"], ascending=False).head(LATEST)[["Date", "Description", "Card",
                                                                                "Amount"]],
        all_count=len(mine),
        spellings=list(spelled.head(SPELLINGS).items()),
        first=mine["Date"].min(),
        sources=mine["Source"].fillna("").value_counts(),
    )
