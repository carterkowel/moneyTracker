"""
What-if planner: small changes to a typical month, priced from your own
spending.

Each figure is the middle (median) of your complete months in the past
year: how many times you eat out and what a visit costs, how many rides
you take and what one costs, and what transit costs. Spending on a trip's
days counts as travel (core/trips.py), so a holiday's meals and rides don't
make the everyday ones look bigger. Subscriptions are the recurring charges
still coming (core/recurring.py) in categories that are wants, at their
current price: a phone bill or a transit pass isn't one to cancel.

The settings are config/habits.json's what_if part: the categories counted
and what a transit fare costs.
"""
import math
from dataclasses import asdict, dataclass, field

import pandas as pd

from core import merchant, recurring
from core.overview import WANTS, ended, load_habits

MONTHS = 12
DEFAULT = {"eating_out": "Restaurants", "rides": "Rides", "transit": "Transit", "transit_fare": 3.20}


def load_config():
    return {**DEFAULT, **load_habits().get("what_if", {})}


@dataclass
class Habit:
    """A kind of purchase in a typical month."""
    category: str
    count: float        # purchases a month
    each: float         # what one costs
    total: float        # spent a month, refunds taken off


@dataclass
class Basis:
    """What a typical month looks like, for the planner."""
    months: list                     # "YYYY-MM", the complete months it comes from
    eating: Habit = None
    rides: Habit = None
    transit: float = None            # spent on transit a month; None without the category
    fare: float = DEFAULT["transit_fare"]
    subscriptions: list = field(default_factory=list)  # {"id", "name", "monthly"}, priciest first

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = dict(data or {})
        for key in ("eating", "rides"):
            data[key] = Habit(**data[key]) if data.get(key) else None
        return cls(**data)


def _spelled(names, wanted):
    return next((n for n in names if n.lower() == (wanted or "").lower()), None)


def _habit(rows, category, months):
    if category is None:
        return None
    part = rows[rows["Category"] == category]
    period = part["Date"].dt.to_period("M")
    charges = part[part["Amount"] > 0]
    counts = charges.groupby(charges["Date"].dt.to_period("M"))["Amount"].agg(["size", "sum"]).reindex(months)
    totals = part.groupby(period)["Amount"].sum().reindex(months, fill_value=0.0)
    counts = counts.fillna(0.0)
    used = counts[counts["size"] > 0]
    each = float((used["sum"] / used["size"]).median()) if len(used) else 0.0
    return Habit(category=category, count=float(counts["size"].median()), each=round(each, 2),
                 total=round(float(totals.median()), 2))


def basis(rows, raw, categories, config=None, today=None):
    """
    Args:
        rows (pd.DataFrame): Your spending (repo.load_transactions(spending=True)), trips applied.
        raw (pd.DataFrame): All your transactions (repo.load_transactions()), for subscriptions.
        categories (pd.DataFrame): From repo.categories(): name and necessity.

    Returns:
        Basis, or None without a complete month of data.
    """
    config = config or load_config()
    if rows.empty:
        return None
    data_end = rows["Date"].max()
    last = data_end.to_period("M")
    span = pd.period_range(max(last - (MONTHS - 1), rows["Date"].min().to_period("M")), last, freq="M")
    months = ended(span, today=today, data_end=data_end)
    if not len(months):
        return None

    names = list(categories["name"])
    wants = set(categories.loc[categories["necessity"] == WANTS, "name"])
    transit = _spelled(names, config["transit"])
    subscriptions = [
        {"id": f"s{i}", "name": merchant.display(r.merchant), "monthly": round(r.yearly / 12, 2)}
        for i, r in enumerate(item for item in recurring.find(raw) if item.active and item.category in wants)
    ]
    return Basis(
        months=[str(m) for m in months],
        eating=_habit(rows, _spelled(names, config["eating_out"]), months),
        rides=_habit(rows, _spelled(names, config["rides"]), months),
        transit=_habit(rows, transit, months).total if transit else None,
        fare=float(config["transit_fare"]),
        subscriptions=sorted(subscriptions, key=lambda s: (-s["monthly"], s["name"])),
    )


@dataclass
class Plan:
    eating: float = 0.0          # saved a year
    rides: float = 0.0
    subscriptions: float = 0.0
    eating_now: float = None     # a typical month's eating out, now and with the change
    eating_new: float = None
    share_now: float = None      # rides' share of getting around, now and with the change
    share_new: float = None
    goal_months: int = None      # months of these savings to reach the goal

    @property
    def total(self):
        return self.eating + self.rides + self.subscriptions

    @property
    def monthly(self):
        return self.total / 12


def _share(rides, transit):
    whole = rides + transit
    return rides / whole if whole > 0 else None


def plan(b, fewer_meals=0, swapped_rides=0, cancelled=(), goal=None):
    """
    What the changes save a year, and what they do to the habits behind them.

    Args:
        b (Basis): The typical month.
        fewer_meals (int): Times a month you'd eat out less.
        swapped_rides (int): Rides a month you'd take transit for instead.
        cancelled: The ids of the subscriptions you'd cancel.
        goal (float): Dollars you're saving toward, if any.
    """
    p = Plan()
    if b.eating is not None:
        meals = min(max(fewer_meals or 0, 0), b.eating.count)
        p.eating = meals * b.eating.each * 12
        p.eating_now = b.eating.total
        p.eating_new = max(b.eating.total - meals * b.eating.each, 0.0)
    if b.rides is not None:
        rides = min(max(swapped_rides or 0, 0), b.rides.count)
        p.rides = rides * max(b.rides.each - b.fare, 0.0) * 12
        if b.transit is not None:
            p.share_now = _share(b.rides.total, b.transit)
            p.share_new = _share(max(b.rides.total - rides * b.rides.each, 0.0), b.transit + rides * b.fare)
    chosen = set(cancelled or ())
    p.subscriptions = sum(s["monthly"] for s in b.subscriptions if s["id"] in chosen) * 12
    if goal and goal > 0 and p.total > 0:
        p.goal_months = math.ceil(goal / p.monthly - 1e-9)
    return p
