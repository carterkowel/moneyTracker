"""
Month in review: one finished month on a page, against your typical month,
with what's worth a look in it and a note you leave for the next month.

The typical month is the middle (median) of the complete months before the
one reviewed, as many as the eating-out score uses (typical_months in
config/spending_score.json) and from your first month of data, with a month
that had none counted as $0. That's how the score works out its typical month
(core/score.py), so the score and the table agree, and a month isn't compared
with itself. Your first month has nothing to compare with. The set-aside
categories (travel, config/habits.json) are left out of everyday spending,
and spending on a trip's days counts as travel (core/trips.py).
"""
from dataclasses import dataclass, field

import pandas as pd

from core import recurring, score
from core.overview import WANTS, ended, merchant_names

NOTE_PREFIX = "review_note:"  # + "YYYY-MM": the setting with the note you left for that month
NAMED = 6                    # categories the comparison names; the rest are "everything else"
NEW_PLACES = 6                # new places named
REFUND_LOOKBACK_DAYS = 120    # how far back a refund's purchase is looked for
NOTE_MAX = 500                # characters
EVERYTHING_ELSE = "Everything else"
CADENCE_WORDS = {
    "Weekly": "a week", "Every 2 weeks": "every 2 weeks", "Monthly": "a month", "Every 2 months": "every 2 months",
    "Every 3 months": "every 3 months", "Every 6 months": "every 6 months", "Yearly": "a year",
}


def note_key(month):
    """The setting that holds the note for `month` (a pd.Period or 'YYYY-MM')."""
    return f"{NOTE_PREFIX}{pd.Period(month, freq='M')}"


def months(dates, today=None):
    """The months there's a review for: the complete ones, from your first month of data, oldest first."""
    dates = dates.dropna()
    if dates.empty:
        return pd.PeriodIndex([], freq="M")
    span = pd.period_range(dates.min().to_period("M"), dates.max().to_period("M"), freq="M")
    return ended(span, today=today, data_end=dates.max())


def pick(requested, available):
    """The month asked for ('YYYY-MM') when it has a review, otherwise the latest that does; None with none."""
    if len(available) == 0:
        return None
    try:
        month = pd.Period(requested, freq="M") if requested else None
    except (TypeError, ValueError):
        month = None
    return month if month is not None and month is not pd.NaT and month in available else available[-1]


def basis(month, first, count=None):
    """
    The months the typical month comes from: the `count` before `month`, from
    `first` on, so none for your first month. `count` is the eating-out
    score's typical_months unless given.
    """
    if count is None:
        count = score.load_config()["typical_months"]
    return pd.period_range(max(month - count, first), month - 1, freq="M")


def everyday(rows, set_aside):
    """
    The rows that are everyday spending: without the set-aside categories,
    unless that's all there is (as on the Overview's headline).
    """
    lumps = rows["Category"].isin(list(set_aside))
    if lumps.all() or not lumps.any():
        return rows
    return rows[~lumps]


# ---------- Compared with your typical month ----------

@dataclass
class Line:
    name: str                 # the category, or EVERYTHING_ELSE
    label: str                # as the table shows it, e.g. "Eating out"
    month: float
    typical: float            # None with no months before to compare with
    judged: bool = False      # a want, where less is better: its change is colored
    categories: list = field(default_factory=list)  # the categories in it

    @property
    def change(self):
        """Against the typical month, as a fraction; None without one, or when it has none."""
        return (self.month - self.typical) / self.typical if self.typical is not None and self.typical > 0 else None


def _median(values):
    """The middle of `values`; None with none."""
    return float(pd.Series(values, dtype="float64").median()) if len(values) else None


def compare(rows, month, before, categories, pairs=()):
    """
    Everyday spending in `month` against the typical month, by category.

    Args:
        rows (pd.DataFrame): Everyday spending in `month` and `before`, trips applied.
        month (pd.Period): The month reviewed.
        before (pd.PeriodIndex): The months the typical month comes from,
            from basis(). With none, as for your first month, there's no
            typical month: each line's typical is None.
        categories (pd.DataFrame): From repo.categories(): name and necessity.
        pairs (list[dict]): config/habits.json's pairs. Their categories come
            first, by their labels ("Eating out"); then the biggest others.

    Returns:
        tuple: (list of Line, the total as a Line)
    """
    period = rows["Date"].dt.to_period("M")
    columns = pd.PeriodIndex([*before, month], freq="M")
    table = rows.groupby([rows["Category"], period])["Amount"].sum().unstack(fill_value=0.0)
    table = table.reindex(columns=columns, fill_value=0.0)
    table = table[(table != 0).any(axis=1)]
    wants = set(categories.loc[categories["necessity"] == WANTS, "name"])

    def typical(values):
        return _median([values[m] for m in before])

    def line(names, label):
        values = table.loc[names].sum(axis=0)
        return Line(name=names[0] if len(names) == 1 else EVERYTHING_ELSE, label=label,
                    month=float(values[month]), typical=typical(values),
                    judged=len(names) == 1 and names[0] in wants, categories=list(names))

    present = set(table.index)
    first, labels = [], {}
    for pair in pairs:
        for key in ("bad", "good"):
            name = next((c for c in present if c.lower() == pair[key].lower()), None)
            if name is not None and name not in first:
                first.append(name)
                labels[name] = pair.get(f"{key}_label", name)

    others = sorted(present - set(first), key=lambda c: (-(typical(table.loc[c]) or 0.0), -table.at[c, month], c))
    room = max(NAMED - len(first), 0)
    named, rest = others[:room], others[room:]
    if len(rest) == 1:  # one left over reads better under its own name
        named, rest = named + rest, []
    lines = [line([name], labels.get(name, name)) for name in first + named]
    if rest:
        lines.append(line(rest, EVERYTHING_ELSE))
    totals = table.sum(axis=0) if len(table) else pd.Series(0.0, index=columns)
    total = Line(name="Total", label="Everyday total", month=float(totals[month]), typical=typical(totals),
                 categories=list(table.index))
    return lines, total


# ---------- Worth a look ----------

@dataclass
class Refund:
    name: str
    amount: float             # negative
    date: pd.Timestamp
    purchase_date: pd.Timestamp = None  # the purchase it seems to be for, if one matches


@dataclass
class Look:
    rises: list = field(default_factory=list)       # recurring.Recurring whose price went up in the month
    new_places: list = field(default_factory=list)  # (name, spent), the most spent first
    new_count: int = 0
    biggest: dict = None                            # date, name, amount, category
    refunds: list = field(default_factory=list)     # Refund, biggest first
    note: str = ""                                  # the note you left for this month

    def __bool__(self):
        return bool(self.rises or self.new_places or self.biggest or self.refunds or self.note)


def _purchase_for(refund, charges):
    """The latest purchase at the same place for the same amount, before the refund."""
    since = refund.Date - pd.Timedelta(days=REFUND_LOOKBACK_DAYS)
    match = charges[(charges["Name"] == refund.Name) & ((charges["Amount"] + refund.Amount).abs() < 0.005)
                    & (charges["Date"] <= refund.Date) & (charges["Date"] >= since)]
    return match["Date"].max() if len(match) else None


def worth_a_look(rows, month, note="", found=None, set_aside=()):
    """
    What stood out in the month.

    Args:
        rows (pd.DataFrame): All your transactions, from repo.load_transactions().
        month (pd.Period): The month reviewed.
        note (str): The note you left for this month.
        found (list): recurring.find(rows), if you have it already.
        set_aside: Categories, such as Travel, whose new names aren't new
            places: a flight or a hotel booking.
    """
    rows = rows.assign(Name=merchant_names(rows))
    in_month = rows[rows["Date"].dt.to_period("M") == month]
    charges = rows[rows["Amount"] > 0]
    places = in_month[(in_month["Amount"] > 0) & ~in_month["Category"].isin(list(set_aside))]
    look = Look(note=(note or "").strip())

    found = recurring.find(rows) if found is None else found
    look.rises = [r for r in found if r.rise is not None and pd.Period(r.rise[2], freq="M") == month]

    if month > rows["Date"].min().to_period("M"):  # in your first month, everywhere is new
        first_seen = charges.groupby("Name")["Date"].min().dt.to_period("M")
        new = set(first_seen[first_seen == month].index) & set(places["Name"])
        spent = places.groupby("Name")["Amount"].sum()
        ranked = sorted(new, key=lambda n: (-float(spent.get(n, 0.0)), n))
        look.new_places = [(n, float(spent.get(n, 0.0))) for n in ranked[:NEW_PLACES]]
        look.new_count = len(new)

    bought = in_month[in_month["Amount"] > 0]
    if len(bought):
        top = bought.sort_values(["Amount", "Date"], ascending=[False, True]).iloc[0]
        look.biggest = {"date": top["Date"], "name": top["Name"], "amount": float(top["Amount"]),
                        "category": top["Category"]}

    credits = in_month[in_month["Amount"] < 0].sort_values(["Amount", "Date"])
    look.refunds = [Refund(name=r.Name, amount=float(r.Amount), date=r.Date, purchase_date=_purchase_for(r, charges))
                    for r in credits.itertuples(index=False)]
    return look


def rise_text(item):
    """'$11.99 → $12.99 a month' for a recurring charge whose price went up."""
    old, new, _ = item.rise
    return f"${old:,.2f} → ${new:,.2f} {CADENCE_WORDS.get(item.cadence, item.cadence.lower())}"


def trips_in(trips, month):
    """(name, first day, last day) of the trips with days in `month`, earliest first."""
    if trips is None or trips.empty:
        return []
    start, end = month.start_time, month.end_time.normalize()
    out = []
    for trip in trips.itertuples(index=False):
        first, last = pd.Timestamp(trip.first_day), pd.Timestamp(trip.last_day)
        if first <= end and last >= start:
            out.append((trip.name, first, last))
    return sorted(out, key=lambda t: t[1])


def card_reach(rows, month):
    """
    {card: its latest transaction} for the cards used in `month` or the two
    months before, to say whether each one's data covers the month.
    """
    period = rows["Date"].dt.to_period("M")
    recent = rows[(period <= month) & (period >= month - 2)]
    latest = rows.groupby("Card")["Date"].max()
    return {card: latest[card] for card in recent["Card"].dropna().unique()}
