"""
Merchant names from the descriptions banks print, so the categorizer can
recognize one merchant across all its transactions:

    "SQ *JJ BEAN #23 VANCOUVER BC"     -> "JJ BEAN"
    "SAVE ON FOODS #2231 VANCOUVER BC" -> "SAVE ON FOODS"
    "AMZN MKTP CA*2K3L45ABC"           -> "AMZN MKTP CA"
    "UBER* EATS"                       -> "UBER EATS"

When unsure, the cleaner keeps words rather than risk cutting off part of a
name.
"""
import re
import unicodedata

# Payment processors that print their own name, then "*", then the merchant's
PROCESSORS = {
    "SQ", "SQU", "TST", "PAYPAL", "PP", "SP", "FS", "LS", "DD", "IC", "CKO", "PY", "ZTL", "PAR", "SUMUP", "IZ", "EB",
}

# Provinces and the US states a Canadian statement is likely to show. CA, CO,
# IN, ME and a few others are left out: they're too often part of a name.
REGIONS = {
    "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
    "WA", "OR", "ID", "MT", "NV", "AZ", "UT", "NY", "NJ", "TX", "FL", "IL", "MI", "MN", "MO", "GA", "NC", "SC",
    "TN", "VA", "MD", "CT", "RI", "VT", "NH", "WI", "IA", "KS", "KY", "NE", "NM", "ND", "SD", "WV", "WY", "AL",
    "AK", "AR", "MS", "DC",
}

# Places dropped from the end of a description when a province or state follows them
CITIES = """
VANCOUVER, NORTH VANCOUVER, WEST VANCOUVER, BURNABY, RICHMOND, SURREY, COQUITLAM, PORT COQUITLAM, PORT MOODY,
NEW WESTMINSTER, DELTA, TSAWWASSEN, LADNER, LANGLEY, MAPLE RIDGE, PITT MEADOWS, WHITE ROCK, ABBOTSFORD,
CHILLIWACK, MISSION, HOPE, SQUAMISH, WHISTLER, PEMBERTON, HORSESHOE BAY, BOWEN ISLAND, GIBSONS, SECHELT,
VICTORIA, SAANICH, LANGFORD, COLWOOD, SIDNEY, DUNCAN, NANAIMO, PARKSVILLE, QUALICUM BEACH, COURTENAY, COMOX,
CAMPBELL RIVER, TOFINO, UCLUELET, KELOWNA, WEST KELOWNA, KAMLOOPS, PENTICTON, VERNON, SALMON ARM, OSOYOOS,
OLIVER, SUMMERLAND, REVELSTOKE, GOLDEN, NELSON, FERNIE, CRANBROOK, INVERMERE, PRINCE GEORGE, HARRISON HOT SPRINGS,
CALGARY, EDMONTON, BANFF, CANMORE, JASPER, LAKE LOUISE, RED DEER, LETHBRIDGE,
TORONTO, NORTH YORK, SCARBOROUGH, ETOBICOKE, MISSISSAUGA, BRAMPTON, MARKHAM, VAUGHAN, RICHMOND HILL, OAKVILLE,
BURLINGTON, HAMILTON, OTTAWA, KINGSTON, KITCHENER, WATERLOO, GUELPH, WINDSOR, NIAGARA FALLS,
MONTREAL, LAVAL, QUEBEC, GATINEAU, WINNIPEG, REGINA, SASKATOON, HALIFAX, DARTMOUTH, MONCTON, FREDERICTON,
CHARLOTTETOWN, ST JOHNS, WHITEHORSE, YELLOWKNIFE,
SEATTLE, BELLEVUE, REDMOND, TACOMA, EVERETT, OLYMPIA, SPOKANE, BELLINGHAM, BLAINE, FERNDALE, LYNDEN,
POINT ROBERTS, ANACORTES, FRIDAY HARBOR, PORTLAND, SAN FRANCISCO, LOS ANGELES, SAN DIEGO, SAN JOSE, LAS VEGAS,
NEW YORK, BROOKLYN, CHICAGO, BOSTON, HONOLULU, ORLANDO, MIAMI, DENVER, PHOENIX, AUSTIN, DALLAS, HOUSTON,
ATLANTA, WASHINGTON
"""
CITY_WORDS = sorted(
    (tuple(city.split()) for city in (c.strip() for c in CITIES.split(",")) if city),
    key=len, reverse=True,
)

# Words left dangling once a store number is cut off: "7-ELEVEN STORE 1234" -> "7-ELEVEN"
TRAILING_NOISE = {"STORE", "STR", "NO", "#", "-", "&"}
DANGLING = {"OF", "THE", "AND", "AT", "DE", "LA"}  # a cleaned name never ends on these


def ascii_upper(text):
    """Uppercase, with accents removed: 'Café' -> 'CAFE'."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).upper()


def key(name):
    """A merchant name reduced to letters, digits and single spaces, for comparing: "MCDONALD'S" -> 'MCDONALDS'."""
    return " ".join(re.sub(r"['’&]", "", ascii_upper(name)).replace(".", " ").split()) if name else ""


def words(text):
    """
    Lowercase words for whole-word matching: accents removed, apostrophes and
    '&' dropped ("MCDONALD'S" -> 'mcdonalds', 'A&W' -> 'aw'), other
    punctuation turned into spaces.
    """
    text = re.sub(r"['’&]", "", ascii_upper(text).lower())
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _without_star(text):
    """Deal with "PREFIX*REST": drop a processor's prefix, or a reference code after the merchant."""
    for _ in range(2):
        parts = re.split(r"\s*\*+\s*", text, maxsplit=1)
        if len(parts) < 2:
            break
        head, tail = parts[0].strip(), parts[1].strip()
        if not head:
            text = tail
        elif head in PROCESSORS:
            text = tail
        else:
            # "UBER* EATS" -> "UBER EATS"; "AMZN MKTP CA*2K3L45" -> "AMZN MKTP CA"
            first = tail.split()[0] if tail.split() else ""
            text = f"{head} {first}" if first and not any(c.isdigit() for c in first) else head
    return text


def _tidy(token):
    """A token with odd characters removed and punctuation trimmed from its ends. "&" on its own stays: "MEAT & BREAD"."""
    token = re.sub(r"[^A-Z0-9&'.#-]", "", token)
    return token if token == "&" else token.strip("-.#&'")


def _drop_city(tokens):
    plain = [key(t) for t in tokens]
    for city in CITY_WORDS:
        n = len(city)
        if len(tokens) > n and tuple(plain[-n:]) == city:
            kept = tokens[:-n]
            return tokens if kept[-1] in DANGLING else kept
    return tokens


def clean(description):
    """
    The merchant's name from a transaction description: payment-processor
    prefixes, store numbers, reference codes and the trailing city and
    province removed. Uppercase, like the statement. Empty if there's nothing
    left.
    """
    text = ascii_upper(description).replace("#", " #")
    text = _without_star(text)
    tokens = [t for t in (_tidy(tok) for tok in re.split(r"[\s/\\|,;:()\[\]{}]+", text)) if t]

    # A number after the name starts the store number, phone or reference, and
    # everything after it is location
    cut = False
    seen_word = False
    for i, token in enumerate(tokens):
        if seen_word and any(c.isdigit() for c in token):
            tokens, cut = tokens[:i], True
            break
        if any(c.isalpha() for c in token):
            seen_word = True

    if not cut and len(tokens) >= 2 and tokens[-1] in REGIONS:
        tokens = _drop_city(tokens[:-1])

    while len(tokens) > 1 and tokens[-1] in TRAILING_NOISE:
        tokens.pop()
    return " ".join(tokens)
