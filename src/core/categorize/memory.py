"""
Merchant memory: how you labeled the same merchant before.

Labels you set yourself (by hand or with a rule) outweigh the rest: once you
label a merchant, its next transaction gets that label, even if older ones
from root.csv said something else.
"""
from collections import Counter
from dataclasses import dataclass

import pandas as pd

from core import merchant

YOURS = ("manual", "rule")
YOURS_CONFIDENCE = 0.97   # every label you set for this merchant agrees
CONFIDENCE_CAP = 0.95     # the most a merchant's other labels can give


@dataclass
class Recall:
    category: str
    confidence: float
    reason: str
    counts: Counter  # category -> how many past transactions had it


def merchant_keys(merchants, descriptions):
    """The key memory groups by: the merchant's name, or the description when there isn't one."""
    return [merchant.key(m) or merchant.key(merchant.clean(d)) or merchant.key(d)
            for m, d in zip(merchants, descriptions)]


class MerchantMemory:
    def __init__(self, history):
        """
        Args:
            history (pd.DataFrame): Labeled transactions, oldest first: date,
                merchant, description, category and source.
        """
        self.past = {}  # key -> [(date, category, source, name)]
        keys = merchant_keys(history["merchant"].fillna(""), history["description"].fillna(""))
        for key, row in zip(keys, history.itertuples()):
            if key:
                name = row.merchant or merchant.clean(row.description) or row.description
                self.past.setdefault(key, []).append((row.date, row.category, row.source, name))

    def __len__(self):
        return len(self.past)

    def recall(self, key):
        """What past transactions from this merchant say, or None if there are none."""
        past = self.past.get(key)
        if not past:
            return None
        name = past[-1][3]
        everything = Counter(category for _, category, _, _ in past)

        yours = [(date, category) for date, category, source, _ in past if source in YOURS]
        if yours:
            counts = Counter(category for _, category in yours)
            latest = {category: date for date, category in yours}  # oldest first, so the latest date wins
            category = max(counts, key=lambda c: (counts[c], latest[c]))
            n, k = len(yours), counts[category]
            if k == n:
                confidence = YOURS_CONFIDENCE
                reason = (f"You labeled {name} as {category} on {_day(latest[category])}" if n == 1
                          else f"You labeled {n} {name} transactions as {category}")
            else:
                confidence = k / n
                reason = f"You labeled {k} of {n} {name} transactions as {category}"
            return Recall(category, confidence, reason, everything)

        latest = {category: date for date, category, _, _ in past}
        category = max(everything, key=lambda c: (everything[c], latest[c]))
        n, k = len(past), everything[category]
        confidence = min(CONFIDENCE_CAP, (k / n) * (1 - 0.1 / n))
        if n == 1:
            reason = f"{name} was {category} last time"
        elif k == n:
            reason = f"All {n} past {name} transactions were {category}"
        else:
            reason = f"{k} of {n} past {name} transactions were {category}"
        return Recall(category, confidence, reason, everything)


def _day(date):
    day = pd.Timestamp(date)
    return f"{day:%b} {day.day}, {day.year}"
