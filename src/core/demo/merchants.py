"""
Where the demo's simulated person spends, written the way banks print it:
processor prefixes ("SQ *", "TST* "), store numbers, and the city and
province at the end. The generator turns these into transactions.

{n} in a description is a store number (each merchant has one or two
stores), and {code} a reference code that changes with every purchase.
"""
from dataclasses import dataclass

GROCERIES = "Groceries"
HEALTH = "Wellbeing/Health Care"
TRANSIT = "Transit"
RIDES = "Rides"
RESTAURANTS = "Restaurants"
TRAVEL = "Travel"
FUN = "Recreation/entertainment"
SHOPPING = "Shopping"
MISC = "Miscellaneous"

# How likely a purchase is on each day of the week, Monday first
ANY = (1, 1, 1, 1, 1, 1, 1)
WEEKDAY = (1.3, 1.3, 1.3, 1.3, 1.2, 0.4, 0.3)
WEEKEND = (0.5, 0.5, 0.6, 0.7, 1.0, 1.9, 1.6)
EVENING = (0.5, 0.6, 0.8, 1.0, 1.7, 1.7, 0.8)


@dataclass(frozen=True)
class Merchant:
    """A place visited now and then: about `per_month` times a month, spending around `median` dollars."""
    description: str  # or several, separated by "|", one picked per purchase
    category: str
    median: float
    spread: float  # how much amounts vary: the sigma of a log-normal
    per_month: float
    days: tuple = ANY


@dataclass(frozen=True)
class Subscription:
    """
    A charge on the same day every month, for the same amount. With
    `rises`, (month, dollars), the price goes up by that much every year in
    that month, counting from PRICES_FROM, so the demo always has a recent
    price increase to show, whatever year it is.
    """
    day: int
    description: str
    amount: float
    category: str
    rises: tuple = None

    def price(self, year, month):
        if not self.rises:
            return self.amount
        rise_month, step = self.rises
        rises = sum(1 for y in range(PRICES_FROM, year + 1) if (y, rise_month) <= (year, month))
        return round(self.amount + step * rises, 2)


PRICES_FROM = 2025  # subscription prices are `amount` before that year's rise


M = Merchant
MERCHANTS = (
    # Groceries, mostly on the grocery card
    M("SAFEWAY #{n} VANCOUVER BC", GROCERIES, 52, 0.45, 3.2, WEEKEND),
    M("SAVE ON FOODS #{n} VANCOUVER BC", GROCERIES, 61, 0.5, 1.8),
    M("NO FRILLS #{n} VANCOUVER BC", GROCERIES, 44, 0.45, 1.2, WEEKEND),
    M("T&T SUPERMARKET #{n} VANCOUVER BC", GROCERIES, 38, 0.5, 1.0, WEEKEND),
    M("COSTCO WHOLESALE W{n} BURNABY BC", GROCERIES, 168, 0.35, 0.6, WEEKEND),
    M("KIN'S FARM MARKET #{n} VANCOUVER BC", GROCERIES, 17, 0.5, 1.6, WEEKDAY),
    M("SQ *COBS BREAD KITSILANO VANCOUVER BC", GROCERIES, 11, 0.4, 1.4, WEEKEND),
    M("WHOLE FOODS MARKET #{n} VANCOUVER BC", GROCERIES, 36, 0.5, 0.5),
    M("H MART #{n} COQUITLAM BC", GROCERIES, 46, 0.5, 0.4, WEEKEND),
    M("FRESH ST MARKET #{n} VANCOUVER BC", GROCERIES, 29, 0.5, 0.5),

    # Restaurants and coffee
    M("STARBUCKS #{n} VANCOUVER BC", RESTAURANTS, 6.4, 0.3, 3.5, WEEKDAY),
    M("SQ *JJ BEAN #{n} VANCOUVER BC", RESTAURANTS, 5.6, 0.25, 4.0, WEEKDAY),
    M("SQ *MATCHSTICK COFFEE VANCOUVER BC", RESTAURANTS, 6.1, 0.3, 1.5, WEEKEND),
    M("TIM HORTONS #{n} VANCOUVER BC", RESTAURANTS, 4.9, 0.3, 1.5, WEEKDAY),
    M("MCDONALD'S #{n} VANCOUVER BC", RESTAURANTS, 12.5, 0.35, 0.8),
    M("A&W #{n} VANCOUVER BC", RESTAURANTS, 14.2, 0.3, 0.7),
    M("SUBWAY {n} VANCOUVER BC", RESTAURANTS, 13.8, 0.25, 0.8, WEEKDAY),
    M("CACTUS CLUB CAFE #{n} VANCOUVER BC", RESTAURANTS, 78, 0.35, 0.6, EVENING),
    M("TST* PHO THAI HOA VANCOUVER BC", RESTAURANTS, 24, 0.3, 0.9),
    M("TST* KINTARO RAMEN VANCOUVER BC", RESTAURANTS, 28, 0.3, 0.7, EVENING),
    M("SUSHI GARDEN #{n} BURNABY BC", RESTAURANTS, 34, 0.35, 0.7, EVENING),
    M("TST* MEAT & BREAD VANCOUVER BC", RESTAURANTS, 18, 0.25, 0.6, WEEKDAY),
    M("THE CAMBIE BAR AND GRILL VANCOUVER BC", RESTAURANTS, 42, 0.4, 0.6, EVENING),
    M("THE PINT PUBLIC HOUSE VANCOUVER BC", RESTAURANTS, 46, 0.4, 0.5, EVENING),
    M("BREKA BAKERY & CAFE VANCOUVER BC", RESTAURANTS, 9.5, 0.35, 1.0, WEEKEND),
    M("CHATIME #{n} VANCOUVER BC", RESTAURANTS, 7.2, 0.2, 0.8),
    M("DAIRY QUEEN #{n} VANCOUVER BC", RESTAURANTS, 8.5, 0.3, 0.3),
    M("UBER* EATS", RESTAURANTS, 36, 0.4, 2.0, EVENING),
    M("DOORDASH*CHIPOTLE TORONTO ON|DOORDASH*THAI BASIL TORONTO ON|DOORDASH*NANDOS TORONTO ON",
      RESTAURANTS, 34, 0.35, 1.0, EVENING),

    # Getting around (no car: transit pass, car share, the odd ride)
    M("EVO CAR SHARE VANCOUVER BC", RIDES, 19, 0.5, 2.0),
    M("LYFT *RIDE VANCOUVER BC", RIDES, 21, 0.4, 0.8, EVENING),
    M("UBER* TRIP", RIDES, 19, 0.45, 0.8, EVENING),
    M("PAYBYPHONE PARKING VANCOUVER BC", TRANSIT, 6.5, 0.4, 0.6),
    M("COMPASS AUTOLOAD VANCOUVER BC", TRANSIT, 20, 0.01, 0.3),

    # Shopping
    M("AMZN MKTP CA*{code}", SHOPPING, 34, 0.7, 2.0),
    M("LONDON DRUGS #{n} VANCOUVER BC", SHOPPING, 27, 0.6, 0.7),
    M("WINNERS #{n} VANCOUVER BC", SHOPPING, 44, 0.5, 0.4, WEEKEND),
    M("UNIQLO ROBSON VANCOUVER BC", SHOPPING, 58, 0.45, 0.3, WEEKEND),
    M("IKEA RICHMOND RICHMOND BC", SHOPPING, 96, 0.7, 0.15, WEEKEND),
    M("DOLLARAMA #{n} VANCOUVER BC", SHOPPING, 11, 0.5, 0.8),
    M("MEC VANCOUVER VANCOUVER BC", SHOPPING, 84, 0.6, 0.2, WEEKEND),
    M("INDIGO #{n} VANCOUVER BC", SHOPPING, 31, 0.45, 0.35, WEEKEND),
    M("CANADIAN TIRE #{n} VANCOUVER BC", SHOPPING, 39, 0.6, 0.35, WEEKEND),
    M("SEPHORA {n} VANCOUVER BC", SHOPPING, 45, 0.5, 0.2, WEEKEND),

    # Health
    M("SHOPPERS DRUG MART #{n} VANCOUVER BC", HEALTH, 24, 0.6, 1.4),
    M("BROADWAY PHYSIOTHERAPY VANCOUVER BC", HEALTH, 95, 0.05, 0.3, WEEKDAY),
    M("KITS DENTAL CENTRE VANCOUVER BC", HEALTH, 185, 0.3, 0.17, WEEKDAY),
    M("SQ *WEST COAST MASSAGE VANCOUVER BC", HEALTH, 110, 0.05, 0.2, WEEKEND),

    # Fun
    M("CINEPLEX #{n} VANCOUVER BC", FUN, 27, 0.4, 0.6, WEEKEND),
    M("TICKETMASTER CANADA TORONTO ON", FUN, 96, 0.5, 0.2),
    M("THE REC ROOM #{n} VANCOUVER BC", FUN, 38, 0.4, 0.2, EVENING),
    M("GROUSE MOUNTAIN RESORT NORTH VANCOUVER BC", FUN, 62, 0.3, 0.15, WEEKEND),
    M("STEAMGAMES.COM 4259522985 WA", FUN, 24, 0.6, 0.25),
    M("VANCOUVER AQUARIUM VANCOUVER BC", FUN, 45, 0.2, 0.08, WEEKEND),

    # Everything else
    M("CANADA POST #{n} VANCOUVER BC", MISC, 14, 0.6, 0.3, WEEKDAY),
    M("BCL #{n} VANCOUVER BC", MISC, 28, 0.5, 0.8, EVENING),
    M("PET VALU #{n} VANCOUVER BC", MISC, 42, 0.4, 0.4, WEEKEND),
    M("STAPLES #{n} VANCOUVER BC", MISC, 22, 0.6, 0.2),
)

S = Subscription
SUBSCRIPTIONS = (
    S(1, "FITNESS WORLD #12 VANCOUVER BC", 54.99, HEALTH),
    S(1, "COMPASS MONTHLY PASS VANCOUVER BC", 107.70, TRANSIT),
    S(3, "NETFLIX.COM", 18.99, FUN, rises=(10, 2.00)),
    S(9, "SPOTIFY", 11.99, FUN, rises=(4, 1.00)),
    S(12, "APPLE.COM/BILL 866-712-7753 ON", 3.99, MISC),
    S(14, "AMAZON.CA PRIME MEMBER AMAZON.CA ON", 9.99, SHOPPING),
    S(18, "FIDO MOBILE", 45.00, MISC),
    S(22, "ROGERS INTERNET", 85.00, MISC),
    S(27, "MOBI BY ROGERS VANCOUVER BC", 15.00, TRANSIT),
)

# Trips, by (month, day): a summer week in Seattle and a ski weekend in February,
# each booked ahead, and a flight home for the holidays.
TRIPS = {
    (1, 20): [("PAN PACIFIC WHISTLER WHISTLER BC", 486.00, TRAVEL)],
    (2, 14): [("WHISTLER BLACKCOMB WHISTLER BC", 189.00, FUN), ("EVO CAR SHARE VANCOUVER BC", 96.40, RIDES),
              ("TST* BRAD'S SPORTS BAR WHISTLER BC", 58.20, RESTAURANTS)],
    (2, 15): [("SQ *PURE BREAD WHISTLER BC", 14.75, RESTAURANTS), ("ARAXI RESTAURANT WHISTLER BC", 132.60, RESTAURANTS)],
    (5, 18): [("AMTRAK .COM 7012345 WASHINGTON DC", 142.00, TRAVEL)],
    (6, 2): [("AIRBNB * HM8Q2K5T9Z SAN FRANCISCO CA", 812.40, TRAVEL)],
    (7, 10): [("SQ *STORYVILLE COFFEE SEATTLE WA", 9.80, RESTAURANTS), ("TST* PIKE PLACE CHOWDER SEATTLE WA", 31.50, RESTAURANTS),
              ("KING COUNTY METRO SEATTLE WA", 8.25, TRANSIT)],
    (7, 11): [("SEATTLE ART MUSEUM SEATTLE WA", 42.10, FUN), ("TAMARIND TREE SEATTLE WA", 74.30, RESTAURANTS),
              ("DICK'S DRIVE-IN SEATTLE WA", 15.60, RESTAURANTS)],
    (7, 12): [("REI #11 SEATTLE WA", 118.90, SHOPPING), ("SQ *GOLDEN GARDENS CAFE SEATTLE WA", 22.40, RESTAURANTS),
              ("KING COUNTY METRO SEATTLE WA", 8.25, TRANSIT)],
    (7, 13): [("TST* THE PINK DOOR SEATTLE WA", 96.80, RESTAURANTS), ("ELLIOTT BAY BOOK CO SEATTLE WA", 36.20, SHOPPING)],
    (10, 28): [("AIR CANADA 0142371198834 WINNIPEG MB", 486.30, TRAVEL)],
}

# Each month brings a few places never seen before, named from these parts so
# the categorizer has to work them out: a name, then a word saying what it is.
NEW_NAMES = (
    "BLUE FERN", "COPPER KETTLE", "LITTLE FOX", "NORTH SHORE", "CEDAR", "HARBOUR", "GOLDEN HOUR", "RED DOOR",
    "TWO RIVERS", "MAPLE", "MAIN STREET", "FRASER", "WILLOW", "SUNNY SIDE", "OLD TOWN", "PACIFIC", "WEST END",
    "MOUNT PLEASANT", "LAUREL", "BIRCH", "OTTER", "RAVEN", "SPARROW", "LANTERN", "COBALT", "JUNIPER", "SAGE",
    "HAZEL", "TIDEWATER", "ORCHARD", "MOSS", "FIELDSTONE", "ROWAN", "ALDER", "MERIDIAN", "NORTHERN", "LUMEN",
    "KESTREL", "BRIGHTWATER", "SEABIRD",
)
NEW_KINDS = (
    ("RAMEN", RESTAURANTS, 24), ("TAQUERIA", RESTAURANTS, 22), ("PIZZERIA", RESTAURANTS, 31),
    ("DUMPLING HOUSE", RESTAURANTS, 27), ("BISTRO", RESTAURANTS, 48), ("COFFEE", RESTAURANTS, 6),
    ("KITCHEN", RESTAURANTS, 33), ("NOODLE BAR", RESTAURANTS, 21), ("SUSHI", RESTAURANTS, 29),
    ("CERAMICS", SHOPPING, 48), ("BOOKS", SHOPPING, 29), ("VINTAGE", SHOPPING, 38), ("OUTFITTERS", SHOPPING, 64),
    ("PLANT SHOP", SHOPPING, 33), ("HOME GOODS", SHOPPING, 41),
    ("PHYSIOTHERAPY", HEALTH, 95), ("DENTAL", HEALTH, 160), ("PHARMACY", HEALTH, 23),
    ("CLIMBING", FUN, 22), ("KARAOKE", FUN, 36), ("CINEMA", FUN, 16), ("BOWLING", FUN, 28),
    ("FARM MARKET", GROCERIES, 24), ("GROCERY", GROCERIES, 31),
)
# Names that don't say what the place is, which the categorizer has to ask about
NEW_UNCLEAR_KINDS = (
    ("STUDIO", FUN, 30), ("& CO", SHOPPING, 45), ("HOUSE", RESTAURANTS, 35), ("SOCIAL", RESTAURANTS, 40),
    ("SUPPLY", SHOPPING, 38), ("COLLECTIVE", SHOPPING, 42), ("PROVISIONS", GROCERIES, 26),
    ("WELLNESS", HEALTH, 70), ("COMPANY", MISC, 30), ("LAB", FUN, 25), ("ATELIER", SHOPPING, 55),
    ("MERCANTILE", SHOPPING, 36), ("TABLE", RESTAURANTS, 52), ("ROOM", FUN, 34),
)
NEW_PREFIXES = ("", "", "SQ *", "TST* ")
NEW_CITIES = ("VANCOUVER BC", "VANCOUVER BC", "VANCOUVER BC", "BURNABY BC", "NORTH VANCOUVER BC")

PAYMENT = "PAYMENT RECEIVED - THANK YOU"
