"""
Merchant names from the descriptions banks print, so the categorizer can
recognize one merchant across all its transactions:

    "SQ *JJ BEAN #23 VANCOUVER BC"     -> "JJ BEAN"
    "SAVE ON FOODS #2231 VANCOUVER BC" -> "SAVE ON FOODS"
    "AMZN MKTP CA*2K3L45ABC"           -> "AMZN MKTP CA"
    "UBER* EATS"                       -> "UBER EATS"

When unsure, the cleaner keeps words rather than risk cutting off part of a
name.

Then name() puts together the names one merchant goes by, from
config/merchant_aliases.json (chains) and merchant_aliases.json in your data
folder (your own shops, kept out of the repository):

    "AMZN MKTP CA*2K3L45ABC" -> "AMZN MKTP CA" -> "AMAZON"
    "COMPASS WEB BURNABY BC" -> "COMPASS WEB"  -> "COMPASS CARD"

A name can lead to another that is itself merged into a third; name()
follows it to the end. Names merged on the Settings page go in your file
(core/merging.py).
"""
import hashlib
import json
import os
import re
import unicodedata

from config import settings

# Bump when clean() or alias() changes, so the merchant names stored with
# your transactions are worked out again (core.db.fill_merchants). Changing
# an alias file does the same, through version().
VERSION = 4
MAX_HOPS = 5  # names merged into names merged into names...

ALIASES_FILE = os.path.join(settings.CONFIG_DIR, "merchant_aliases.json")
PERSONAL_ALIASES = "merchant_aliases.json"  # in settings.PERSONAL_DIR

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
TRAILING_NOISE = {"#", "-", "&"}
AFTER_STORE_NUMBER = {"STORE", "STR", "NO"}

# A purchase in another currency, as BMO prints it: "USD 12.50@1.3650 UBER TRIP"
FOREIGN = re.compile(r"^[A-Z]{3} ?[\d.,]+@[\d.,]+\s*")
# Processors as Scotiabank prints them, without a star: "TST-COPPER KETTLE", "LS BLUE FERN", "DD/DOORDASH"
BARE_PREFIX = re.compile(r"^(?:TST|LS|SQ|DD|SP)(?:\s*[-/]\s*|\s+)(?=\S)")
# A store number glued to the end of a name: "SHOPPERSDRUGMART1234", "CAMPUS FOOD-12345"
GLUED_NUMBER = re.compile(r"([A-Z][A-Z'&.-]*[A-Z])-?\d{3,}")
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
    text = FOREIGN.sub("", ascii_upper(description).strip())
    text = BARE_PREFIX.sub("", text).replace("#", " #")
    text = _without_star(text)
    text = re.sub(r"^\s*#\s*\d+\s+", "", text)  # a store number in front: "#412 SPORT CHEK"
    tokens = [t for t in (_tidy(tok) for tok in re.split(r"[\s/\\|,;:()\[\]{}]+", text)) if t]

    # A number after the name starts the store number, phone or reference, and
    # everything after it is location
    cut = False
    seen_word = False
    for i, token in enumerate(tokens):
        glued = GLUED_NUMBER.fullmatch(token)
        if glued and len(re.sub(r"[^A-Z]", "", glued.group(1))) >= 4:
            tokens, cut = tokens[:i] + [glued.group(1)], True
            break
        if seen_word and any(c.isdigit() for c in token):
            tokens, cut = tokens[:i], True
            break
        if any(c.isalpha() for c in token):
            seen_word = True

    if not cut and len(tokens) >= 2 and tokens[-1] in REGIONS:
        tokens = _drop_city(tokens[:-1])

    while len(tokens) > 1 and (tokens[-1] in TRAILING_NOISE or (cut and tokens[-1] in AFTER_STORE_NUMBER)):
        tokens.pop()
    return " ".join(tokens)


SHOUTED = re.compile(r"[A-Za-z][A-Za-z']*")


def display(name):
    """
    A cleaned merchant name in ordinary capitals: 'SAVE ON FOODS' -> 'Save On Foods'.
    Words without vowels, such as initials ('JJ BEAN') and 'A&W', stay as they are.
    """
    def fix(match):
        word = match.group()
        if not re.search(r"[AEIOUY]", word, re.IGNORECASE):
            return word
        return word[0].upper() + word[1:].lower()
    return SHOUTED.sub(fix, name or "")


# ---------- Names one merchant goes by ----------

_loaded = {}  # (path, modified, size) of each alias file -> (exact, prefixes, fingerprint)


def alias_files():
    """The alias files in use: the repository's, then yours (not in the demo)."""
    files = [ALIASES_FILE]
    if not settings.DEMO_MODE:
        files.append(os.path.join(settings.PERSONAL_DIR, PERSONAL_ALIASES))
    return [f for f in files if os.path.isfile(f)]


def _aliases():
    """
    The alias files, read again when one changes: ({key: name}, [(key prefix,
    name)] longest first, fingerprint). Yours are read last, so they win.
    A name merged into another reads as that one even where it's also listed
    with names of its own: those then lead to it, and on to the other.
    """
    files = alias_files()
    stamp = tuple((f, os.path.getmtime(f), os.path.getsize(f)) for f in files)
    if stamp not in _loaded:
        exact, own, prefixes, digest = {}, {}, [], hashlib.sha1()
        for path in files:
            with open(path, "rb") as f:
                raw = f.read()
            try:
                names = json.loads(raw)["names"]
            except (ValueError, KeyError, TypeError) as e:
                print(f"[moneyTracker] Couldn't read the merchant names in {path} ({e}), so they aren't used.")
                continue
            digest.update(raw)
            for canonical, variants in names.items():
                canonical = ascii_upper(canonical).strip()
                own[key(canonical)] = canonical
                for variant in variants:
                    if variant.endswith("*"):
                        prefixes.append((key(variant[:-1]), canonical))
                    else:
                        exact[key(variant)] = canonical
        for k, canonical in own.items():
            exact.setdefault(k, canonical)
        prefixes.sort(key=lambda p: len(p[0]), reverse=True)
        _loaded.clear()
        _loaded[stamp] = (exact, prefixes, digest.hexdigest()[:12])
    return _loaded[stamp]


def alias(cleaned):
    """
    A cleaned name as the alias files spell it. Names match ignoring case,
    apostrophes, '&' and dots; one ending in * matches every name that starts
    with it.
    """
    if not cleaned:
        return cleaned
    exact, prefixes, _ = _aliases()
    seen, current = {key(cleaned)}, cleaned
    for _ in range(MAX_HOPS):
        k = key(current)
        found = exact.get(k) or next((canonical for prefix, canonical in prefixes if prefix and k.startswith(prefix)),
                                     None)
        if found is None or key(found) in seen:
            return found or current  # the end of the chain, or a loop: stop at the last new name
        seen.add(key(found))
        current = found
    return current


def name(description):
    """The merchant of a transaction description: clean(), then alias()."""
    return alias(clean(description))


def version():
    """Changes when clean() or an alias file does, so stored merchant names are worked out again."""
    return f"{VERSION}:{_aliases()[2]}"
