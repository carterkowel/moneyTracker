"""
The cards to compare (config/card_catalog.json) and the kinds of spending
cards reward (config/reward_categories.json), loaded and checked.

Every earn rate is turned into a percent back here, so the rest of the code
never deals with points: 5 points per dollar at 1 cent a point is 5%.
"""
from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path

from config import settings

CONFIG = Path(__file__).resolve().parents[2] / "config"
CATALOG_FILE = CONFIG / "card_catalog.json"
REWARD_CATEGORIES_FILE = CONFIG / "reward_categories.json"
PERIODS = ("month", "year")
OTHER = "other"
NETWORKS = {"visa": "Visa", "mastercard": "Mastercard", "amex": "Amex"}


class CatalogError(ValueError):
    """The catalog or a custom card doesn't make sense. The message says why."""


@dataclass(frozen=True)
class RewardCategory:
    key: str
    name: str
    phrase: str = ""  # how a sentence says it: "groceries", "Sobeys-family stores"
    note: str = ""
    within: str | None = None  # counts as this kind for cards that don't name it
    from_categories: tuple = ()  # your categories that land here, lowercased
    merchants: tuple = ()  # merchant name starts, uppercased
    takes: tuple = ()  # the card networks these stores take; empty: every network

    def takes_card(self, card):
        """Whether these stores take the card. A card whose network isn't known is taken everywhere."""
        return not self.takes or card.network is None or card.network in self.takes

    @functools.cached_property
    def pattern(self):
        """Matches a cleaned merchant name that starts with one of the merchants, as a whole word."""
        if not self.merchants:
            return None
        names = "|".join(re.escape(m) for m in sorted(self.merchants, key=len, reverse=True))
        return re.compile(rf"^(?:{names})(?![A-Z0-9])")


@dataclass(frozen=True)
class Tier:
    """One earn rate: a percent back on some kinds of spending, maybe up to a cap."""
    categories: tuple  # reward category keys
    rate: float  # percent back
    cap: float | None = None  # dollars of spending that earn `rate`
    per: str | None = None  # the cap's period: "month" or "year"
    after: float | None = None  # percent back past the cap; None is the card's base rate
    label: str = ""  # as the issuer puts it, e.g. "5 points per $1 on eats & drinks"


@dataclass(frozen=True)
class Choice:
    """A card where you pick which kinds of spending earn the higher rate."""
    count: int
    rate: float
    options: tuple  # reward category keys you can pick from
    label: str = ""


@dataclass(frozen=True)
class Card:
    id: str
    name: str
    short: str
    issuer: str = ""
    network: str | None = None  # "visa", "mastercard" or "amex"; None: not known, so taken everywhere
    annual_fee: float = 0.0
    first_year_fee: float | None = None  # None: same as the annual fee
    base: float = 0.0  # percent back on everything else
    tiers: tuple = ()
    choice: Choice | None = None
    chosen: tuple = ()  # for a choice card, the kinds picked in this variant
    summary: str = ""  # its rates in a few words, e.g. "3% groceries, 0.5% the rest"
    points: str = ""  # what the points are and what they're worth here
    welcome: str = ""
    welcome_value: float = 0.0  # dollars, if you earn all of it
    welcome_new_to_issuer: bool = False  # the offer excludes people who have the issuer's cards
    welcome_blocked: str = ""  # why the offer doesn't apply to you, once engine.for_you has looked
    notes: tuple = ()
    source_url: str = ""
    last_verified: str = ""
    custom: bool = False

    @property
    def fee_first_year(self):
        return self.annual_fee if self.first_year_fee is None else self.first_year_fee

    def variants(self):
        """
        The card as you could set it up: one variant per pick of categories
        for a choice card, otherwise just the card.
        """
        if self.choice is None:
            return [self]
        out = []
        for picked in combinations(self.choice.options, min(self.choice.count, len(self.choice.options))):
            tier = Tier(categories=picked, rate=self.choice.rate, label=self.choice.label)
            out.append(replace(self, tiers=(tier, *self.tiers), chosen=picked))
        return out


@dataclass(frozen=True)
class Catalog:
    categories: tuple  # RewardCategory, in display order
    cards: tuple  # Card, in catalog order
    last_checked: str = ""
    by_key: dict = field(default_factory=dict, compare=False)

    @property
    def keys(self):
        return [c.key for c in self.categories]

    def card(self, card_id):
        return next((c for c in self.cards if c.id == card_id), None)

    def lineage(self, key):
        """The key, then the kinds it's within, nearest first: ['freshco', 'sobeys', 'groceries']."""
        by_key = self.by_key or {c.key: c for c in self.categories}
        out = []
        while key in by_key and key not in out:
            out.append(key)
            key = by_key[key].within
        return out

    def with_cards(self, extra):
        """This catalog plus more cards, e.g. your own from the form."""
        return replace(self, cards=(*self.cards, *extra))


def _number(value, what, allow_none=False):
    if value is None and allow_none:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise CatalogError(f"{what} should be a number, not {value!r}.") from None
    if number < 0:
        raise CatalogError(f"{what} can't be negative.")
    return number


def load_reward_categories(raw):
    categories = []
    for item in raw["categories"]:
        categories.append(RewardCategory(
            key=item["key"],
            name=item["name"],
            phrase=item.get("phrase") or item["name"].lower(),
            note=item.get("note", ""),
            within=item.get("within"),
            from_categories=tuple(name.lower() for name in item.get("from", ())),
            merchants=tuple(name.upper() for name in item.get("merchants", ())),
            takes=tuple(str(network).lower() for network in item.get("takes", ())),
        ))
    keys = [c.key for c in categories]
    if len(set(keys)) != len(keys):
        raise CatalogError("Two reward categories have the same key.")
    if OTHER not in keys:
        raise CatalogError(f"The reward categories need an '{OTHER}' category for everything else.")
    by_key = {c.key: c for c in categories}
    for c in categories:
        if c.within and c.within not in keys:
            raise CatalogError(f"Reward category {c.key} is within {c.within}, which doesn't exist.")
        unknown = [network for network in c.takes if network not in NETWORKS]
        if unknown:
            raise CatalogError(f"Reward category {c.key} takes {unknown}; card networks are {', '.join(NETWORKS)}.")
        seen, key = [], c.key
        while key is not None:
            if key in seen:
                raise CatalogError(f"Reward category {c.key} ends up within itself.")
            seen.append(key)
            key = by_key[key].within
    return tuple(categories)


def card_from_dict(item, keys, custom=False):
    """
    A card from its catalog entry (or the custom-card form). Points become a
    percent back at the card's point value.
    """
    card_id = str(item.get("id") or "").strip()
    name = str(item.get("name") or "").strip()
    if not card_id or not name:
        raise CatalogError("Every card needs an id and a name.")
    network = str(item.get("network") or "").strip().lower() or None
    if network is not None and network not in NETWORKS:
        raise CatalogError(f"{name}: the network must be {', '.join(NETWORKS)}, or left out.")

    value = 1.0
    if item.get("earn", "cash") == "points":
        value = _number(item.get("point_value_cents"), f"{name}: the point value")

    def pct(rate, what):
        return _number(rate, f"{name}: {what}") * value

    def check_keys(categories, what):
        unknown = [k for k in categories if k not in keys]
        if unknown:
            raise CatalogError(f"{name}: {what} names unknown reward categories {unknown}.")
        return tuple(categories)

    tiers = []
    for t in item.get("tiers", ()):
        per = t.get("per")
        cap = _number(t.get("cap"), f"{name}: a cap", allow_none=True)
        if cap is not None and per not in PERIODS:
            raise CatalogError(f"{name}: a cap needs a period, 'month' or 'year'.")
        tiers.append(Tier(
            categories=check_keys(t["categories"], "a rate"),
            rate=pct(t["rate"], "a rate"),
            cap=cap,
            per=per if cap is not None else None,
            after=None if t.get("after") is None else pct(t["after"], "the rate past a cap"),
            label=t.get("label", ""),
        ))

    choice = None
    if item.get("choose"):
        c = item["choose"]
        choice = Choice(count=int(c["count"]), rate=pct(c["rate"], "the chosen-category rate"),
                        options=check_keys(c["options"], "the categories to choose from"), label=c.get("label", ""))

    welcome = item.get("welcome") or {}
    return Card(
        id=card_id,
        name=name,
        short=item.get("short") or name,
        issuer=item.get("issuer", ""),
        network=network,
        annual_fee=_number(item.get("annual_fee", 0), f"{name}: the annual fee"),
        first_year_fee=_number(item.get("first_year_fee"), f"{name}: the first-year fee", allow_none=True),
        base=pct(item.get("base", 0), "the base rate"),
        tiers=tuple(tiers),
        choice=choice,
        summary=item.get("summary", ""),
        points=item.get("points", ""),
        welcome=welcome.get("text", ""),
        welcome_value=_number(welcome.get("value", 0), f"{name}: the welcome offer's value"),
        welcome_new_to_issuer=bool(welcome.get("new_to_issuer", False)),
        notes=tuple(item.get("notes", ())),
        source_url=item.get("source_url", ""),
        last_verified=item.get("last_verified", ""),
        custom=custom,
    )


def build(catalog_raw, categories_raw):
    categories = load_reward_categories(categories_raw)
    keys = [c.key for c in categories]
    cards = tuple(card_from_dict(item, keys) for item in catalog_raw["cards"])
    ids = [c.id for c in cards]
    if len(set(ids)) != len(ids):
        raise CatalogError("Two cards in the catalog have the same id.")
    return Catalog(categories=categories, cards=cards, last_checked=catalog_raw.get("last_checked", ""),
                   by_key={c.key: c for c in categories})


@functools.lru_cache(maxsize=1)
def load():
    """
    The catalog and reward categories from config/. Read once per run. The
    demo adds its two made-up cards, so it knows which cards the demo data is on.
    """
    with open(CATALOG_FILE, encoding="utf-8") as f:
        catalog_raw = json.load(f)
    if settings.DEMO_MODE:
        from core.demo import generator
        catalog_raw = {**catalog_raw, "cards": [*catalog_raw["cards"], *generator.CATALOG_CARDS]}
    with open(REWARD_CATEGORIES_FILE, encoding="utf-8") as f:
        categories_raw = json.load(f)
    return build(catalog_raw, categories_raw)


def custom_cards(saved, keys):
    """
    Cards you added on the page, as kept in the browser. One that no longer
    makes sense (say a reward category was removed) is skipped.
    """
    cards = []
    for item in saved or ():
        try:
            cards.append(card_from_dict(item, keys, custom=True))
        except (CatalogError, KeyError, TypeError):
            continue
    return cards
