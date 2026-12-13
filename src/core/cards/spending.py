"""
Your spending, sorted into the kinds cards reward and totalled per month,
overall and per card. Also what-if spending: amounts per year you type in,
spread over the months like your real spending.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core import merchant
from .catalog import OTHER


def reward_category(name, category, categories):
    """
    The kind of spending a transaction is: by merchant first, then by your
    category, else everything else.

    Args:
        name (str): The cleaned merchant name.
        category (str): The transaction's category.
        categories: The RewardCategory list, in matching order.
    """
    name = (name or "").upper()
    for c in categories:
        if c.pattern is not None and c.pattern.match(name):
            return c.key
    category = (category or "").lower()
    for c in categories:
        if category in c.from_categories:
            return c.key
    return OTHER


def classify(rows, categories):
    """The reward category key for each transaction, as a Series aligned with rows."""
    if rows.empty:
        return pd.Series([], index=rows.index, dtype=object)
    names = rows["Merchant"].copy() if "Merchant" in rows else pd.Series(None, index=rows.index, dtype=object)
    missing = names.isna() | (names == "")
    if missing.any():
        names[missing] = rows.loc[missing, "Description"].map(merchant.clean)
    pairs = pd.DataFrame({"name": names.fillna(""), "category": rows["Category"].fillna("")})
    # Many transactions share a merchant and category, so work each pair out once
    lookup = {pair: reward_category(*pair, categories) for pair in set(map(tuple, pairs.to_numpy()))}
    return pd.Series([lookup[tuple(p)] for p in pairs.to_numpy()], index=rows.index, dtype=object)


@dataclass
class Spending:
    """
    Monthly spending per reward category: arrays shaped (categories, months).
    A month and category with more refunds than purchases counts as $0.
    """
    keys: list
    months: list  # "YYYY-MM"
    total: np.ndarray
    by_card: dict = field(default_factory=dict)  # card id -> array like total

    @property
    def scale(self):
        """What turns a sum over these months into a sum per year."""
        return 12 / len(self.months) if self.months else 0.0

    def per_year(self):
        """Spending per year in each category: an array over keys."""
        return self.total.sum(axis=1) * self.scale

    def card_per_year(self):
        """Spending per year on each card."""
        return {card: float(a.sum() * self.scale) for card, a in self.by_card.items()}

    def to_dict(self):
        """For a dcc.Store."""
        return {"keys": self.keys, "months": self.months, "total": self.total.round(2).tolist(),
                "by_card": {card: a.round(2).tolist() for card, a in self.by_card.items()}}

    @classmethod
    def from_dict(cls, data, keys):
        """From a dcc.Store, lined up with the current reward categories."""
        months = list(data.get("months") or [])
        index = {k: i for i, k in enumerate(data.get("keys") or [])}

        def align(rows):
            rows = np.asarray(rows, dtype=float).reshape(len(index), len(months))
            out = np.zeros((len(keys), len(months)))
            for i, k in enumerate(keys):
                if k in index:
                    out[i] = rows[index[k]]
            return out

        return cls(keys=list(keys), months=months, total=align(data.get("total") or []),
                   by_card={card: align(a) for card, a in (data.get("by_card") or {}).items()})


def empty(keys, months=12):
    """No spending yet: a year of zeros, ready for what-if amounts."""
    return Spending(keys=list(keys), months=[f"m{i + 1}" for i in range(months)],
                    total=np.zeros((len(keys), months)))


def monthly_spending(rows, months, categories):
    """
    Spending per reward category per month, overall and per card.

    Args:
        rows (pd.DataFrame): Transactions with Date, Amount, Merchant,
            Description, Category and Card.
        months (pd.PeriodIndex): The months to cover, from filter_period.
        categories: The RewardCategory list.
    """
    keys = [c.key for c in categories]
    labels = [str(m) for m in months]
    if rows.empty or len(months) == 0:
        return Spending(keys=keys, months=labels, total=np.zeros((len(keys), len(labels))))

    frame = pd.DataFrame({
        "kind": classify(rows, categories),
        "month": rows["Date"].dt.to_period("M"),
        "card": rows["Card"].fillna(""),
        "amount": rows["Amount"].astype(float),
    })

    def grid(part):
        sums = part.groupby(["kind", "month"])["amount"].sum().unstack(fill_value=0.0)
        sums = sums.reindex(index=keys, columns=months, fill_value=0.0)
        return np.clip(sums.to_numpy(dtype=float), 0, None)

    by_card = {card: grid(part) for card, part in frame.groupby("card") if card}
    return Spending(keys=keys, months=labels, total=grid(frame), by_card=by_card)


def what_if(spending, per_year):
    """
    Spending with your own amounts per year, spread over the months the way
    your real spending was, and split between cards the same way. A kind you
    had no spending in is spread evenly and split like your spending overall.

    Args:
        spending (Spending): The real spending.
        per_year (list[float]): An amount per year for each of spending.keys.
    """
    target = np.clip(np.asarray(per_year, dtype=float), 0, None)
    actual = spending.per_year()
    n = len(spending.months)
    if n == 0:
        return spending

    with np.errstate(divide="ignore", invalid="ignore"):
        factor = np.where(actual > 0, target / actual, 0.0)
    total = spending.total * factor[:, None]
    even = (actual <= 0) & (target > 0)
    total[even] = (target[even] / 12)[:, None]

    card_totals = {card: a.sum() for card, a in spending.by_card.items()}
    overall = sum(card_totals.values())
    by_card = {}
    for card, a in spending.by_card.items():
        scaled = a * factor[:, None]
        if overall > 0:
            scaled[even] = total[even] * (card_totals[card] / overall)
        by_card[card] = scaled
    return Spending(keys=spending.keys, months=spending.months, total=total, by_card=by_card)
