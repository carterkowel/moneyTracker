"""
Simulated spending for the live demo: one person in Vancouver with two Demo
Bank cards, spending the way people do. Groceries on weekends, coffee on
weekdays, bills on the same day each month, a summer trip, more shopping in
December, the odd refund, and a few new places every month.

Each month comes from its own fixed random seed, so a month always comes out
the same whatever day it's made on. A statement downloaded today holds the
same transactions the sandbox would have had.

Only the date range depends on today: the demo shows the last 18 months.
"""
import calendar
import datetime as dt
import functools
import math
import random
import string
import zlib
from dataclasses import dataclass

from . import merchants as m

VERSION = 4  # change when the generator or the merchant names change, so the demo's starting data is made again
MONTHS_SHOWN = 18

EVERYDAY = "demo_everyday"
GROCERY = "demo_grocery"
CARDS = {EVERYDAY: "Demo Everyday Visa", GROCERY: "Demo Grocery Mastercard"}

# The two cards for the card comparison, in card_catalog.json's format. Made up.
CATALOG_CARDS = (
    {"id": EVERYDAY, "name": "Demo Bank Everyday Visa", "short": "Demo Everyday Visa", "issuer": "Demo Bank",
     "network": "visa", "annual_fee": 0, "base": 1, "summary": "1% on everything",
     "notes": ["A made-up card, for the demo."]},
    {"id": GROCERY, "name": "Demo Bank Grocery Mastercard", "short": "Demo Grocery Mastercard",
     "issuer": "Demo Bank", "network": "mastercard", "annual_fee": 0, "base": 0.5,
     "tiers": [{"categories": ["groceries"], "rate": 2, "cap": 400, "per": "month"}],
     "summary": "2% groceries on the first $400 a month; 0.5% the rest",
     "notes": ["A made-up card, for the demo."]},
)

# The demo's starting budgets, in dollars a month, near what the person spends,
# and the days of the trips in merchants.TRIPS that they spent money on while away
BUDGETS = {m.RESTAURANTS: 400, m.GROCERIES: 650, m.SHOPPING: 350, m.RIDES: 100}
TRIP_DAYS = (("Whistler weekend", (2, 14), (2, 15)), ("Seattle", (7, 10), (7, 13)))

# Which card the person reaches for: the grocery card at the grocery store,
# mostly, and now and then at a restaurant; the everyday card otherwise
GROCERY_CARD_SHARE = {m.GROCERIES: 0.85, m.RESTAURANTS: 0.08}

# Busier months: (category or None for all) -> (more purchases, bigger purchases)
SEASONS = {
    11: {m.SHOPPING: (1.5, 1.1)},                                      # Black Friday
    12: {m.SHOPPING: (2.2, 1.25), m.RESTAURANTS: (1.15, 1.1), m.MISC: (1.3, 1.0)},
    7: {m.RESTAURANTS: (1.1, 1.0)},
    8: {m.RESTAURANTS: (1.1, 1.0), m.FUN: (1.3, 1.0)},
    1: {m.SHOPPING: (0.6, 1.0), m.RESTAURANTS: (0.85, 1.0)},           # after the holidays
}
REFUND_CHANCE = 0.5     # a month has a refund this often
# New places each month: some whose name says what they are, and in each half
# of the month a couple whose name doesn't, so every statement brings a few
# for the categorizer to ask about
NEW_PLACES = (1, 3)
UNCLEAR_PER_HALF = 2


@dataclass(frozen=True)
class Transaction:
    date: dt.date
    description: str
    amount: float  # purchases positive; refunds and payments negative
    card: str
    category: str  # the true category, or None for a payment
    kind: str = "purchase"  # purchase, refund or payment


def _rng(*parts):
    return random.Random("moneytracker-demo-" + "-".join(str(p) for p in (VERSION, *parts)))


def _poisson(rng, mean):
    """How many times something happens in a month, given how often it happens on average."""
    if mean <= 0:
        return 0
    limit, k, p = math.exp(-mean), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def _store_numbers(description):
    """The one or two store numbers a merchant prints. Fixed per merchant, not per month."""
    rng = random.Random(zlib.crc32(description.encode()))
    return [str(rng.randint(10, 9999)).zfill(4) for _ in range(rng.choice((1, 1, 2)))]


def _describe(template, rng):
    description = rng.choice(template.split("|"))
    if "{n}" in description:
        numbers = _store_numbers(description)
        description = description.replace("{n}", numbers[0] if rng.random() < 0.75 else numbers[-1])
    if "{code}" in description:
        description = description.replace("{code}", "".join(rng.choice(string.ascii_uppercase + string.digits)
                                                            for _ in range(9)))
    return description


def _card(category, rng):
    return GROCERY if rng.random() < GROCERY_CARD_SHARE.get(category, 0.0) else EVERYDAY


def _day(year, month_number, weights, rng):
    days = calendar.monthrange(year, month_number)[1]
    by_day = [weights[dt.date(year, month_number, d).weekday()] for d in range(1, days + 1)]
    return dt.date(year, month_number, rng.choices(range(1, days + 1), weights=by_day)[0])


def _amount(median, spread, rng, factor=1.0):
    return max(1.0, round(median * factor * math.exp(spread * rng.gauss(0, 1)), 2))


@functools.lru_cache(maxsize=48)
def month(year, month_number):
    """
    Every transaction of one calendar month, payments included, in date order.
    The same month always gives the same transactions.

    Returns:
        tuple[Transaction]
    """
    rng = _rng(year, month_number)
    season = SEASONS.get(month_number, {})
    out = []

    for merchant in m.MERCHANTS:
        more, bigger = season.get(merchant.category, (1.0, 1.0))
        for _ in range(_poisson(rng, merchant.per_month * more)):
            day = _day(year, month_number, merchant.days, rng)
            out.append(Transaction(day, _describe(merchant.description, rng),
                                   _amount(merchant.median, merchant.spread, rng, bigger),
                                   _card(merchant.category, rng), merchant.category))

    for sub in m.SUBSCRIPTIONS:
        day = dt.date(year, month_number, min(sub.day, calendar.monthrange(year, month_number)[1]))
        out.append(Transaction(day, sub.description, sub.price(year, month_number), EVERYDAY, sub.category))

    for (trip_month, trip_day), items in m.TRIPS.items():
        if trip_month == month_number:
            for description, amount, category in items:
                out.append(Transaction(dt.date(year, month_number, trip_day), description, amount, EVERYDAY, category))

    out += _new_places(year, month_number, rng)

    if rng.random() < REFUND_CHANCE:
        shopping = [t for t in out if t.category == m.SHOPPING and t.kind == "purchase" and t.date.day < 22]
        if shopping:
            bought = rng.choice(sorted(shopping, key=lambda t: (t.date, t.description)))
            out.append(Transaction(bought.date + dt.timedelta(days=rng.randint(3, 6)), bought.description,
                                   -bought.amount, bought.card, bought.category, "refund"))

    # Paying off each card, early in the month
    for card, (low, high) in ((EVERYDAY, (1300, 2100)), (GROCERY, (350, 650))):
        out.append(Transaction(dt.date(year, month_number, 5), m.PAYMENT, -round(rng.uniform(low, high), 2),
                               card, None, "payment"))

    return tuple(sorted(out, key=lambda t: (t.date, t.card, t.description, t.amount)))


def _new_places(year, month_number, rng):
    days = calendar.monthrange(year, month_number)[1]
    picks = [(m.NEW_KINDS, rng.randint(1, days)) for _ in range(rng.randint(*NEW_PLACES))]
    for first, last in ((1, 15), (16, days)):
        picks += [(m.NEW_UNCLEAR_KINDS, rng.randint(first, last)) for _ in range(UNCLEAR_PER_HALF)]

    out = []
    for kinds, day in picks:
        kind, category, median = rng.choice(kinds)
        description = f"{rng.choice(m.NEW_PREFIXES)}{rng.choice(m.NEW_NAMES)} {kind} {rng.choice(m.NEW_CITIES)}"
        out.append(Transaction(dt.date(year, month_number, day), description,
                               _amount(median, 0.3, rng), _card(category, rng), category))
    return out


def _months(start, end):
    year, month_number = start.year, start.month
    while (year, month_number) <= (end.year, end.month):
        yield year, month_number
        year, month_number = (year + 1, 1) if month_number == 12 else (year, month_number + 1)


def transactions(start, end, card=None, payments=False):
    """
    The transactions from `start` to `end` (dates, both included).

    Args:
        card (str): Only this card's, or None for both.
        payments (bool): Include card payments, which a statement shows but
            the app leaves out.
    """
    return [t for year, month_number in _months(start, end) for t in month(year, month_number)
            if start <= t.date <= end and (card is None or t.card == card) and (payments or t.kind != "payment")]


def first_day(today):
    """The first day of the demo's data: the start of the month MONTHS_SHOWN months ago."""
    index = today.year * 12 + today.month - 1 - MONTHS_SHOWN
    return dt.date(index // 12, index % 12 + 1, 1)
