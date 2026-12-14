"""
Recurring charges: subscriptions and bills that come back on a schedule,
found in your transactions, with what each costs a year and when its price
went up.

A merchant's charges are recurring when there are at least three, the days
between them keep to one rhythm (a week, two weeks, a month, two, three or
six months, or a year) and the amount holds steady, apart from a price
change or two. Two charges a year apart at the same price are too often a
coincidence, so a yearly charge shows up in its third year. A merchant
with other purchases too (a store you also shop at) is looked at once more
with only the charges of about the same amount, so a membership stands out
from the shopping.

A charge comes once in each step of its rhythm; one that's missed, or one
that comes a few days off, doesn't break the rhythm. A subscription is
active while its next charge isn't overdue by more than half a step, as of
your latest transaction.
"""
import datetime as dt
from dataclasses import dataclass

import pandas as pd

from core.overview import merchant_names

# name, typical days, fewest and most days between charges, charges a year
CADENCES = (
    ("Weekly", 7, 5, 9, 52),
    ("Every 2 weeks", 14, 12, 17, 26),
    ("Monthly", 30.44, 26, 35, 12),
    ("Every 2 months", 60.9, 54, 68, 6),
    ("Every 3 months", 91.3, 82, 100, 4),
    ("Every 6 months", 182.6, 168, 196, 2),
    ("Yearly", 365.25, 345, 385, 1),
)
MIN_CHARGES = 3          # charges needed to call a rhythm
ON_RHYTHM = 0.75         # share of the gaps that must be one step
SAME_PRICE = 0.02        # amounts this close (a fraction) are the same price
STEADY = 0.15            # amounts that vary this little around their middle are steady, like a phone bill
MAX_PRICES = 3           # more price changes than this isn't a subscription
SIMILAR_AMOUNT = 0.10    # charges this close are grouped when looking past a store's other purchases
STOPPED_SHOWN = 365      # days: stopped subscriptions are listed for this long after their last charge
RECENT_RISE = 365        # days: a price increase this recent is flagged


@dataclass
class Recurring:
    merchant: str
    category: str
    card: str
    cadence: str
    per_year: int
    charges: list                 # (date, amount), oldest first
    amount: float                 # the current price: the latest charge, or the middle of the latest few
    varies: bool                  # the amount changes from charge to charge, like a bill
    next_due: dt.date
    active: bool
    rise: tuple = None            # (old price, new price, date of the first charge at the new price)
    others: bool = False          # the merchant has other charges, at other amounts

    @property
    def yearly(self):
        return self.amount * self.per_year

    @property
    def last(self):
        return self.charges[-1][0]

    @property
    def first(self):
        return self.charges[0][0]


def _close(a, b, tolerance):
    return abs(a - b) <= max(0.05, tolerance * max(abs(a), abs(b)))


def _prices(amounts):
    """Runs of the same price, in order: [(price, how many charges)]."""
    runs = []
    for amount in amounts:
        if runs and _close(runs[-1][0], amount, SAME_PRICE):
            price, n = runs[-1]
            runs[-1] = (price, n + 1)
        else:
            runs.append((amount, 1))
    return runs


def _cadence(gaps):
    """The rhythm the gaps keep to, or None. A gap of two steps (a missed charge) still keeps it."""
    if len(gaps) == 0:
        return None
    middle = float(pd.Series(gaps).median())
    for cadence in CADENCES:
        _, days, low, high, _ = cadence
        if low <= middle <= high:
            on_step = sum(low <= g <= high for g in gaps)
            missed = sum(2 * low <= g <= 2 * high for g in gaps)
            if on_step >= ON_RHYTHM * len(gaps) and on_step + missed == len(gaps):
                return cadence
    return None


def _fixed(runs):
    """
    Whether the charges keep to a price, changing it now and then: every
    price but the first (an introductory one) and the latest (just changed)
    was charged at least twice.
    """
    return len(runs) - 1 <= MAX_PRICES and all(n >= 2 for _, n in runs[1:-1])


def _rise(runs, dates):
    """(old price, new price, first day at the new one) for the latest change, if it went up."""
    if len(runs) < 2:
        return None
    (old, old_n), (new, new_n) = runs[-2], runs[-1]
    if new <= old or (old_n < 2 and new_n < 2):
        return None
    return round(old, 2), round(new, 2), dates[-new_n]


def detect(charges, data_end):
    """
    Whether one run of charges recurs.

    Args:
        charges (pd.DataFrame): One merchant's charges, oldest first: Date and Amount.
        data_end (dt.date): Your latest transaction.

    Returns:
        dict or None: cadence, per_year, amount, varies, next_due, active, rise.
    """
    if len(charges) < MIN_CHARGES:
        return None
    dates = [d.date() for d in charges["Date"]]
    amounts = [float(a) for a in charges["Amount"]]
    cadence = _cadence([(b - a).days for a, b in zip(dates, dates[1:])])
    if cadence is None:
        return None
    name, days, _, _, per_year = cadence
    runs = _prices(amounts)
    fixed = _fixed(runs)
    middle = float(pd.Series(amounts[-6:]).median())
    if not fixed and not all(_close(a, middle, STEADY) for a in amounts[-6:]):
        return None  # an amount that keeps changing: shopping, not a subscription

    return {
        "cadence": name, "per_year": per_year, "amount": round(runs[-1][0] if fixed else middle, 2),
        "varies": not fixed, "next_due": dates[-1] + dt.timedelta(days=round(days)),
        "active": (data_end - dates[-1]).days <= days * 1.5 + 3,
        "rise": _rise(runs, dates) if fixed else None,
    }


def _amount_groups(charges):
    """A merchant's charges in groups of about the same amount, each oldest first."""
    ordered = charges.sort_values("Amount")
    groups, current, previous = [], [], None
    for index, amount in ordered["Amount"].items():
        if previous is not None and not _close(previous, amount, SIMILAR_AMOUNT):
            groups.append(current)
            current = []
        current.append(index)
        previous = amount
    groups.append(current)
    return [charges.loc[g].sort_values("Date") for g in groups if len(g) >= MIN_CHARGES]


def find(rows, data_end=None):
    """
    The recurring charges in your transactions.

    Args:
        rows (pd.DataFrame): Transactions, from repo.load_transactions().
        data_end: Your latest transaction's date; the latest in `rows` when None.

    Returns:
        list[Recurring]: Active ones first, then by what they cost a year.
    """
    charges = rows[rows["Amount"] > 0]
    if charges.empty:
        return []
    data_end = pd.Timestamp(data_end if data_end is not None else rows["Date"].max()).date()
    charges = charges.assign(Name=merchant_names(charges)).sort_values(["Date", "id"])

    found = []
    for name, group in charges.groupby("Name", sort=False):
        if len(group) < MIN_CHARGES:
            continue
        result = detect(group, data_end)
        runs = [(group, result)] if result else [(g, detect(g, data_end)) for g in _amount_groups(group)]
        for part, result in runs:
            if result is None:
                continue
            if not result["active"] and (data_end - part["Date"].iloc[-1].date()).days > STOPPED_SHOWN:
                continue
            found.append(Recurring(
                merchant=name,
                category=part["Category"].value_counts().index[0],
                card=part["Card"].iloc[-1],
                charges=[(d.date(), float(a)) for d, a in zip(part["Date"], part["Amount"])],
                others=len(part) < len(group),
                **{k: result[k] for k in ("cadence", "per_year", "amount", "varies", "next_due", "active", "rise")},
            ))
    return sorted(found, key=lambda r: (not r.active, -r.yearly, r.merchant))


def recent_rise(item, data_end):
    """Whether the item's price went up within RECENT_RISE days of your latest transaction."""
    return item.rise is not None and (pd.Timestamp(data_end).date() - item.rise[2]).days <= RECENT_RISE
