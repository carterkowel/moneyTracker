"""
Your cards in use: which of the cards you hold to use for each kind of
spending, and what paying with another card cost you.

Purchases are taken in date order, the way the bank counts them: a monthly
cap fills up through the month and starts again on the 1st, a yearly one
through the calendar year. Refunds are left out.

The guide puts each purchase on the card you hold that earns the most on it,
given what the guide has already put on each card that month, so once a
capped rate is used up the next best card takes over. A purchase you paid
with another card is a miss: what the guide's card would have earned on it,
less what yours did. Each miss is listed with its purchase.

The guide's way can split a purchase where a cap runs out. A payment can't
be split, so a purchase that went past a cap partway on the card the guide
picks isn't a miss.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from core.overview import merchant_names
from .engine import best_variant, plan
from .spending import classify, monthly_spending


class _Counter:
    """One card's rates, and how much of each capped rate is used, per month or year."""

    def __init__(self, card, catalog):
        self.card = card
        groups, _, refused = plan(card, catalog)
        self.tier_of = {j: i for i, idx in enumerate(groups) for j in idx}
        self.refused = set(refused)
        self.used = {}

    def accepts(self, j):
        """Whether the stores of kind j take the card."""
        return j not in self.refused

    def rate(self, j):
        """Percent back on kind j before any cap."""
        i = self.tier_of.get(j)
        return self.card.base if i is None else self.card.tiers[i].rate

    def tier(self, j):
        i = self.tier_of.get(j)
        return None if i is None else self.card.tiers[i]

    def free_rate(self, j):
        """Percent back on kind j once any cap on it is used up."""
        tier = self.tier(j)
        if tier is None:
            return self.card.base
        if tier.cap is None:
            return tier.rate
        return self.card.base if tier.after is None else tier.after

    def earn(self, j, amount, date, commit=False):
        """Dollars back on a purchase of kind j; commit counts it toward the cap."""
        i = self.tier_of.get(j)
        if i is None:
            return amount * self.card.base / 100
        tier = self.card.tiers[i]
        if tier.cap is None:
            return amount * tier.rate / 100
        key = (i, (date.year, date.month) if tier.per == "month" else date.year)
        used = self.used.get(key, 0.0)
        under = min(amount, max(tier.cap - used, 0.0))
        after = self.card.base if tier.after is None else tier.after
        if commit:
            self.used[key] = used + amount
        return (under * tier.rate + (amount - under) * after) / 100


@dataclass
class Use:
    """A kind of spending in the guide: the card for it, and where to go past a cap."""
    key: str
    card: object              # the card variant
    rate: float
    cap: float = None         # dollars a month or year the rate is for, if capped
    per: str = None
    then: object = None       # the card to use past the cap (None: the same card's lower rate)
    then_rate: float = None


@dataclass
class Purchase:
    """One purchase the guide would have put on another card."""
    date: object              # pd.Timestamp
    name: str                 # the merchant, as core.overview.merchant_names gives it
    amount: float
    earned: float             # on the card you used
    best: float               # the guide's way
    id: object = None         # the transaction's id

    @property
    def missed(self):
        return self.best - self.earned


@dataclass
class Missed:
    """Purchases of one kind on one card that the guide would have put on another."""
    key: str
    used: str                 # card ids
    better: str
    past_cap: bool = False    # they were past the cap of the card you used
    spent: float = 0.0
    earned: float = 0.0       # what they earned on the card you used
    best: float = 0.0         # on the better card
    count: int = 0
    purchases: list = field(default_factory=list)  # Purchase, oldest first

    @property
    def missed(self):
        return self.best - self.earned


@dataclass
class CapNote:
    card: object
    keys: list
    rate: float
    cap: float
    per: str
    months_over: list = field(default_factory=list)  # (pd.Period, the day you went past it), oldest first
    months: int = 0


@dataclass
class Wallet:
    held: list                # card variants you hold, in catalog order
    primary: object           # the card for everything else
    uses: list                # Use, one per kind of spending you have, by the order of the catalog's kinds
    missed: list              # Missed with something missed, most first
    earned: float             # what your cards earned on these purchases
    spent: float              # the purchases counted
    unknown: float            # dollars of purchases on cards not in the catalog, left out
    caps: list                # CapNote for each capped rate you spent in
    ideal: float = 0.0        # the guide's way, splitting purchases at caps: a little more than `best`, not shown

    @property
    def total_missed(self):
        """What the purchases in `missed` would have earned on the better card, beyond what they did."""
        return sum(m.missed for m in self.missed)

    @property
    def best(self):
        """What your cards would have earned with each purchase in `missed` on the better card."""
        return self.earned + self.total_missed


def rate_for(card, key, catalog, past_cap=False):
    """Percent back a card earns on a kind of spending (a reward category key): before any cap, or past it."""
    counter = _Counter(card, catalog)
    j = catalog.keys.index(key)
    return counter.free_rate(j) if past_cap else counter.rate(j)


def taken(card, key, catalog):
    """Whether the stores of a kind of spending take the card: Costco takes only Mastercard."""
    return catalog.by_key[key].takes_card(card)


def _by_catalog(catalog, ids):
    return [card for card in catalog.cards if card.id in ids and not card.custom]


def guide(held, catalog, totals):
    """
    Which held card to use for each kind of spending.

    Args:
        held (list): The card variants you hold.
        totals (np.ndarray): Your spending per kind (catalog order) per month,
            to break ties toward the card used for most of everything else.

    Returns:
        tuple: (the card for everything else, list of Use for the kinds with spending)
    """
    counters = {card.id: _Counter(card, catalog) for card in held}
    keys = catalog.keys

    # The card for everything else: the best rate on the kinds that no card names. Stores that don't take
    # all your cards are left out, so a card isn't picked for spending another card can't go to
    other = [j for j in range(len(keys)) if not any(j in c.tier_of for c in counters.values())
             and all(c.accepts(j) for c in counters.values())]
    weights = totals.sum(axis=1)

    def base_value(card):
        c = counters[card.id]
        return (sum(c.rate(j) * weights[j] for j in other), card.base)

    primary = max(held, key=lambda card: (base_value(card), -held.index(card)))
    uses = []
    for j, key in enumerate(keys):
        if weights[j] <= 0:
            continue
        # Only cards the stores take; if they take none of yours, you paid somehow, so all of them
        taken_here = [card for card in held if counters[card.id].accepts(j)] or held
        ranked = sorted(taken_here, key=lambda card: (-counters[card.id].rate(j), card.id != primary.id,
                                                      held.index(card)))
        card = ranked[0]
        c = counters[card.id]
        tier = c.tier(j)
        use = Use(key=key, card=card, rate=c.rate(j))
        if tier is not None and tier.cap is not None:
            after = card.base if tier.after is None else tier.after
            nxt = max(ranked[1:], key=lambda other_card: (counters[other_card.id].rate(j),
                                                          other_card.id == primary.id), default=None)
            use.cap, use.per = tier.cap, tier.per or "year"
            if nxt is not None and counters[nxt.id].rate(j) > after:
                use.then, use.then_rate = nxt, counters[nxt.id].rate(j)
            else:
                use.then_rate = after
        uses.append(use)
    return primary, uses


def _period(date, tier):
    return (date.year, date.month) if tier.per == "month" else date.year


def _ideal(buys, held, catalog, primary):
    """
    What the guide's way earns on each purchase, and where it puts it.

    Each purchase starts on the card with the best rate that has no cap left
    to run out (a capped rate's own card counts at its rate past the cap).
    Then each capped rate, highest first, takes the purchases in each month
    (or year) that gain the most from it, up to its cap: purchases you made
    on that card first when they gain the same, then the earliest.

    Returns:
        tuple: (dollars back per purchase, {card id: dollars} per purchase)
    """
    counters = {card.id: _Counter(card, catalog) for card in held}
    order = {card.id: i for i, card in enumerate(held)}
    free_rate, free_card = [], []
    for _, _, used, j in buys:
        # Only cards the store takes; the card you used was taken, whatever the list of stores says
        taken_here = [c for c in held if counters[c.id].accepts(j) or c.id == used]
        rate, _, _, _, card_id = max((counters[c.id].free_rate(j), c.id == used, c.id == primary.id, -order[c.id], c.id)
                                     for c in taken_here)
        free_rate.append(rate)
        free_card.append(card_id)
    earned = [amount * rate / 100 for (_, amount, _, _), rate in zip(buys, free_rate)]
    parts = [{card_id: amount} for (_, amount, _, _), card_id in zip(buys, free_card)]
    left = [amount for _, amount, _, _ in buys]

    segments = [(tier.rate, -order[card.id], card, i, tier) for card in held for i, tier in enumerate(card.tiers)
                if tier.cap is not None]
    for rate, _, card, i, tier in sorted(segments, key=lambda s: (-s[0], -s[1])):
        counter = counters[card.id]
        kinds = {j for j, t in counter.tier_of.items() if t == i}
        periods = {}
        for p, (date, _, used, j) in enumerate(buys):
            if j in kinds and (counter.accepts(j) or used == card.id):
                periods.setdefault(_period(date, tier), []).append(p)
        for ps in periods.values():
            room = tier.cap
            ps.sort(key=lambda p: (free_rate[p] - rate, buys[p][2] != card.id, buys[p][0], p))
            for p in ps:
                gain = rate - free_rate[p]
                if gain <= 0 or room <= 0:
                    break
                take = min(left[p], room)
                earned[p] += take * gain / 100
                left[p] -= take
                room -= take
                parts[p][card.id] = parts[p].get(card.id, 0.0) + take
                parts[p][free_card[p]] -= take
    return earned, parts


def compare(rows, months, catalog):
    """
    The guide for the cards you hold, and what you missed by using others.

    Args:
        rows (pd.DataFrame): Your transactions in the months, from
            repo.load_transactions(): Date, Amount, Merchant, Description,
            Category, Card and id.
        months (pd.PeriodIndex): The months they're in.
        catalog (Catalog): The cards.

    Returns:
        Wallet, or None when you hold none of the catalog's cards.
    """
    held = _by_catalog(catalog, set(rows["Card"].dropna()))
    if not held:
        return None
    spending = monthly_spending(rows, months, catalog.categories)
    held = [best_variant(card, spending.total, catalog)[0] for card in held]
    primary, uses = guide(held, catalog, spending.total)

    index = {key: j for j, key in enumerate(catalog.keys)}
    buys = rows[rows["Amount"] > 0].assign(Kind=classify(rows, catalog.categories))
    buys = buys.sort_values(["Date", "id"]) if "id" in buys else buys.sort_values("Date")
    known = buys["Card"].isin([c.id for c in held])
    unknown = float(buys.loc[~known, "Amount"].sum())
    buys = buys[known]
    items = [(date, float(amount), card_id, index[kind])
             for date, amount, card_id, kind in zip(buys["Date"], buys["Amount"], buys["Card"], buys["Kind"])]
    names = list(merchant_names(buys)) if len(buys) else []
    ids = list(buys["id"]) if "id" in buys else [None] * len(items)

    # What your cards earned, the bank's way: each cap fills up in date order
    actual = {card.id: _Counter(card, catalog) for card in held}
    got, past, cap_days = [], [], {}
    for date, amount, card_id, j in items:
        counter = actual[card_id]
        tier = counter.tier(j)
        over = False
        if tier is not None and tier.cap is not None:
            i = counter.tier_of[j]
            before = counter.used.get((i, _period(date, tier)), 0.0)
            if before < tier.cap <= before + amount:
                cap_days.setdefault((card_id, i), []).append(date)
            over = before + amount / 2 > tier.cap  # most of it past the cap
        got.append(counter.earn(j, amount, date, commit=True))
        past.append(over)

    best, parts = _ideal(items, held, catalog, primary)
    groups = {}
    for (date, amount, card_id, j), earned, could, where, over, name, tid in zip(items, got, best, parts, past,
                                                                                 names, ids):
        better = max(where, key=lambda c: (where[c], c == card_id))
        # On the card the guide picks, or no better on the guide's card (yours still had cap room): not a miss
        if better == card_id or could - earned <= 1e-9:
            continue
        row = groups.setdefault((catalog.keys[j], card_id, better, over),
                                Missed(catalog.keys[j], card_id, better, past_cap=over))
        row.spent += amount
        row.earned += earned
        row.best += could
        row.count += 1
        row.purchases.append(Purchase(date=date, name=name, amount=amount, earned=earned, best=could, id=tid))

    caps = []
    for card in held:
        counter = actual[card.id]
        for i, tier in enumerate(card.tiers):
            spent_here = [j for j, t in counter.tier_of.items() if t == i and spending.total[j].sum() > 0]
            if tier.cap is None or not spent_here:
                continue
            days = sorted(cap_days.get((card.id, i), []))
            caps.append(CapNote(card=card, keys=[catalog.keys[j] for j in spent_here], rate=tier.rate, cap=tier.cap,
                                per=tier.per or "year", months_over=[(d.to_period("M"), d) for d in days],
                                months=len(months)))
    return Wallet(held=held, primary=primary, uses=uses,
                  missed=sorted((m for m in groups.values() if m.missed > 0.005), key=lambda m: -m.missed),
                  earned=sum(got), spent=sum(amount for _, amount, _, _ in items), unknown=unknown, caps=caps,
                  ideal=sum(best))
