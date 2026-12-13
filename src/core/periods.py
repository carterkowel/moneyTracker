"""
Date ranges and monthly totals shared by the Overview, Card comparison and
budget pages, so every page averages spending the same way.
"""
import pandas as pd


def filter_period(df, method, year=None, start=None, end=None):
    """
    Pick the transactions in a date range, and the calendar months it covers.

    The months are clipped to the months the data covers, so months before
    your first statement or after your latest one don't count as $0.

    Args:
        df (pd.DataFrame): Transactions with a datetime 'Date' column.
        method (str): 'all', 'last12' (the last 12 full calendar months),
            'by_year' or 'custom'.
        year (int): The year, for 'by_year'.
        start, end: First and last day, for 'custom'. Either may be None.

    Returns:
        tuple:
            - pd.DataFrame: The rows in the range (a copy).
            - pd.PeriodIndex: Every calendar month in the range.
    """
    lo = hi = None
    if method == "last12":
        this_month = pd.Timestamp.today().to_period("M")
        lo = (this_month - 12).start_time
        hi = (this_month - 1).end_time.normalize()
    elif method == "by_year" and year:
        lo = pd.Timestamp(int(year), 1, 1)
        hi = pd.Timestamp(int(year), 12, 31)
    elif method == "custom":
        lo = pd.to_datetime(start) if start else None
        hi = pd.to_datetime(end) if end else None

    dates = df["Date"]
    in_range = pd.Series(True, index=df.index)
    if lo is not None:
        in_range &= dates >= lo
    if hi is not None:
        in_range &= dates <= hi
    rows = df[in_range].copy()

    if rows.empty:
        return rows, pd.PeriodIndex([], freq="M")

    first = dates.min() if lo is None else max(lo, dates.min())
    last = dates.max() if hi is None else min(hi, dates.max())
    return rows, pd.period_range(first.to_period("M"), last.to_period("M"), freq="M")


def monthly_totals(rows, months, by=None):
    """
    Total spending per month, and per group if `by` is given. A month with
    no transactions counts as $0 instead of being left out.

    Args:
        rows (pd.DataFrame): Transactions with 'Date' and 'Amount' columns.
        months (pd.PeriodIndex): The months to report, from filter_period.
        by (str): Optional column to group by, e.g. 'Category'.

    Returns:
        pd.DataFrame: Columns 'Month' (the month's first day), `by` if given, and 'Amount'.
    """
    month = rows["Date"].dt.to_period("M").rename("Month")
    if by is None:
        totals = rows.groupby(month)["Amount"].sum().reindex(months, fill_value=0)
        totals.index.name = "Month"
        out = totals.reset_index()
    else:
        wide = rows.groupby([month, rows[by]])["Amount"].sum().unstack(fill_value=0)
        wide = wide.reindex(months, fill_value=0)
        wide.index.name = "Month"
        out = wide.reset_index().melt(id_vars="Month", var_name=by, value_name="Amount")
    out["Month"] = out["Month"].dt.to_timestamp()
    return out


def monthly_average(rows, months, by=None):
    """
    Average spending per month over `months`, counting months with no
    transactions as $0.

    Returns:
        float, or pd.Series indexed by group if `by` is given.
    """
    if len(months) == 0:
        return 0.0 if by is None else pd.Series(dtype=float)
    totals = monthly_totals(rows, months, by)
    if by is None:
        return float(totals["Amount"].mean())
    return totals.groupby(by)["Amount"].mean()
