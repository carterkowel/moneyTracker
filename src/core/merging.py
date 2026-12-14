"""
Merging merchant names from the Settings page: banks print one shop several
ways ("SAFEWAY" and, with a stray letter, "DSAFEWAY"), and merging them makes
every transaction, past and future, use one name.

Merged names are saved in merchant_aliases.json in your data folder, the
file core/merchant.py reads, so they stay out of the repository. The demo
doesn't read that file, so merging is off there.

Also here: names that look like one merchant, to suggest merging, and the
pairs you've said aren't.
"""
import difflib
import json
import os
import re
import secrets

import pandas as pd

from config import settings
from core import db, merchant

NOT_SAME = "merchants_not_same"  # meta key: pairs of names you've said are different merchants
SUGGESTIONS = 12
MIN_PREFIX = 6       # a name that starts with another this long looks like it
MIN_SIMILAR = 8      # names this long that differ by a letter or two look alike
SIMILAR = 0.92


def path():
    return os.path.join(settings.PERSONAL_DIR, merchant.PERSONAL_ALIASES)


def _require_personal():
    if settings.DEMO_MODE:
        raise PermissionError("Merging names saves them on the computer running the app, so it's off in the demo.")


def load():
    """Your merged names file: {'names': {name: [names merged into it]}, ...}. Empty if there's none."""
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except ValueError as e:
        raise ValueError(f"{path()} isn't valid JSON ({e}). Fix or remove it, then try again.") from None
    if not isinstance(data.get("names", {}), dict):
        raise ValueError(f"'names' in {path()} isn't a list of names. Fix or remove it, then try again.")
    data.setdefault("names", {})
    return data


def _save(data):
    os.makedirs(settings.PERSONAL_DIR, exist_ok=True)
    tmp = f"{path()}.{secrets.token_hex(4)}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path())


def _refresh():
    """Work out the merchant names stored with your transactions again. Returns how many changed."""
    with db.connect() as conn:
        return db.fill_merchants(conn)


def merged():
    """
    Your merged names, for the Settings page.

    Returns:
        list[tuple]: (name, [names merged into it], the name they show as),
        by the name they show as. That's the name itself, unless it's merged
        into another in turn.
    """
    names = load()["names"]
    out = [(name, list(variants), merchant.alias(name)) for name, variants in names.items() if variants]
    return sorted(out, key=lambda p: (p[2], p[0]))


def merge(names, into):
    """
    Make `names` read as `into` from now on, in every transaction.

    Returns:
        int: How many transactions' merchant names changed.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode.
    """
    _require_personal()
    into = " ".join(merchant.ascii_upper(into).split())
    if not merchant.key(into):
        raise ValueError("Enter the name to merge them into.")
    if len(into) > 60:
        raise ValueError("Keep the name to 60 characters or fewer.")
    target = merchant.key(into)
    names = list(dict.fromkeys(n for n in (" ".join(merchant.ascii_upper(n).split()) for n in names or [])
                               if merchant.key(n) and merchant.key(n) != target))
    if not names:
        raise ValueError("Choose the names to merge, other than the one they become.")
    moving = {merchant.key(n) for n in names}

    data = load()
    table = data["names"]
    for canonical in list(table):
        # The name merged into stays a name of its own, and each name moves to it from anywhere else
        table[canonical] = [v for v in table[canonical] if v.endswith("*") or
                            merchant.key(v) not in moving | {target}]
        if not table[canonical] and merchant.key(canonical) != target:
            del table[canonical]
    home = next((c for c in table if merchant.key(c) == target), into)
    table.setdefault(home, [])
    table[home] += [n for n in names if merchant.key(n) not in {merchant.key(v) for v in table[home]}]
    _save(data)
    return _refresh()


def unmerge(name, variant):
    """
    Stop reading `variant` as `name`.

    Returns:
        int: How many transactions' merchant names changed.
    """
    _require_personal()
    data = load()
    table = data["names"]
    home = next((c for c in table if merchant.key(c) == merchant.key(name)), None)
    if home is None:
        raise ValueError(f"'{name}' has no names merged into it.")
    table[home] = [v for v in table[home] if merchant.key(v) != merchant.key(variant)]
    if not table[home]:
        del table[home]
    _save(data)
    return _refresh()


# ---------- Names that look like one merchant ----------

def _letters(name):
    return re.sub(r"[^A-Z0-9]", "", merchant.ascii_upper(name))


def _pair_key(a, b):
    return sorted([merchant.key(a), merchant.key(b)])


def look_alike(a, b):
    """
    Whether two merchant names look like one merchant: the same letters
    ("EVO CARSHARE", "EVOCARSHARE"), one with a stray first letter
    ("DSAFEWAY"), one cut short ("STARBUCKS COFF"), or a letter or two apart.
    """
    x, y = sorted((_letters(a), _letters(b)), key=len)
    if not x or x == y:
        return bool(x)
    if len(y) == len(x) + 1 and y[1:] == x and len(x) >= 5:
        return True
    if y.startswith(x) and len(x) >= MIN_PREFIX:
        return True
    return len(x) >= MIN_SIMILAR and difflib.SequenceMatcher(None, x, y).ratio() >= SIMILAR


def suggestions(counts, not_same=(), limit=SUGGESTIONS):
    """
    Pairs of names that look like one merchant, the busiest first.

    Args:
        counts (pd.Series): Transactions per merchant name.
        not_same: Pairs you've said are different, from not_same_pairs().

    Returns:
        list[tuple]: (name kept, name merged into it, transactions of both).
            The name kept is the one with more transactions.
    """
    dismissed = {tuple(pair) for pair in not_same}
    names = [n for n in counts.index if isinstance(n, str) and len(_letters(n)) >= 4]
    blocks = {}
    for name in names:
        letters = _letters(name)
        for start in {letters[:4], letters[1:5]}:  # the second catches a stray first letter
            blocks.setdefault(start, []).append(name)
    pairs = {}
    for block in blocks.values():
        for i, a in enumerate(block):
            for b in block[i + 1:]:
                pair = tuple(_pair_key(a, b))
                if a == b or pair in pairs or pair in dismissed or not look_alike(a, b):
                    continue
                keep, other = sorted((a, b), key=lambda n: (-counts[n], len(n), n))
                pairs[pair] = (keep, other, int(counts[a] + counts[b]))
    return sorted(pairs.values(), key=lambda p: (-p[2], p[0]))[:limit]


def not_same_pairs():
    """Pairs of names you've said are different merchants."""
    with db.connect() as conn:
        return [tuple(p) for p in db.get_meta(conn, NOT_SAME, [])]


def mark_not_same(a, b):
    """Stop suggesting that two names are one merchant."""
    _require_personal()
    with db.connect() as conn:
        pairs = db.get_meta(conn, NOT_SAME, [])
        pair = _pair_key(a, b)
        if pair not in pairs:
            db.set_meta(conn, NOT_SAME, [*pairs, pair])


def merchant_counts():
    """Transactions per merchant name, most first."""
    with db.connect() as conn:
        df = pd.read_sql_query(
            "SELECT merchant, COUNT(*) AS n FROM transactions WHERE merchant IS NOT NULL AND merchant != '' "
            "GROUP BY merchant ORDER BY n DESC, merchant", conn)
    return df.set_index("merchant")["n"]
