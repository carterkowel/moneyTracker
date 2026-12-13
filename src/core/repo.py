"""
Reading and changing transactions, categories and imports. Pages call these
functions instead of writing SQL.

Amounts are stored in cents and returned in dollars. An uncategorized
transaction has no category in the database and reads back as "Uncategorized".
"""
import datetime as dt
import uuid

import pandas as pd
from rapidfuzz import fuzz

from config import settings
from core import db

UNCATEGORIZED = "Uncategorized"
UNKNOWN_NECESSITY = "Unknown"
DUPLICATE_SIMILARITY = 90  # rapidfuzz partial_ratio (0-100) at which two descriptions are the same purchase


def _require_writable():
    if settings.DEMO_MODE:
        raise PermissionError("The demo is read-only.")


def clean_text(text):
    """Collapse runs of whitespace, so 'SAVE  ON FOODS ' and 'SAVE ON FOODS' match."""
    return " ".join(text.split()) if isinstance(text, str) else ""


def to_cents(amount):
    return int(round(float(amount) * 100))


def _category_names(conn):
    """Lowercased category name -> its spelling in the database."""
    return {row["name"].lower(): row["name"] for row in conn.execute("SELECT name FROM categories")}


# ---------- Reading ----------

def load_transactions():
    """
    Every transaction, newest first.

    Returns:
        pd.DataFrame: Columns id, Date (datetime), Amount (dollars), Description,
        Card, Category, Necessity, Source (who set the category) and Notes.
    """
    with db.connect() as conn:
        df = pd.read_sql_query(
            """
            SELECT t.id, t.date AS Date, t.amount_cents, t.description_raw AS Description,
                   t.card AS Card, t.category AS Category, c.necessity AS Necessity,
                   t.category_source AS Source, t.notes AS Notes
            FROM transactions t LEFT JOIN categories c ON c.name = t.category
            ORDER BY t.date DESC, t.id DESC
            """,
            conn,
        )
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    df.insert(2, "Amount", df.pop("amount_cents").astype("float64") / 100)
    df["Category"] = df["Category"].fillna(UNCATEGORIZED)
    df["Necessity"] = df["Necessity"].fillna(UNKNOWN_NECESSITY)
    return df


def categories():
    """Categories in display order: columns name, necessity and color."""
    with db.connect() as conn:
        return pd.read_sql_query("SELECT name, necessity, color FROM categories ORDER BY sort_order, name", conn)


def category_names():
    return categories()["name"].tolist()


def category_colors():
    df = categories()
    return dict(zip(df["name"], df["color"]))


def imported_before(sha256):
    """When a file with exactly these contents was last imported (ISO timestamp), or None."""
    with db.connect() as conn:
        return conn.execute("SELECT MAX(created_at) FROM imports WHERE sha256 = ?", (sha256,)).fetchone()[0]


def last_import():
    """
    The most recent import that added transactions, or None.

    Returns:
        dict: batch_id, created_at, files (how many) and rows (transactions added).
    """
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT batch_id, MAX(created_at) AS created_at, COUNT(*) AS files, SUM(rows_added) AS rows
            FROM imports GROUP BY batch_id HAVING SUM(rows_added) > 0
            ORDER BY MAX(id) DESC LIMIT 1
            """
        ).fetchone()
    return dict(row) if row else None


# ---------- Importing ----------

def import_transactions(files, transactions):
    """
    Add newly read transactions, skipping ones already in the database.

    A transaction is a duplicate when an existing one has the same date, amount
    and card and a description at least DUPLICATE_SIMILARITY similar, so
    overlapping statements can be imported safely. Identical transactions in the
    same file are all kept (two coffees on the same day, say), but a file is
    checked against the files before it in the same import.

    The database is backed up first. Files imported together form one batch,
    which undo_import() removes as a whole.

    Args:
        files (list[dict]): One per file: name, sha256, card, period_start, period_end.
        transactions (pd.DataFrame): Date, Amount, Description, Card, Category and
            File, the index of the transaction's file in `files`. A Category of
            "Uncategorized" or blank is stored as uncategorized.

    Returns:
        dict: batch_id; added and duplicates (totals); purchases and refunds
        (dollars, of the added transactions); categorized and uncategorized
        (counts of the added transactions); and files, a list of per-file
        {name, added, duplicates}.

    Raises:
        PermissionError: In demo mode.
    """
    _require_writable()
    db.backup("import")

    tx = pd.DataFrame({
        "date": pd.to_datetime(transactions["Date"]).dt.strftime("%Y-%m-%d"),
        "cents": [to_cents(a) for a in transactions["Amount"]],
        "description": transactions["Description"].map(clean_text),
        "card": transactions["Card"].astype(str),
        "category": transactions["Category"] if "Category" in transactions else None,
        "file": transactions["File"].astype(int),
    })
    batch_id = uuid.uuid4().hex
    created_at = dt.datetime.now().isoformat(timespec="seconds")
    result = {"batch_id": batch_id, "files": [], "added": 0, "duplicates": 0,
              "purchases": 0.0, "refunds": 0.0, "categorized": 0, "uncategorized": 0}

    with db.connect() as conn:
        names = _category_names(conn)
        seen = {}  # (date, cents, card) -> descriptions already in the database
        if len(tx):
            for row in conn.execute(
                "SELECT date, amount_cents, card, description_raw FROM transactions WHERE date BETWEEN ? AND ?",
                (tx["date"].min(), tx["date"].max()),
            ):
                seen.setdefault((row[0], row[1], row[2]), []).append(row[3])

        for index, meta in enumerate(files):
            import_id = conn.execute(
                """
                INSERT INTO imports (batch_id, filename, sha256, card, period_start, period_end, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (batch_id, meta["name"], meta.get("sha256"), meta.get("card"),
                 meta.get("period_start"), meta.get("period_end"), created_at),
            ).lastrowid

            added, duplicates, added_keys = 0, 0, []
            for row in tx[tx["file"] == index].itertuples():
                key = (row.date, row.cents, row.card)
                if any(fuzz.partial_ratio(row.description, other) >= DUPLICATE_SIMILARITY for other in seen.get(key, [])):
                    duplicates += 1
                    continue

                category = names.get(row.category.strip().lower()) if isinstance(row.category, str) else None
                conn.execute(db.INSERT_TRANSACTION, (row.date, row.cents, row.description, row.card,
                                                     category, "rule" if category else None, import_id))
                added += 1
                added_keys.append((key, row.description))
                if row.cents >= 0:
                    result["purchases"] += row.cents / 100
                else:
                    result["refunds"] -= row.cents / 100
                result["categorized" if category else "uncategorized"] += 1

            # Later files in this import are checked against this one too
            for key, description in added_keys:
                seen.setdefault(key, []).append(description)

            conn.execute("UPDATE imports SET rows_added = ?, duplicates = ? WHERE id = ?", (added, duplicates, import_id))
            result["files"].append({"name": meta["name"], "added": added, "duplicates": duplicates})
            result["added"] += added
            result["duplicates"] += duplicates

    return result


def undo_import(batch_id):
    """
    Remove every transaction an import added, including any edits made to
    them since. The database is backed up first.

    Returns:
        int: How many transactions were removed.

    Raises:
        PermissionError: In demo mode.
    """
    _require_writable()
    db.backup("undo")
    with db.connect() as conn:
        removed = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE import_id IN (SELECT id FROM imports WHERE batch_id = ?)",
            (batch_id,),
        ).fetchone()[0]
        conn.execute("DELETE FROM imports WHERE batch_id = ?", (batch_id,))  # its transactions go with it
    return removed


# ---------- Editing ----------

def _validated(row, names):
    """The editable fields of a table row as database values. Raises ValueError with a message for the user."""
    label = f"The {row.get('Date', '')} {clean_text(row.get('Description', ''))[:40]} row".replace("  ", " ")
    values = {}

    if "Date" in row:
        date = pd.to_datetime(str(row["Date"]).strip(), format="ISO8601", errors="coerce")
        if pd.isna(date):
            raise ValueError(f"{label}: '{row['Date']}' isn't a date. Use YYYY-MM-DD.")
        values["date"] = date.strftime("%Y-%m-%d")

    if "Amount" in row:
        amount = pd.to_numeric(pd.Series([row["Amount"]]), errors="coerce")[0]
        if pd.isna(amount):
            raise ValueError(f"{label}: the amount '{row['Amount']}' isn't a number.")
        values["amount_cents"] = to_cents(amount)

    if "Description" in row:
        values["description_raw"] = clean_text(row["Description"])

    if "Card" in row:
        values["card"] = clean_text(row["Card"])

    if "Category" in row:
        category = clean_text(row["Category"])
        if not category or category.lower() == UNCATEGORIZED.lower():
            values["category"] = None
        elif category.lower() in names:
            values["category"] = names[category.lower()]
        else:
            raise ValueError(f"{label}: '{category}' isn't one of your categories.")

    if "Notes" in row:
        values["notes"] = clean_text(row["Notes"]) or None

    return values


def update_transactions(rows):
    """
    Save edits from the transactions table. Rows are matched by id, and only
    fields that changed are written. Changing a category marks it as set by
    hand. The database is backed up first if anything changed.

    Args:
        rows (list[dict]): Table rows with id and any of Date, Amount,
            Description, Card, Category and Notes.

    Returns:
        int: How many transactions changed.

    Raises:
        ValueError: With a message for the user if a value can't be saved.
            Nothing is saved then.
        PermissionError: In demo mode.
    """
    _require_writable()
    if not rows:
        return 0

    with db.connect() as conn:
        names = _category_names(conn)
        current = {
            row["id"]: dict(row)
            for row in conn.execute("SELECT id, date, amount_cents, description_raw, card, category, notes FROM transactions")
        }
        updates = []
        for row in rows:
            if row.get("id") not in current:
                raise ValueError("Some rows aren't in your data anymore. Reload the page and try again.")
            changes = {
                field: value for field, value in _validated(row, names).items()
                if value != current[row["id"]][field]
            }
            if "category" in changes:
                changes.update(category_source="manual", confidence=None)
            if changes:
                updates.append((row["id"], changes))

    if not updates:
        return 0

    db.backup("edit")
    with db.connect() as conn:
        for transaction_id, changes in updates:
            assignments = ", ".join(f"{field} = ?" for field in changes)  # field names are ours, not user input
            conn.execute(f"UPDATE transactions SET {assignments} WHERE id = ?", (*changes.values(), transaction_id))
    return len(updates)


# ---------- Export ----------

def export_csv():
    """Every transaction as CSV text, newest first."""
    df = load_transactions()
    df["Date"] = df["Date"].dt.strftime("%Y-%m-%d")
    return df[["Date", "Amount", "Description", "Card", "Category", "Necessity", "Notes"]].to_csv(index=False)
