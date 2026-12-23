"""
Transactions that are in your data twice: the same purchase from two
statements that overlap, printed differently each time ("COMPASS CARD" in one
download, "COMPASS WEB BURNABY BC" in the next).

The import check (repo._duplicates) keeps new copies out. This finds the ones
already in, such as those carried over from the old root.csv. From src/:

    python -m core.duplicates            lists them
    python -m core.duplicates --remove   backs up your data, then removes them

Only transactions with the same date, amount and card can be copies of each
other. Within one such set there are two accounts of what you bought:
- root.csv's. It doesn't record which statement a transaction came from, so
  names decide. Names that look alike ("EVO CAR SHARE" and "EVOCARSHARE") are
  one purchase printed two ways, and the commonest spelling says how many
  times it was bought. Names that don't ("JJ BEAN" and "PHO HOA") are
  different purchases.
- An imported statement's, which lists every purchase on the card that day.
Whichever account has more purchases is kept whole, root.csv's on a tie, and
the other is removed. Keeping one account whole means removing the copies
leaves nothing that looks like a copy, so running this again finds none.

When a copy has a category you set yourself, the transaction kept takes it,
and its note if the one kept has none.

The sets left alone are listed for checking by hand, on the Settings page or
here. Once you've marked a set as different purchases, it isn't listed again;
if it's one purchase, keep_one() keeps one of its transactions.
"""
import argparse
import re
import sys

import pandas as pd

from config import settings
from core import db, fmt
from core.parsers.common import card_label

KEEP_FIRST = {"manual": 0, "legacy": 1, "rule": 2, "memory": 3, "model": 4, "seed": 5}
SHARED_START = 3  # names whose first letters match this far look alike
LABEL = ("category", "category_source", "confidence", "reason")
CHECKED = "duplicates_checked"  # meta key: sets left alone that you've checked


def _letters(name):
    return re.sub(r"[^A-Z0-9]", "", str(name).upper())


def alike(a, b):
    """Whether two merchant names look like one shop, printed two ways."""
    a, b = _letters(a), _letters(b)
    if a == b:
        return True
    if min(len(a), len(b)) < SHARED_START:
        return False
    return a in b or b in a or a[:SHARED_START] == b[:SHARED_START]


def _clusters(names):
    """Names grouped so that each name looks like at least one other in its group."""
    clusters = []
    for name in names:
        home = next((c for c in clusters if any(alike(name, other) for other in c)), None)
        if home is None:
            clusters.append([name])
        else:
            home.append(name)
    return clusters


def _rank(source):
    """Lower is better: a category you set beats the old CSV's, which beats a guess."""
    return KEEP_FIRST.get(source, len(KEEP_FIRST))


def _ranked(rows):
    """Rows labeled by you first, then the oldest."""
    return rows.assign(rank=rows["category_source"].map(_rank)).sort_values(["rank", "id"])


def _old_account(old):
    """(kept, copies) among rows from root.csv: in each set of alike names, the rows of the commonest one."""
    kept, copies = [], []
    for names in _clusters(old["name"].unique()):
        rows = _ranked(old[old["name"].isin(names)])
        counts = rows["name"].value_counts()
        name = next(n for n in rows["name"] if counts[n] == counts.max())  # on a tie, the best labeled
        kept.append(rows[rows["name"] == name])
        copies.append(rows[rows["name"] != name])
    return kept, copies


def _split(group):
    """(kept, copies, old_kept_sets): DataFrames of one date, amount and card."""
    empty = group.iloc[:0]
    old, new = group[group["import_id"].isna()], group[group["import_id"].notna()]
    old_kept, old_copies = _old_account(old) if len(old) else ([], [])
    new_kept, new_copies = empty, empty
    if len(new):
        sizes = new.groupby("import_id").size()
        top = sizes[sizes == sizes.max()].index.min()
        new_kept, new_copies = new[new["import_id"] == top], new[new["import_id"] != top]

    if old_kept and sum(len(k) for k in old_kept) >= len(new_kept):
        kept, copies = pd.concat(old_kept), pd.concat([*old_copies, new])
    else:
        kept, copies, old_kept = new_kept, pd.concat([*old_copies, *old_kept, new_copies]) if len(old) else new_copies, []
    return _ranked(kept), _ranked(copies), old_kept


def _candidates(conn):
    df = pd.read_sql_query(
        "SELECT id, date, amount_cents, card, COALESCE(NULLIF(merchant, ''), description_raw) AS name, "
        "category_source, import_id FROM transactions", conn)
    key = ["date", "amount_cents", "card"]
    return df[df.groupby(key)["id"].transform("size") > 1].groupby(key, sort=True)


def find(conn):
    """
    The copies in your data.

    Returns:
        pd.DataFrame: One row per copy: id, date, amount (dollars), card, name,
        same_as (the name of the transaction kept in its place) and kept_id
        (that transaction's id).
    """
    out = []
    for _, group in _candidates(conn):
        kept, copies, _ = _split(group)
        for i, row in enumerate(copies.itertuples()):
            partner = kept.iloc[i % len(kept)]
            out.append({"id": int(row.id), "date": row.date, "amount": row.amount_cents / 100, "card": row.card,
                        "name": row.name, "same_as": partner["name"], "kept_id": int(partner["id"])})
    return pd.DataFrame(out, columns=["id", "date", "amount", "card", "name", "same_as", "kept_id"])


def set_key(date, amount, card):
    """What marks a set as checked: its date, amount in cents and card."""
    return f"{date}|{int(round(amount * 100))}|{card}"


def left_alone(conn, include_checked=False):
    """
    Sets of one date, amount and card from root.csv whose names don't look
    alike, kept as different purchases. For checking by hand; the ones
    you've marked as checked are left out unless include_checked.

    Returns:
        list[tuple]: (date, amount, card, [names]).
    """
    checked = set(db.get_meta(conn, CHECKED, []))
    out = []
    for (date, cents, card), group in _candidates(conn):
        _, _, old_kept = _split(group)
        if len(old_kept) > 1 and (include_checked or set_key(date, cents / 100, card) not in checked):
            names = sorted(name for rows in old_kept for name in rows["name"])
            out.append((date, cents / 100, card, names))
    return out


def mark_checked(date, amount, card):
    """Stop listing a set left alone: you've checked that its purchases are different."""
    if settings.DEMO_MODE:
        raise PermissionError("The demo's data has no copies to check.")
    with db.connect() as conn:
        checked = db.get_meta(conn, CHECKED, [])
        key = set_key(date, amount, card)
        if key not in checked:
            db.set_meta(conn, CHECKED, [*checked, key])


def _delete_onto(conn, ids, partner):
    """
    Delete these transactions, each after giving the transaction kept in its
    place what's worth keeping: a category you set (when it outranks the
    kept one's), a note when the kept one has none, its tags, and its split
    when the kept one isn't split.

    Args:
        ids (list[int]): The transactions to delete.
        partner (dict): Each one's id -> the id of the transaction kept in its place.

    Returns:
        int: How many were deleted.
    """
    rows = {r["id"]: dict(r) for r in conn.execute(
        f"SELECT id, notes, {', '.join(LABEL)} FROM transactions WHERE id IN "
        f"({', '.join('?' * len(ids))}) OR id IN ({', '.join('?' * len(partner)) or 'NULL'})",
        (*ids, *partner.values()))}
    gone = set(ids)
    for copy in sorted(ids, key=lambda i: _rank(rows.get(i, {}).get("category_source"))):
        keep = partner.get(copy)
        if keep is None or keep in gone or copy not in rows:
            continue
        mine, theirs = rows[copy], rows[keep]
        if _rank(mine["category_source"]) < _rank(theirs["category_source"]):
            theirs.update({k: mine[k] for k in LABEL})
            conn.execute(f"UPDATE transactions SET {', '.join(k + ' = ?' for k in LABEL)} WHERE id = ?",
                         (*(mine[k] for k in LABEL), keep))
        if (mine["notes"] or "").strip() and not (theirs["notes"] or "").strip():
            theirs["notes"] = mine["notes"]
            conn.execute("UPDATE transactions SET notes = ? WHERE id = ?", (mine["notes"], keep))
        # Tags go along, and a split if the one kept isn't split itself
        conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag) "
                     "SELECT ?, tag FROM transaction_tags WHERE transaction_id = ?", (keep, copy))
        if not conn.execute("SELECT 1 FROM splits WHERE transaction_id = ?", (keep,)).fetchone():
            conn.execute("UPDATE splits SET transaction_id = ? WHERE transaction_id = ?", (keep, copy))
    deleted = conn.executemany("DELETE FROM transactions WHERE id = ?", [(i,) for i in ids]).rowcount
    db.labels_changed(conn)
    return deleted


def remove(ids):
    """
    Back up the database, then delete these transactions. A category you set
    on one of them, a note, its tags and its split move to the transaction
    find() keeps in its place.

    Returns:
        int: How many were deleted.
    """
    if settings.DEMO_MODE:
        raise PermissionError("The demo's data has no copies to remove.")
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    db.backup("remove-duplicates")
    with db.connect() as conn:
        return _delete_onto(conn, ids, find(conn).set_index("id")["kept_id"].to_dict())


def one_purchase(conn, date, amount, card):
    """
    The transactions of one date, amount and card, the one keep_one() keeps
    first: a category you set beats the old CSV's, which beats a guess, then
    the oldest.

    Returns:
        pd.DataFrame: id, name and category_source.
    """
    rows = pd.read_sql_query(
        "SELECT id, COALESCE(NULLIF(merchant, ''), description_raw) AS name, category_source FROM transactions "
        "WHERE date = ? AND amount_cents = ? AND card = ?", conn, params=(date, int(round(amount * 100)), card))
    return _ranked(rows).drop(columns="rank").reset_index(drop=True)


def keep_one(date, amount, card):
    """
    A set left alone is one purchase after all: back up the database, keep
    one of its transactions (see one_purchase()) and delete the others. A
    category you set on one of them, a note, its tags and its split move to
    the one kept, as remove() does.

    Returns:
        int: How many were deleted.
    """
    if settings.DEMO_MODE:
        raise PermissionError("The demo's data has no copies to remove.")
    with db.connect() as conn:
        if len(one_purchase(conn, date, amount, card)) < 2:
            return 0
    db.backup("keep-one")
    with db.connect() as conn:
        ids = one_purchase(conn, date, amount, card)["id"].astype(int).tolist()
        kept, others = ids[0], ids[1:]
        return _delete_onto(conn, others, {other: kept for other in others})


def main(argv=None):
    parser = argparse.ArgumentParser(description="Find transactions that are in your data twice.")
    parser.add_argument("--remove", action="store_true", help="back up your data, then remove the copies")
    args = parser.parse_args(argv)
    if settings.DEMO_MODE:
        sys.exit("This works on your own data, not the demo's.")

    with db.connect() as conn:
        copies, others = find(conn), left_alone(conn)
    for row in copies.itertuples(index=False):
        print(f"{row.date}  {fmt.money(row.amount):>10}  {card_label(row.card):<22}  {row.name}"
              + ("" if row.name == row.same_as else f"  (same as {row.same_as})"))
    if len(copies):
        print(f"\n{fmt.plural(len(copies), 'transaction')} in your data twice, "
              f"{fmt.money(copies['amount'].sum())} in all.")
    else:
        print("Nothing is in your data twice.")
    if others:
        print("\nLeft alone, since the names look like different purchases. Check these by hand:")
        for date, amount, card, names in others:
            print(f"{date}  {fmt.money(amount):>10}  {card_label(card):<22}  {' / '.join(names)}")
        print("In Settings > Copies, mark each one as different purchases, or keep one if it's one purchase.")

    if args.remove and len(copies):
        print(f"\nRemoved {fmt.plural(remove(copies['id']), 'transaction')}. "
              f"The database from before is in {settings.BACKUP_DIR}.")
    elif len(copies):
        print("\nNothing was changed. Run again with --remove to remove them, or remove them in Settings > Copies.")


if __name__ == "__main__":
    main()
