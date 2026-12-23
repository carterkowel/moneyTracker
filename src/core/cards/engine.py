"""
What cards earn on your spending, and the best way to use them.

Rewards are worked out month by month, so a monthly cap counts in the months
you go over it and not in the others. A yearly cap is applied to a typical
year: your spending per month times 12.

Combinations put each kind of spending on one card: "BMO for groceries,
Scene for everything else". The best one is found by trying every way of
splitting the kinds between the cards.

Some stores don't take every card (Costco takes only Mastercard; No Frills
doesn't take Amex). Their spending earns nothing on a card they refuse, so a
combination puts it on a card they take. What your cards actually earned
ignores that: those purchases went through.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass, field, replace
from itertools import combinations

import numpy as np

BREAK_EVEN_MAX = 10  # look for a break-even point up to this many times your spending
MAX_SPLIT_KINDS = 13  # past this many kinds with spending, splits keep some small kinds together


# ---------- One card ----------

@functools.lru_cache(maxsize=512)
def plan(card, catalog):
    """
    Which of the card's rates each reward category earns: a list of category
    indexes per tier, the indexes that earn the base rate, and the indexes
    whose stores don't take the card (refused). A kind the card doesn't name
    earns what the kind it's within earns, and so on up.
    """
    claimed = {}
    for i, tier in enumerate(card.tiers):
        for key in tier.categories:
            claimed.setdefault(key, i)
    groups = [[] for _ in card.tiers]
    base, refused = [], []
    for j, category in enumerate(catalog.categories):
        i = next((claimed[key] for key in catalog.lineage(category.key) if key in claimed), None)
        (groups[i] if i is not None else base).append(j)
        if not category.takes_card(card):
            refused.append(j)
    return groups, base, refused


def _taken(card, catalog, honor):
    """plan()'s groups and base, less the kinds whose stores don't take the card when honor is set."""
    groups, base, refused = plan(card, catalog)
    if not honor or not refused:
        return groups, base
    refused = set(refused)
    return [[j for j in idx if j not in refused] for idx in groups], [j for j in base if j not in refused]


def tier_rewards(tier, spend, scale, base_rate):
    """
    Rewards per year from one rate.

    Args:
        spend (np.ndarray): The spending that earns this rate, per month: shape (..., months).
        scale (float): What turns a sum over the months into a year.
    """
    after = base_rate if tier.after is None else tier.after
    if tier.cap is None:
        return spend.sum(-1) * scale * tier.rate / 100
    if tier.per == "month":
        under = np.minimum(spend, tier.cap)
        return (under.sum(-1) * tier.rate + (spend - under).sum(-1) * after) * scale / 100
    yearly = spend.sum(-1) * scale
    under = np.minimum(yearly, tier.cap)
    return (under * tier.rate + (yearly - under) * after) / 100


def annual_rewards(card, spend, catalog, honor=True):
    """
    Rewards per year, in dollars, from putting this spending on the card.

    Args:
        card (Card): One variant of a card (see Card.variants).
        spend (np.ndarray): Spending per reward category per month, shape
            (..., categories, months). Leading dimensions are kept, so many
            spending patterns can be worked out at once.
        honor (bool): Spending at stores that don't take the card earns
            nothing, since it would go on another card. Off for what a card
            actually earned: those purchases went through.
    """
    spend = np.asarray(spend, dtype=float)
    months = spend.shape[-1]
    if months == 0:
        return np.zeros(spend.shape[:-2])
    scale = 12 / months
    groups, base = _taken(card, catalog, honor)
    total = spend[..., base, :].sum(axis=(-2, -1)) * scale * card.base / 100
    for tier, idx in zip(card.tiers, groups):
        if idx:
            total = total + tier_rewards(tier, spend[..., idx, :].sum(axis=-2), scale, card.base)
    return total


def picked_rewards(card, mask, spend, catalog):
    """
    annual_rewards() for many picks of kinds at once: the same as
    annual_rewards(card, mask[:, :, None] * spend, catalog), without building
    each pick's spending. With thousands of picks, that array and its slices
    were most of the time.

    Args:
        mask (np.ndarray): (picks, kinds), 1 where the pick has the kind.
        spend (np.ndarray): (kinds, months).

    Returns:
        np.ndarray: Rewards per year for each pick.
    """
    months = spend.shape[-1]
    if months == 0:
        return np.zeros(mask.shape[0])
    scale = 12 / months
    groups, base = _taken(card, catalog, honor=True)
    total = mask[:, base] @ spend[base].sum(axis=1) * scale * card.base / 100
    for tier, idx in zip(card.tiers, groups):
        if idx:
            total = total + tier_rewards(tier, mask[:, idx] @ spend[idx], scale, card.base)
    return total


def best_variant(card, spend, catalog, honor=True):
    """For a card where you pick categories, the best pick for this spending. Returns (variant, rewards)."""
    scored = [(v, float(annual_rewards(v, spend, catalog, honor))) for v in card.variants()]
    return max(scored, key=lambda pair: pair[1])


@dataclass
class Line:
    """What one kind of spending earns on a card."""
    key: str
    spend: float  # per year
    rewards: float  # per year
    rate: float  # percent back before any cap
    tier: object = None  # the Tier, or None for the base rate
    refused: bool = False  # the stores don't take the card, so it earns nothing here


@dataclass
class CapUse:
    """How close your spending comes to one of the card's caps."""
    tier: object
    keys: list
    months_over: int = 0  # monthly caps: months you went over
    months: int = 0
    yearly_spend: float = 0.0  # yearly caps: your spending per year at this rate

    @property
    def reached(self):
        return self.months_over > 0 if self.tier.per == "month" else self.yearly_spend > self.tier.cap


@dataclass
class Detail:
    card: object  # the variant used
    lines: list
    caps: list
    rewards: float


def detail(card, spend, catalog):
    """
    A card's rewards on all of this spending, per kind of spending, with how
    its caps are used. A capped rate shared by several kinds is split between
    them by how much each spent. Stores that don't take the card earn nothing.
    """
    card, _ = best_variant(card, spend, catalog)
    spend = np.asarray(spend, dtype=float)
    months = spend.shape[-1]
    scale = 12 / months if months else 0.0
    per_year = spend.sum(axis=1) * scale
    groups, base = _taken(card, catalog, honor=True)
    keys = catalog.keys

    lines = {j: Line(keys[j], per_year[j], 0.0, 0.0, refused=True) for j in plan(card, catalog)[2]}
    lines.update({j: Line(keys[j], per_year[j], per_year[j] * card.base / 100, card.base) for j in base})
    caps = []
    for tier, idx in zip(card.tiers, groups):
        if not idx:
            continue
        tier_spend = spend[idx].sum(axis=0)
        earned = float(tier_rewards(tier, tier_spend, scale, card.base)) if months else 0.0
        shared = per_year[idx].sum()
        for j in idx:
            share = per_year[j] / shared if shared > 0 else 0.0
            lines[j] = Line(keys[j], per_year[j], earned * share, tier.rate, tier)
        if tier.cap is not None:
            caps.append(CapUse(tier, [keys[j] for j in idx],
                               months_over=int((tier_spend > tier.cap + 0.005).sum()), months=months,
                               yearly_spend=float(tier_spend.sum() * scale)))

    ordered = [lines[j] for j in range(len(keys))]
    return Detail(card=card, lines=ordered, caps=caps, rewards=sum(line.rewards for line in ordered))


# ---------- Combinations ----------

@dataclass
class Part:
    card: object  # the variant used
    keys: list  # reward category keys put on it


@dataclass
class Option:
    """One way to use one or more cards, and what it earns in a year."""
    kind: str  # "now", "single", "split" (cards you hold) or "pair"
    parts: list
    rewards: float
    fees: float
    first_year_fees: float = 0.0
    welcome: float = 0.0

    @property
    def net(self):
        return self.rewards - self.fees

    @property
    def net_first_year(self):
        return self.rewards + self.welcome - self.first_year_fees

    def value(self, first_year=False):
        return self.net_first_year if first_year else self.net

    @property
    def card_ids(self):
        return [p.card.id for p in self.parts]


def _option(kind, parts, rewards):
    cards = [p.card for p in parts]
    return Option(kind=kind, parts=parts, rewards=rewards,
                  fees=sum(c.annual_fee for c in cards),
                  first_year_fees=sum(c.fee_first_year for c in cards),
                  welcome=sum(c.welcome_value for c in cards))


def _cost(card, first_year):
    """What holding the card costs in the year compared, net of any welcome offer."""
    return card.fee_first_year - card.welcome_value if first_year else card.annual_fee


def _blocks(active, spend, catalog, limit=MAX_SPLIT_KINDS):
    """
    The kinds a split can put on different cards, as lists of category
    indexes: each kind you spend on by itself, unless there are more than
    `limit` (the search grows threefold with each one). Then the smallest
    kinds go along with a kind they're within (delivery with dining), and
    if that isn't enough, with the next smallest kind. A kind whose stores
    don't take every card always stays by itself, so a split can send it to
    a card they take.
    """
    blocks = {j: [j] for j in active}
    totals = np.asarray(spend, dtype=float).sum(axis=1)
    index = {c.key: j for j, c in enumerate(catalog.categories)}

    def size(j):
        return float(totals[blocks[j]].sum())

    while len(blocks) > limit:
        movable = [j for j in blocks if not catalog.categories[j].takes]
        into = {j: next((index[k] for k in catalog.lineage(catalog.keys[j])[1:] if index.get(k) in blocks), None)
                for j in movable}
        nested = [j for j in movable if into[j] is not None]
        if nested:
            j = min(nested, key=lambda j: (size(j), j))
            blocks[into[j]] += blocks.pop(j)
        elif len(movable) >= 2:
            j, k = sorted(movable, key=lambda j: (size(j), j))[:2]
            blocks[k] += blocks.pop(j)
        else:
            break
    return [sorted(rows) for _, rows in sorted(blocks.items())]


class Subsets:
    """
    Every way to pick some of the kinds you spend on, as a bitmask, and the
    spending each pick puts on a card. Bit b is blocks[b]: one kind, or a few
    small ones together when you spend on many (see _blocks).
    """

    def __init__(self, spend, catalog, limit=MAX_SPLIT_KINDS):
        self.spend = np.asarray(spend, dtype=float)
        self.catalog = catalog
        active = [i for i in range(self.spend.shape[0]) if self.spend[i].sum() > 0]
        self.blocks = _blocks(active, self.spend, catalog, limit)
        n = len(self.blocks)
        self.count = 1 << n
        self.full = self.count - 1
        bits = (np.arange(self.count)[:, None] >> np.arange(n)) & 1
        self.mask = np.zeros((self.count, self.spend.shape[0]))  # pick, kind: 1 where the pick has it
        for b, rows in enumerate(self.blocks):
            self.mask[:, rows] = bits[:, [b]]
        self.complement = self.full ^ np.arange(self.count)
        self._rewards = {}

    def keys(self, bitmask):
        rows = sorted(j for b, block in enumerate(self.blocks) if bitmask >> b & 1 for j in block)
        return [self.catalog.keys[j] for j in rows]

    def rewards(self, card):
        """Rewards per year for each pick, using the card's best variant for each. Returns (rewards, variant index)."""
        if card.id not in self._rewards:
            values = np.stack([picked_rewards(v, self.mask, self.spend, self.catalog) for v in card.variants()])
            self._rewards[card.id] = (values.max(axis=0), values.argmax(axis=0))
        return self._rewards[card.id]

    def net(self, card, first_year):
        """Rewards less the card's cost, for each pick; an empty pick costs nothing."""
        rewards, _ = self.rewards(card)
        net = rewards - _cost(card, first_year)
        net[0] = 0.0
        return net

    def part(self, card, bitmask):
        _, which = self.rewards(card)
        return Part(card.variants()[which[bitmask]], self.keys(bitmask))


@functools.lru_cache(maxsize=4)
def _submask_pairs(n):
    """Every (set, subset) pair of bitmasks over n bits: 3**n of them."""
    whole = np.zeros(1, dtype=np.int32)
    sub = np.zeros(1, dtype=np.int32)
    for i in range(n):
        bit = np.int32(1 << i)
        # Each kind is outside the set, in the set only, or in both
        whole = np.concatenate([whole, whole | bit, whole | bit])
        sub = np.concatenate([sub, sub, sub | bit])
    return whole, sub


def best_assignment(subsets, cards, first_year=False):
    """
    The best way to split your spending between these cards (each kind on
    one card; a card may end up unused). Returns (net per year, bitmask per card).
    """
    nets = [subsets.net(card, first_year) for card in cards]
    full = subsets.full
    if len(cards) == 1:
        return float(nets[0][full]), [full]

    # best[j][s]: the most cards 0..j can earn from the kinds in s
    best = [nets[0]]
    whole, sub = _submask_pairs(len(subsets.blocks))
    for net in nets[1:]:
        values = net[sub] + best[-1][whole ^ sub]
        step = np.full(subsets.count, -np.inf)
        np.maximum.at(step, whole, values)
        best.append(step)

    # Walk back to see which kinds each card got
    masks = [0] * len(cards)
    left = full
    for j in range(len(cards) - 1, 0, -1):
        picks = list(_submasks(left))
        scores = [nets[j][t] + best[j - 1][left ^ t] for t in picks]
        masks[j] = picks[int(np.argmax(scores))]
        left ^= masks[j]
    masks[0] = left
    return float(best[-1][full]), masks


def _submasks(s):
    t = s
    while True:
        yield t
        if t == 0:
            return
        t = (t - 1) & s


def _assigned_option(kind, subsets, cards, masks):
    parts = [subsets.part(card, m) for card, m in zip(cards, masks) if m]
    rewards = sum(float(subsets.rewards(card)[0][m]) for card, m in zip(cards, masks) if m)
    return _option(kind, parts, rewards)


# ---------- The comparison ----------

@dataclass
class Comparison:
    singles: list  # one Option per card, best first
    now: Option | None  # the cards you hold, used the way you used them
    best_split: Option | None  # the best way to use the cards you hold (two or more)
    best_pair: Option | None  # the best two cards from the whole catalog, if two beat one
    unknown_spend: float = 0.0  # per year, on cards the catalog doesn't have
    held: list = field(default_factory=list)  # catalog cards you hold

    @property
    def best_single(self):
        return self.singles[0] if self.singles else None


def for_you(catalog, spending):
    """
    The catalog as it applies to you: a card you hold has no welcome offer or
    first-year waiver left, and an offer only for people new to an issuer
    doesn't apply if you hold one of that issuer's cards.
    """
    held = {c.id for c in catalog.cards if c.id in spending.by_card and not c.custom}
    issuers = {c.issuer for c in catalog.cards if c.id in held and c.issuer}
    cards = []
    for card in catalog.cards:
        if card.id in held:
            card = replace(card, welcome_value=0.0, first_year_fee=None, welcome_blocked="you have this card")
        elif card.welcome_new_to_issuer and card.issuer in issuers and card.welcome_value:
            card = replace(card, welcome_value=0.0, welcome_blocked=f"you have a {card.issuer} card")
        cards.append(card)
    return replace(catalog, cards=tuple(cards))


def current_setup(spending, catalog):
    """
    What your cards earned (per year) on the spending you actually put on
    each. Spending on a card the catalog doesn't have earns nothing here.

    Returns:
        tuple: (Option or None, dollars per year on unknown cards)
    """
    parts, rewards, unknown = [], 0.0, 0.0
    for card_id, spend in spending.by_card.items():
        card = catalog.card(card_id)
        per_year = float(spend.sum() * spending.scale)
        if card is None:
            unknown += per_year
            continue
        variant, earned = best_variant(card, spend, catalog, honor=False)  # these purchases went through
        keys = [catalog.keys[i] for i in range(spend.shape[0]) if spend[i].sum() > 0]
        parts.append(Part(variant, keys))
        rewards += earned
    if not parts:
        return None, unknown
    return _option("now", parts, rewards), unknown


def compare(catalog, spending, first_year=False):
    """
    Every card on its own, your cards as you use them, the best way to use
    the cards you hold, and the best pair of cards.

    Args:
        catalog (Catalog): The cards, including any of your own.
        spending (Spending): The spending to compare on (real or what-if).
        first_year (bool): Count first-year fees and welcome offers instead of
            the yearly fee.
    """
    subsets = Subsets(spending.total, catalog)
    full = subsets.full

    def value(option):
        return option.value(first_year)

    singles = [_assigned_option("single", subsets, [card], [full]) if full else
               _option("single", [Part(card.variants()[0], [])], 0.0) for card in catalog.cards]
    singles.sort(key=value, reverse=True)

    now, unknown = current_setup(spending, catalog)
    held = [card for card in catalog.cards if card.id in spending.by_card and not card.custom]

    best_split = None
    if len(held) >= 2 and full:
        _, masks = best_assignment(subsets, held, first_year)
        best_split = _assigned_option("split", subsets, held, masks)

    best_pair = None
    if len(catalog.cards) >= 2 and full:
        top = None
        nets = {card.id: subsets.net(card, first_year) for card in catalog.cards}
        for a, b in combinations(catalog.cards, 2):
            joint = nets[a.id] + nets[b.id][subsets.complement]
            mask = int(np.argmax(joint))
            if 0 < mask < full and (top is None or joint[mask] > top[0] + 1e-9):
                top = (float(joint[mask]), a, b, mask)
        if top is not None and singles and top[0] > value(singles[0]) + 0.5:
            _, a, b, mask = top
            best_pair = _assigned_option("pair", subsets, [a, b], [mask, full ^ mask])

    return Comparison(singles=singles, now=now, best_split=best_split, best_pair=best_pair,
                      unknown_spend=unknown, held=held)


def break_even(card, spending, rivals, catalog):
    """
    The monthly spending, at your mix of spending, above which this card earns
    more after its fee than the best of the rivals.

    Returns:
        float: Dollars a month, or None if the card has no fee to pay off,
        never pays off up to BREAK_EVEN_MAX times your spending, or there's
        no spending to scale.
    """
    total = spending.total
    monthly = float(total.sum()) / total.shape[1] if total.size else 0.0
    if card.annual_fee <= 0 or monthly <= 0 or not rivals:
        return None

    def gap(factor):
        spend = total * factor
        mine = best_variant(card, spend, catalog)[1] - card.annual_fee
        theirs = max(best_variant(r, spend, catalog)[1] - r.annual_fee for r in rivals)
        return mine - theirs

    grid = np.geomspace(0.02, BREAK_EVEN_MAX, 60)
    previous = 0.0
    for factor in grid:
        if gap(factor) > 0:
            lo, hi = previous, factor
            for _ in range(30):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if gap(mid) > 0 else (mid, hi)
            return hi * monthly
        previous = factor
    return None
