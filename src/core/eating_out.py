"""
The Overview's eating-out panel: what's behind a month's eating out. How
often you went, what a visit cost, how much went on big meals, weekends and
delivery, and how many places were new, each against your typical month.

What counts is set in config/habits.json ("eating_out"). Meals on trips
count as travel (core/trips.py), so they're left out here as everywhere.
"""
from dataclasses import dataclass, field

import pandas as pd

from core import merchant
from core.overview import load_habits, merchant_names
from core.trips import MOVED_FROM

DEFAULT = {"category": "Restaurants", "big_meal": 40, "delivery": []}
WEEKEND = (5, 6)  # Saturday, Sunday
FAVOURITES = 3
REGULAR = 2       # visits in the month for a place to count among your most visited


def load_config():
    return {**DEFAULT, **load_habits().get("eating_out", {})}


def _is_delivery(names, delivery):
    """Which merchant names are delivery apps: equal to a listed name, or starting with one that ends in *."""
    exact = {merchant.key(d) for d in delivery if not d.endswith("*")}
    prefixes = tuple(merchant.key(d[:-1]) for d in delivery if d.endswith("*") and d[:-1].strip())
    keys = names.astype("object").map(merchant.key)
    if keys.empty or not prefixes:
        return keys.isin(exact)
    return keys.isin(exact) | keys.str.startswith(prefixes)


@dataclass
class Month:
    """One month's eating out. Shares are fractions of what was spent, None with nothing spent."""
    spent: float = 0.0          # refunds taken off
    visits: int = 0             # charges
    average: float = None       # per visit
    big: int = 0                # visits over the big-meal amount
    big_share: float = None
    weekend_share: float = None
    delivery: float = 0.0
    delivery_orders: int = 0
    new_places: int = 0         # places you'd never eaten at before


@dataclass
class EatingOut:
    category: str
    month: pd.Period
    big_meal: float
    now: Month
    typical: Month               # each figure's middle value over the comparison months
    favourites: list = field(default_factory=list)   # (name, visits, total), most visits first, 2 or more
    new_names: list = field(default_factory=list)    # this month's new places
    trip_meals: int = 0          # this month's meals on trips, left out
    trip_total: float = 0.0


def _month(rows, firsts, big_meal):
    charges = rows[rows["Amount"] > 0]
    paid = float(charges["Amount"].sum())
    big = charges[charges["Amount"] > big_meal]
    weekend = charges[charges["Date"].dt.weekday.isin(WEEKEND)]
    delivery = charges[charges["Delivery"]]

    def share(part):
        return float(part["Amount"].sum()) / paid if paid > 0 else None

    return Month(
        spent=float(rows["Amount"].sum()), visits=len(charges),
        average=paid / len(charges) if len(charges) else None,
        big=len(big), big_share=share(big), weekend_share=share(weekend),
        delivery=float(delivery["Amount"].sum()), delivery_orders=len(delivery),
        new_places=int(firsts.isin(charges["Name"]).sum()),
    )


def _middle(values):
    values = [v for v in values if v is not None]
    return float(pd.Series(values).median()) if values else None


def summary(rows, history, month, basis, category_names, config=None):
    """
    Args:
        rows (pd.DataFrame): The period's transactions on the cards picked, in
            every category, with trips applied.
        history (pd.DataFrame): All your transactions, with trips applied, to
            tell which places are new.
        month (pd.Period): The headline month.
        basis (pd.PeriodIndex): The complete months, for the typical month.
        category_names: Your categories.

    Returns:
        EatingOut, or None when the eating-out category isn't one of yours.
    """
    config = config or load_config()
    have = {name.lower(): name for name in category_names}
    category = have.get(config["category"].lower())
    if category is None:
        return None

    def meals(df):
        df = df[df["Category"] == category]
        return df.assign(Name=merchant_names(df), Month=df["Date"].dt.to_period("M"),
                         Delivery=_is_delivery(merchant_names(df), config["delivery"]))

    eating, past = meals(rows), meals(history)
    first_seen = past[past["Amount"] > 0].groupby("Name")["Month"].min()
    per_month = {m: _month(eating[eating["Month"] == m], first_seen[first_seen == m].index.to_series(),
                           config["big_meal"])
                 for m in {month, *basis}}

    typical = Month(**{name: _middle([getattr(per_month[m], name) for m in basis])
                       for name in Month.__dataclass_fields__})
    now = eating[(eating["Month"] == month) & (eating["Amount"] > 0)]
    visits = now.groupby("Name").agg(visits=("Amount", "size"), total=("Amount", "sum"))
    visits = visits[visits["visits"] >= REGULAR].sort_values(["visits", "total"], ascending=False).head(FAVOURITES)
    new = first_seen[first_seen == month].index
    moved = rows[MOVED_FROM] if MOVED_FROM in rows else pd.Series(None, index=rows.index, dtype="object")
    trips = rows[(rows["Date"].dt.to_period("M") == month) & (moved == category)]
    return EatingOut(
        category=category, month=month, big_meal=float(config["big_meal"]), now=per_month[month], typical=typical,
        favourites=[(name, int(r.visits), float(r.total)) for name, r in visits.iterrows()],
        new_names=sorted(new, key=lambda n: -now.loc[now["Name"] == n, "Amount"].sum())[:FAVOURITES],
        trip_meals=int((trips["Amount"] > 0).sum()), trip_total=float(trips["Amount"].sum()),
    )
