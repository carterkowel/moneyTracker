"""
The numbers on the Overview page, worked out from a slice of transactions.
Kept apart from the page so they can be checked without Dash.

Averages count every month in the period, $0 months included, but leave out
months that aren't complete: the current month, and the month your data stops
in, unless it stops in that month's last week (a statement not imported yet
would otherwise look like a cheap month).

The headline compares everyday spending: everything but the categories set
aside in config/habits.json (travel), which come in big, planned lumps. It
compares a month with your typical month, the median of the complete months,
so one unusual month can't move it much.
"""
import json
import os
from dataclasses import dataclass, field

import pandas as pd

from config import settings
from core.periods import monthly_totals
from core.plot_theme import series_order

ALL = "all"
NEEDS, WANTS = "Needs", "Wants"
TOP_MERCHANTS = 8
NECESSITY_RANK = {NEEDS: 0, WANTS: 1}
LAST_WEEK = 7  # data that reaches this many days from a month's end counts as covering the month
HABITS_FILE = os.path.join(settings.CONFIG_DIR, "habits.json")
TREND_MONTHS = 12


def load_habits():
    """config/habits.json: {'pairs': [...], 'set_aside': [...]}, and its other parts (trips, eating_out)."""
    try:
        with open(HABITS_FILE, encoding="utf-8") as f:
            config = json.load(f)
    except FileNotFoundError:
        config = {}
    return {**config, "pairs": config.get("pairs", []), "set_aside": config.get("set_aside", [])}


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


def _change(value, reference):
    return (value - reference) / reference if reference > 0 else None


@dataclass
class Headline:
    """The figures across the top of the page."""
    month: pd.Period          # the month the first figure is about: the latest complete one
    month_total: float        # everything, set-aside categories included
    month_over: bool          # False when no month in the period is complete, so `month` is still filling up
    average: float            # per month, over `average_months`, everything included
    average_months: pd.PeriodIndex
    change: float             # month_total against the average, as a fraction; None with no average
    needs: float              # over the whole period
    wants: float
    unsorted: float           # spending that is neither yet (uncategorized, or a category with no need/want)
    everyday: float = 0.0     # month_total less the set-aside categories
    typical: float = 0.0      # the median everyday month over `average_months`
    typical_change: float = None  # everyday against typical, as a fraction; None with no typical month
    set_aside: list = field(default_factory=list)  # the set-aside categories this period has spending in
    set_aside_month: float = 0.0    # their total in `month`
    set_aside_average: float = 0.0  # their average month


def headline(rows, months, today=None, data_end=None, set_aside=()):
    """
    Args:
        rows (pd.DataFrame): The transactions in the period, already narrowed.
        months (pd.PeriodIndex): Every month in the period, from filter_period.
        today: For tests; the real today when None.
        data_end: The date of your latest transaction, in all your data.
        set_aside: Categories left out of everyday spending, such as Travel.
            Only when there's other spending: with Travel picked in the
            filters, Travel is what's compared.
    """
    done = ended(months, today, data_end)
    basis = done if len(done) else months
    totals = by_month(rows, months)
    month = basis[-1]
    average = sum(totals[m] for m in basis) / len(basis)

    lumps = rows["Category"].isin(list(set_aside))
    if lumps.all() or not lumps.any():
        lumps = pd.Series(False, index=rows.index)
    daily = by_month(rows[~lumps], months)
    typical = float(pd.Series([daily[m] for m in basis]).median())
    lumped = by_month(rows[lumps], months)

    per_necessity = rows.groupby("Necessity")["Amount"].sum()
    needs = float(per_necessity.get(NEEDS, 0.0))
    wants = float(per_necessity.get(WANTS, 0.0))
    return Headline(
        month=month, month_total=float(totals[month]), month_over=len(done) > 0,
        average=float(average), average_months=basis, change=_change(totals[month], average),
        needs=needs, wants=wants, unsorted=float(per_necessity.sum()) - needs - wants,
        everyday=float(daily[month]), typical=typical, typical_change=_change(daily[month], typical),
        set_aside=[c for c in set_aside if c in set(rows.loc[lumps, "Category"])],
        set_aside_month=float(lumped[month]),
        set_aside_average=float(sum(lumped[m] for m in basis) / len(basis)),
    )


@dataclass
class Habit:
    """One pair of categories: the one you'd like to grow, and the one you'd like to shrink."""
    name: str
    good_label: str
    bad_label: str
    good_category: str
    bad_category: str
    good: float               # in the headline month
    bad: float
    typical_good: float       # median months over the comparison months
    typical_bad: float
    typical_share: float      # the bad one's share of both, over the comparison months; None with nothing in them
    trend: list               # (month, good, bad) for up to TREND_MONTHS months, ending with the headline month

    @property
    def share(self):
        """The bad one's share of both in the headline month, or None when both are $0."""
        whole = self.good + self.bad
        return self.bad / whole if whole > 0 else None


def habits(rows, months, month, basis, pairs, category_names):
    """
    The habits panel's figures, for each pair whose two categories you have.

    Args:
        rows (pd.DataFrame): The transactions in the period, on the cards
            picked, in every category.
        months (pd.PeriodIndex): Every month in the period.
        month (pd.Period): The headline month.
        basis (pd.PeriodIndex): The complete months, to compare with.
        pairs (list[dict]): From config/habits.json.
        category_names: Your categories.
    """
    have = {name.lower(): name for name in category_names}
    out = []
    for pair in pairs:
        good, bad = have.get(pair["good"].lower()), have.get(pair["bad"].lower())
        if good is None or bad is None:
            continue
        g = by_month(rows[rows["Category"] == good], months)
        b = by_month(rows[rows["Category"] == bad], months)
        g_basis, b_basis = sum(g[m] for m in basis), sum(b[m] for m in basis)
        shown = [m for m in months if m <= month][-TREND_MONTHS:]
        if not any(g[m] or b[m] for m in shown):
            continue  # nothing in either: nothing to say
        out.append(Habit(
            name=pair["name"], good_label=pair.get("good_label", good), bad_label=pair.get("bad_label", bad),
            good_category=good, bad_category=bad,
            good=float(g[month]), bad=float(b[month]),
            typical_good=float(pd.Series([g[m] for m in basis]).median()),
            typical_bad=float(pd.Series([b[m] for m in basis]).median()),
            typical_share=b_basis / (g_basis + b_basis) if g_basis + b_basis > 0 else None,
            trend=[(m, float(g[m]), float(b[m])) for m in shown],
        ))
    return out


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
        pd.DataFrame: Columns merchant, purchases (how many charges; the parts
        of a split one count once), total and category (the one most of its
        transactions have), biggest total first.
    """
    columns = ["merchant", "purchases", "total", "category"]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    frame = pd.DataFrame({
        "merchant": merchant_names(rows),
        "charge": ((rows["Amount"] > 0) & ~(rows["id"].duplicated() if "id" in rows else False)).astype("int64"),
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
