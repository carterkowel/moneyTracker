"""
Splitting a transaction across categories: a Costco trip that was part
groceries and part shopping, or a dinner your friends paid you back for part
of. Each part has a category, or none when it was paid back; the parts add
up to the transaction. Totals count the parts, and leave the paid-back ones
out (db.spending_sql).

The transaction keeps the category of its biggest part, so the categorizer
still learns something about the merchant from it.
"""
from core import db, repo
from core.fmt import money

PAID_BACK = "Paid back"   # a part with no category: not your spending
MAX_PARTS = 10
SPLIT_REASON = "Split"


def parts(transaction_id):
    """A transaction's parts, in order: dicts with category (None if paid back), amount (dollars) and note."""
    with db.connect() as conn:
        rows = conn.execute("SELECT category, amount_cents, note FROM splits WHERE transaction_id = ? ORDER BY id",
                            (int(transaction_id),)).fetchall()
    return [{"category": r["category"], "amount": r["amount_cents"] / 100, "note": r["note"]} for r in rows]


def all_parts():
    """{transaction id: [(category or None, cents), ...]} for every split transaction."""
    out = {}
    with db.connect() as conn:
        for row in conn.execute("SELECT transaction_id, category, amount_cents FROM splits ORDER BY id"):
            out.setdefault(row[0], []).append((row[1], row[2]))
    return out


def describe(found):
    """'Groceries $150.00 · Shopping $50.00' for [(category or None, cents), ...]."""
    return " · ".join(f"{category or PAID_BACK} {money(cents / 100)}" for category, cents in found)


def _amount(value):
    """Cents, or None for an empty amount. Raises ValueError for one that isn't a number."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return repo.to_cents(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{value}' isn't an amount.") from None


def checked(rows, total_cents, names):
    """
    The parts to save, from the split dialog's rows.

    Args:
        rows (list[dict]): category (a category, PAID_BACK, or empty) and
            amount (dollars, or empty) for each row. Rows with neither are
            skipped. At most one amount can be empty: it gets what's left.
        total_cents (int): The transaction's amount.
        names (dict): Lowercased category name -> its spelling.

    Returns:
        list[tuple]: (category or None, cents) for each part.

    Raises:
        ValueError: With a message for the user.
    """
    found = []
    for row in rows:
        category = repo.clean_text(row.get("category") or "")
        cents = _amount(row.get("amount"))
        if not category and cents is None:
            continue
        if not category:
            raise ValueError(f"Choose a category for each part, or {PAID_BACK}.")
        if category.lower() == PAID_BACK.lower():
            category = None
        elif category.lower() in names:
            category = names[category.lower()]
        else:
            raise ValueError(f"'{category}' isn't one of your categories.")
        found.append([category, cents])

    if len(found) < 2:
        raise ValueError("A split needs at least two parts.")
    if len(found) > MAX_PARTS:
        raise ValueError(f"A split can have at most {MAX_PARTS} parts.")
    empty = [part for part in found if part[1] is None]
    if len(empty) > 1:
        raise ValueError("Leave at most one amount empty; it gets what's left.")
    if empty:
        empty[0][1] = total_cents - sum(part[1] for part in found if part[1] is not None)

    sign = 1 if total_cents > 0 else -1
    if any(part[1] * sign <= 0 for part in found):
        if empty and empty[0][1] * sign <= 0:
            raise ValueError(f"The other parts already come to {money(abs(total_cents - empty[0][1]) / 100)}, "
                             "so there's nothing left for the empty one.")
        raise ValueError("Each part of a refund is negative too." if sign < 0
                         else "Each part needs an amount more than $0.")
    added = sum(part[1] for part in found)
    if added != total_cents:
        raise ValueError(f"The parts add up to {money(added / 100)}, but the transaction is "
                         f"{money(total_cents / 100)}.")
    if all(part[0] is None for part in found):
        raise ValueError("At least one part has to be your spending. To leave out all of it, give it a tag "
                         "that's left out (Settings, Tags).")
    return [tuple(part) for part in found]


def write(conn, transaction_id, found):
    """Save checked() parts, and give the transaction its biggest part's category."""
    conn.execute("DELETE FROM splits WHERE transaction_id = ?", (transaction_id,))
    conn.executemany("INSERT INTO splits (transaction_id, category, amount_cents) VALUES (?, ?, ?)",
                     [(transaction_id, category, cents) for category, cents in found])
    biggest = max((part for part in found if part[0] is not None), key=lambda part: abs(part[1]))
    conn.execute("UPDATE transactions SET category = ?, category_source = 'manual', confidence = NULL, reason = ? "
                 "WHERE id = ?", (biggest[0], SPLIT_REASON, transaction_id))


def split(transaction_id, rows):
    """
    Split a transaction, or change how it's split.

    Returns:
        list[dict]: The transaction as it was (repo.snapshot), for repo.restore() to undo.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode without a sandbox.
    """
    repo._require_writable()
    transaction_id = int(transaction_id)
    with db.connect() as conn:
        row = conn.execute("SELECT amount_cents FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
        if row is None:
            raise ValueError("That transaction isn't in your data anymore.")
        found = checked(rows, row["amount_cents"], repo._category_names(conn))
    before = repo.snapshot([transaction_id])
    db.backup("edit", unless_newer_than=repo.EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        write(conn, transaction_id, found)
        db.labels_changed(conn)
    return before


def unsplit(transaction_id):
    """
    Put a split transaction back in one piece, in its biggest part's category.

    Returns:
        list[dict]: The transaction as it was, for repo.restore() to undo.
    """
    repo._require_writable()
    before = repo.snapshot([transaction_id])
    with db.connect() as conn:
        conn.execute("DELETE FROM splits WHERE transaction_id = ?", (int(transaction_id),))
        conn.execute("UPDATE transactions SET reason = NULL WHERE id = ? AND reason = ?",
                     (int(transaction_id), SPLIT_REASON))
        db.labels_changed(conn)
    return before
