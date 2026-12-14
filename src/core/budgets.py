"""
The Overview's budgets: for each category with a monthly budget (set on the
Settings page), how the latest complete month ended against it, and how the
month after is pacing so far.

Pacing compares what's spent so far with the share of the budget the days so
far would get if spending were even across the month: by the 10th of a
30-day month, a third. Your data decides how far "so far" goes: statements
come in once or twice a month, so it's the date of your latest transaction,
not today.
"""
import calendar
from dataclasses import dataclass

import pandas as pd

from core.overview import by_month


@dataclass
class Budget:
    category: str
    color: str
    budget: float
    spent: float              # in the headline month
    typical: float            # the median month over the comparison months
    current: float = None     # in the month after, so far; None when your data has none of it
    pace: float = None        # what the budget allows for the days so far

    @property
    def left(self):
        """What's left of the budget in the headline month; negative when over."""
        return self.budget - self.spent

    @property
    def over_pace(self):
        return self.current is not None and self.current > self.pace


def current_month(months, month, data_end):
    """
    The month after the headline month, if your data reaches into it and the
    period includes it, with the share of it your data covers.

    Returns:
        tuple: (pd.Period, fraction) or (None, None).
    """
    if data_end is None or pd.isna(data_end):
        return None, None
    end = pd.Timestamp(data_end)
    after = month + 1
    if end.to_period("M") != after or after not in set(months):
        return None, None
    return after, end.day / calendar.monthrange(end.year, end.month)[1]


def budgets(rows, months, month, basis, data_end, categories):
    """
    Args:
        rows (pd.DataFrame): The period's transactions, on the cards picked,
            in every category, with trips applied.
        months (pd.PeriodIndex): Every month in the period.
        month (pd.Period): The headline month: the latest complete one.
        basis (pd.PeriodIndex): The complete months, for the typical month.
        data_end: The date of your latest transaction.
        categories (pd.DataFrame): From repo.categories(), with budgets.

    Returns:
        list[Budget]: One per category with a budget, in display order.
    """
    after, covered = current_month(months, month, data_end)
    out = []
    for row in categories.itertuples(index=False):
        if pd.isna(row.budget) or row.budget <= 0:
            continue
        totals = by_month(rows[rows["Category"] == row.name], months)
        item = Budget(category=row.name, color=row.color, budget=float(row.budget), spent=float(totals[month]),
                      typical=float(pd.Series([totals[m] for m in basis]).median()))
        if after is not None:
            item.current, item.pace = float(totals[after]), float(row.budget) * covered
        out.append(item)
    return out
