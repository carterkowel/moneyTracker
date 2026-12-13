"""
The numbers on the Overview page, worked out from a slice of transactions.
Kept apart from the page so they can be checked without Dash.

Averages count every month in the period, $0 months included, but leave out
months that aren't complete: the current month, and the month your data stops
in, unless it stops in that month's last week (a statement not imported yet
would otherwise look like a cheap month).
"""
from dataclasses import dataclass

import pandas as pd

from core.periods import monthly_totals
from core.plot_theme import series_order

ALL = "all"
NEEDS, WANTS = "Needs", "Wants"
TOP_MERCHANTS = 8
NECESSITY_RANK = {NEEDS: 0, WANTS: 1}
LAST_WEEK = 7  # data that reaches this many days from a month's end counts as covering the month


def narrow(df, card=ALL, category=ALL):
    """
    The transactions on one card and in one category. `category` may also be
    'Needs' or 'Wants'. ALL or None keeps everything.
    """
    if card not in (None, ALL):
        df = df[df["Card"] == card]
    if category in (NEEDS, WANTS):
        df = df[df["Necessity"] == category]
    elif category not in (None, ALL):
        df = df[df["Category"] == category]
    return df


def unfinished(months, today=None, data_end=None):
    """
    The months in `months` that aren't complete: from the current month on, and
    the month of `data_end` (your latest transaction) unless it falls in that
    month's last week.

    Returns:
        list[pd.Period]
    """
    this_month = pd.Timestamp(today if today is not None else pd.Timestamp.today()).to_period("M")
    open_months = {m for m in months if m >= this_month}
    if data_end is not None and not pd.isna(data_end):
        end = pd.Timestamp(data_end)
        last_day = end.to_period("M").end_time.normalize()
        if end <= last_day - pd.Timedelta(days=LAST_WEEK):
            open_months.add(end.to_period("M"))
    return [m for m in months if m in open_months]


def ended(months, today=None, data_end=None):
    """The months in `months` that are complete."""
    open_months = unfinished(months, today, data_end)
    return months[~months.isin(open_months)]


def by_month(rows, months):
    """{pd.Period: total spent} for every month in `months`, $0 months included."""
    totals = monthly_totals(rows, months)
    return dict(zip(totals["Month"].dt.to_period("M"), totals["Amount"]))


@dataclass
class Headline:
    """The figures across the top of the page."""
    month: pd.Period          # the month the first figure is about: the latest complete one
    month_total: float
    month_over: bool          # False when no month in the period is complete, so `month` is still filling up
    average: float            # per month, over `average_months`
    average_months: pd.PeriodIndex
    change: float             # month_total against the average, as a fraction; None with no average
    needs: float              # over the whole period
    wants: float
    unsorted: float           # spending that is neither yet (uncategorized, or a category with no need/want)


def headline(rows, months, today=None, data_end=None):
    """
    Args:
        rows (pd.DataFrame): The transactions in the period, already narrowed.
        months (pd.PeriodIndex): Every month in the period, from filter_period.
        today: For tests; the real today when None.
        data_end: The date of your latest transaction, in all your data.
    """
    done = ended(months, today, data_end)
    basis = done if len(done) else months
    totals = by_month(rows, months)
    month = basis[-1]
    average = sum(totals[m] for m in basis) / len(basis)
    change = (totals[month] - average) / average if average > 0 else None

    per_necessity = rows.groupby("Necessity")["Amount"].sum()
    needs = float(per_necessity.get(NEEDS, 0.0))
    wants = float(per_necessity.get(WANTS, 0.0))
    return Headline(
        month=month, month_total=float(totals[month]), month_over=len(done) > 0,
        average=float(average), average_months=basis, change=change,
        needs=needs, wants=wants, unsorted=float(per_necessity.sum()) - needs - wants,
    )


def stack_order(group, values, categories):
    """
    The order to stack, list and color series in. Categories go needs first,
    so needs sit at the bottom of each column and wants on top; within each,
    the order set in Settings. Cards and needs/wants keep their fixed order.

    Args:
        group (str): 'Category', 'Necessity' or 'Card'.
        values: The series in the chart.
        categories (pd.DataFrame): From repo.categories(): name and necessity, in display order.
    """
    names = []
    if group == "Category":
        ranked = sorted(zip(categories["name"], categories["necessity"]),
                        key=lambda pair: NECESSITY_RANK.get(pair[1], len(NECESSITY_RANK)))
        names = [name for name, _ in ranked]
    return series_order(group, values, names)


def group_table(rows, months, group, month, basis, order):
    """
    One row per series: its average per month, its total in `month`, and the
    change between them. In `order`, leaving out series with nothing in the period.

    Returns:
        pd.DataFrame: Columns name, average, month and change (a fraction, or None
        when the average is $0).
    """
    totals = monthly_totals(rows, months, by=group)
    period = totals["Month"].dt.to_period("M")
    averages = totals[period.isin(basis)].groupby(group)["Amount"].mean()
    in_month = totals[period == month].set_index(group)["Amount"]

    table = pd.DataFrame({"name": [v for v in order if v in averages.index]})
    table["average"] = table["name"].map(averages).astype("float64")
    table["month"] = table["name"].map(in_month).fillna(0.0).astype("float64")
    table["change"] = pd.Series(  # objects, so a missing change stays None rather than NaN
        [(m - a) / a if a > 0 else None for m, a in zip(table["month"], table["average"])], dtype="object")
    return table


def merchant_names(rows):
    """Each transaction's cleaned merchant name, or its description when there is none."""
    names = rows["Merchant"].astype("object").where(rows["Merchant"].notna() & (rows["Merchant"] != ""))
    return names.fillna(rows["Description"])


def top_merchants(rows, n=TOP_MERCHANTS):
    """
    Where the most money went.

    Returns:
        pd.DataFrame: Columns merchant, purchases (how many charges), total and
        category (the one most of its transactions have), biggest total first.
    """
    columns = ["merchant", "purchases", "total", "category"]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    frame = pd.DataFrame({
        "merchant": merchant_names(rows),
        "charge": (rows["Amount"] > 0).astype("int64"),
        "total": rows["Amount"],
        "category": rows["Category"],
    })
    grouped = frame.groupby("merchant")
    out = pd.DataFrame({
        "purchases": grouped["charge"].sum(),
        "total": grouped["total"].sum(),
        "category": grouped["category"].agg(lambda s: s.value_counts().index[0]),
    }).reset_index()
    out = out[out["total"] > 0]
    return out.sort_values(["total", "merchant"], ascending=[False, True]).head(n)[columns].reset_index(drop=True)
