"""
Tags: your own labels on transactions, such as "wedding" or "gifts". A
transaction can have several. A tag can be left out of your spending, for
things that aren't yours to count, such as work expenses that get paid back:
then every total leaves its transactions out (db.spending_sql).

A tag is spelled the way it was first typed, and matched ignoring case.
"""
import pandas as pd

from core import db, repo

MAX_NAME = 30


def clean(name):
    """
    A tag name, tidied: runs of spaces become one.

    Raises:
        ValueError: With a message for the user.
    """
    name = repo.clean_text(name)
    if not name:
        raise ValueError("Give the tag a name, such as wedding.")
    if "," in name:
        raise ValueError("A tag can't have a comma in it.")
    if len(name) > MAX_NAME:
        raise ValueError(f"Keep a tag to {MAX_NAME} characters or fewer.")
    return name


def tags():
    """
    Your tags, A to Z.

    Returns:
        pd.DataFrame: name, left_out (bool), transactions, total (dollars,
        refunds taken off), first and last (YYYY-MM-DD, or None while it's on
        no transaction).
    """
    with db.connect() as conn:
        df = pd.read_sql_query(
            """
            SELECT g.name, g.left_out, COUNT(t.id) AS transactions,
                   COALESCE(SUM(t.amount_cents), 0) / 100.0 AS total, MIN(t.date) AS first, MAX(t.date) AS last
            FROM tags g
            LEFT JOIN transaction_tags tt ON tt.tag = g.name
            LEFT JOIN transactions t ON t.id = tt.transaction_id
            GROUP BY g.name
            ORDER BY g.name COLLATE NOCASE
            """,
            conn,
        )
    df["left_out"] = df["left_out"].astype(bool)
    return df


def names():
    return tags()["name"].tolist()


def of(ids):
    """{transaction id: [its tags, A to Z]} for these transactions (ones without a tag are left out)."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    out = {}
    with db.connect() as conn:
        for row in conn.execute(
            f"SELECT transaction_id, tag FROM transaction_tags WHERE transaction_id IN ({repo._placeholders(ids)}) "
            "ORDER BY tag COLLATE NOCASE", ids,
        ):
            out.setdefault(row[0], []).append(row[1])
    return out


def _stored(conn, name):
    """The tag's spelling in the database, adding the tag if it's new."""
    row = conn.execute("SELECT name FROM tags WHERE name = ?", (name,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO tags (name) VALUES (?)", (name,))
    return name


def _forget_unused(conn):
    """Remove tags that are on no transaction, unless they're left out (a setting worth keeping)."""
    conn.execute("DELETE FROM tags WHERE NOT left_out AND name NOT IN (SELECT tag FROM transaction_tags)")


def add(ids, name):
    """
    Tag transactions.

    Returns:
        tuple[str, int]: The tag as it's spelled, and how many transactions
        got it (ones that had it already aren't counted).

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode without a sandbox.
    """
    repo._require_writable()
    name = clean(name)
    ids = [int(i) for i in ids]
    if not ids:
        raise ValueError("Tick the transactions to tag first.")
    db.backup("edit", unless_newer_than=repo.EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        name = _stored(conn, name)
        added = conn.executemany(
            "INSERT OR IGNORE INTO transaction_tags (transaction_id, tag) "
            "SELECT id, ? FROM transactions WHERE id = ?", [(name, i) for i in ids],
        ).rowcount
    return name, added


def remove(ids, name):
    """
    Take a tag off transactions.

    Returns:
        int: How many transactions had it.
    """
    repo._require_writable()
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    db.backup("edit", unless_newer_than=repo.EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        removed = conn.execute(
            f"DELETE FROM transaction_tags WHERE tag = ? AND transaction_id IN ({repo._placeholders(ids)})",
            (repo.clean_text(name), *ids),
        ).rowcount
        _forget_unused(conn)
    return removed


def set_left_out(name, left_out):
    """Leave a tag's transactions out of your spending, or count them again."""
    repo._require_writable()
    with db.connect() as conn:
        changed = conn.execute("UPDATE tags SET left_out = ? WHERE name = ?",
                               (int(bool(left_out)), repo.clean_text(name))).rowcount
        if not changed:
            raise ValueError(f"There's no tag called '{name}'.")
        _forget_unused(conn)


def rename(name, new_name):
    """
    Rename a tag. If there's a tag called new_name already, the two become
    one, and it keeps whether it's left out.

    Returns:
        str: The tag's name now.
    """
    repo._require_writable()
    new_name = clean(new_name)
    with db.connect() as conn:
        row = conn.execute("SELECT name FROM tags WHERE name = ?", (repo.clean_text(name),)).fetchone()
        if row is None:
            raise ValueError(f"There's no tag called '{name}'.")
        old = row[0]
        if new_name == old:
            return old
        target = conn.execute("SELECT name FROM tags WHERE name = ?", (new_name,)).fetchone()
    db.backup("tags", unless_newer_than=repo.EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        if target is None or target[0].lower() == old.lower():
            # A new name, or a change of case only, which doesn't cascade by itself (names match ignoring case)
            conn.execute("UPDATE tags SET name = ? WHERE name = ?", (new_name, old))
            conn.execute("UPDATE transaction_tags SET tag = ? WHERE tag = ?", (new_name, old))
            return new_name
        conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag) "
                     "SELECT transaction_id, ? FROM transaction_tags WHERE tag = ?", (target[0], old))
        conn.execute("DELETE FROM tags WHERE name = ?", (old,))
    return target[0]


def delete(name):
    """
    Remove a tag from every transaction.

    Returns:
        int: How many transactions had it.
    """
    repo._require_writable()
    db.backup("tags", unless_newer_than=repo.EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        used = conn.execute("SELECT COUNT(*) FROM transaction_tags WHERE tag = ?",
                            (repo.clean_text(name),)).fetchone()[0]
        if not conn.execute("DELETE FROM tags WHERE name = ?", (repo.clean_text(name),)).rowcount:
            raise ValueError(f"There's no tag called '{name}'.")
    return used
