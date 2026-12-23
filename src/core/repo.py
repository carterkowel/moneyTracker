"""
Reading and changing transactions, categories, rules and imports. Pages call
these functions instead of writing SQL.

Amounts are stored in cents and returned in dollars. An uncategorized
transaction has no category in the database and reads back as "Uncategorized".
"""
import collections
import datetime as dt
import re
import uuid

import pandas as pd

from core import db, merchant

UNCATEGORIZED = "Uncategorized"
UNKNOWN_NECESSITY = "Unknown"
NECESSITIES = ("Needs", "Wants")
SOURCES = ("rule", "seed", "memory", "model", "manual", "legacy")
GUESSED = ("seed", "memory", "model")  # sources that can be unsure, and so need review below the threshold
EDIT_BACKUP_INTERVAL = dt.timedelta(minutes=10)

# Columns snapshot() keeps, so restore() can undo any change to a transaction
SNAPSHOT_COLUMNS = ("id", "date", "amount_cents", "description_raw", "merchant", "card",
                    "category", "category_source", "confidence", "reason", "notes")


def writable():
    """Whether changes can be saved. Only not in the demo, for a visitor without a sandbox (cookies blocked)."""
    return db.writable()


def _require_writable():
    if not db.writable():
        raise PermissionError("Changes aren't saved: the demo needs cookies to keep a copy of the data for you.")


def clean_text(text):
    """Collapse runs of whitespace, so 'SAVE  ON FOODS ' and 'SAVE ON FOODS' match."""
    return " ".join(text.split()) if isinstance(text, str) else ""


def to_cents(amount):
    return int(round(float(amount) * 100))


def _category_names(conn):
    """Lowercased category name -> its spelling in the database."""
    return {row["name"].lower(): row["name"] for row in conn.execute("SELECT name FROM categories")}


def _placeholders(values):
    return ", ".join("?" for _ in values)


# ---------- Reading ----------

def load_transactions(spending=False):
    """
    Every transaction, newest first.

    Args:
        spending (bool): Your spending instead, for totals: a split
            transaction is a row per part, with the part's amount and
            category, and parts someone paid you back for, and transactions
            with a tag that's left out, aren't there (db.spending_sql). The
            id is still the transaction's.

    Returns:
        pd.DataFrame: Columns id, Date (datetime), Amount (dollars), Description,
        Merchant, Card, Category, Necessity, Source (who set the category),
        Confidence, Reason, Notes, Tags (A to Z, joined with ", "; "" for
        none), Parts (how many parts it's split into; 0 if it isn't) and Part
        (the part's id; NaN for a transaction that isn't split).
    """
    with db.connect() as conn:
        source = db.spending_sql(conn) if spending else "SELECT *, NULL AS part FROM transactions"
        df = pd.read_sql_query(
            f"""
            SELECT t.id, t.date AS Date, t.amount_cents, t.description_raw AS Description,
                   t.merchant AS Merchant, t.card AS Card, t.category AS Category,
                   c.necessity AS Necessity, t.category_source AS Source, t.confidence AS Confidence,
                   t.reason AS Reason, t.notes AS Notes, t.part AS Part
            FROM ({source}) t LEFT JOIN categories c ON c.name = t.category
            ORDER BY t.date DESC, t.id DESC, t.part
            """,
            conn,
        )
        tagged = pd.read_sql_query("SELECT transaction_id, tag FROM transaction_tags ORDER BY tag COLLATE NOCASE",
                                   conn)
        split = dict(conn.execute("SELECT transaction_id, COUNT(*) FROM splits GROUP BY transaction_id").fetchall())
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    df.insert(2, "Amount", df.pop("amount_cents").astype("float64") / 100)
    df["Category"] = df["Category"].fillna(UNCATEGORIZED)
    df["Necessity"] = df["Necessity"].fillna(UNKNOWN_NECESSITY)
    df["Confidence"] = df["Confidence"].astype("float64")
    df["Part"] = df["Part"].astype("float64")
    joined = tagged.groupby("transaction_id")["tag"].agg(", ".join)
    df.insert(df.columns.get_loc("Part"), "Tags", df["id"].map(joined).fillna("").astype(str))
    df.insert(df.columns.get_loc("Part"), "Parts", df["id"].map(split).fillna(0).astype(int))
    return df


def categories():
    """Categories in display order: columns name, necessity, color and budget (dollars a month, or NaN)."""
    with db.connect() as conn:
        return pd.read_sql_query(
            "SELECT name, necessity, color, budget_cents / 100.0 AS budget FROM categories ORDER BY sort_order, name",
            conn)


def category_names():
    return categories()["name"].tolist()


def category_colors():
    df = categories()
    return dict(zip(df["name"], df["color"]))


def category_usage():
    """Categories in display order, with how many transactions and rules use each."""
    with db.connect() as conn:
        return pd.read_sql_query(
            """
            SELECT c.name, c.necessity, c.color, c.budget_cents / 100.0 AS budget,
                   (SELECT COUNT(*) FROM transactions t WHERE t.category = c.name
                       OR t.id IN (SELECT s.transaction_id FROM splits s WHERE s.category = c.name)) AS transactions,
                   (SELECT COUNT(*) FROM rules r WHERE r.category = c.name) AS rules
            FROM categories c ORDER BY c.sort_order, c.name
            """,
            conn,
        )


def cards():
    """The cards in your data."""
    with db.connect() as conn:
        return [row[0] for row in conn.execute(
            "SELECT DISTINCT card FROM transactions WHERE card IS NOT NULL AND card != '' ORDER BY card")]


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


def imports():
    """Every import, oldest first: card, period_start and period_end (YYYY-MM-DD, or None), created_at."""
    with db.connect() as conn:
        return pd.read_sql_query("SELECT card, period_start, period_end, created_at FROM imports ORDER BY id", conn)


def labeled_history():
    """
    Every categorized transaction, oldest first, for the categorizer to learn from.

    Returns:
        pd.DataFrame: id, date (YYYY-MM-DD), cents, description, merchant, card,
        category, source and confidence.
    """
    with db.connect() as conn:
        return pd.read_sql_query(
            """
            SELECT id, date, amount_cents AS cents, description_raw AS description, merchant, card,
                   category, category_source AS source, confidence
            FROM transactions WHERE category IS NOT NULL ORDER BY date, id
            """,
            conn,
        )


def needs_review(auto_threshold):
    """
    The ids of transactions to review: uncategorized ones, and ones the
    categorizer guessed with less than auto_threshold confidence.
    """
    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT id FROM transactions
            WHERE category IS NULL
               OR (category_source IN ({_placeholders(GUESSED)}) AND COALESCE(confidence, 0) < ?)
            ORDER BY date DESC, id DESC
            """,
            (*GUESSED, auto_threshold),
        ).fetchall()
    return [row[0] for row in rows]


def labels_version():
    """A number that goes up whenever categories, rules or labels change."""
    with db.connect() as conn:
        return db.get_meta(conn, "labels_version", 0)


def spending_score():
    """
    The spending score (core.score.compute) on your data as it is now, for
    the Settings page, plus hits: (first day, at or under the target) for up
    to 12 months ending with the one scored (core.score.for_month). The
    gadget's score comes from core.score.for_api, not from here.
    """
    from core import score
    with db.connect() as conn:
        result = score.compute(conn)
        hits = []
        if result["score"] is not None:
            hits = score.for_month(conn, dt.date.fromisoformat(result["period"] + "-01"))["hits"]
    return {**result, "hits": hits}


def month_score(month):
    """The spending score for one month (core.score.for_month). month: its first day, a date."""
    from core import score
    with db.connect() as conn:
        return score.for_month(conn, month)


def labels_key():
    """Which data and which version of its labels: a key for what's learned from them."""
    with db.connect() as conn:
        return db.data_key(conn), db.get_meta(conn, "labels_version", 0)


def get_setting(key, default=None):
    with db.connect() as conn:
        return db.get_meta(conn, key, default)


def set_setting(key, value):
    _require_writable()
    with db.connect() as conn:
        db.set_meta(conn, key, value)
        if key == "auto_threshold":
            db.labels_changed(conn)


# ---------- Importing ----------

def _new_transactions(transactions):
    """Read transactions in the database's units. Category, Source, Confidence and Reason are optional."""
    n = len(transactions)

    def optional(column):
        return transactions[column].tolist() if column in transactions else [None] * n

    return pd.DataFrame({
        "date": pd.to_datetime(transactions["Date"]).dt.strftime("%Y-%m-%d"),
        "cents": [to_cents(a) for a in transactions["Amount"]],
        "description": transactions["Description"].map(clean_text),
        "card": transactions["Card"].astype(str),
        "category": optional("Category"),
        "source": optional("Source"),
        "confidence": optional("Confidence"),
        "reason": optional("Reason"),
        "file": transactions["File"].astype(int) if "File" in transactions else 0,
    }, index=transactions.index)


def _duplicates(conn, tx):
    """
    Which of the new transactions `tx` are already in the database.

    A transaction is already there when one with the same date, amount and
    card is. Descriptions aren't compared, because a bank can print the same
    purchase differently from one export to the next ("COMPASS CARD" in one,
    "COMPASS WEB BURNABY BC" in another). It goes by count, so two coffees at
    the same price on the same day, with one already there, add one.

    Files are checked in order, each against the database and the files
    before it.

    Returns:
        pd.Series: True for a duplicate, indexed like tx.
    """
    have = collections.Counter()  # (date, cents, card) -> transactions already there
    if len(tx):
        for date, cents, card, count in conn.execute(
            "SELECT date, amount_cents, card, COUNT(*) FROM transactions WHERE date BETWEEN ? AND ? "
            "GROUP BY date, amount_cents, card",
            (tx["date"].min(), tx["date"].max()),
        ):
            have[(date, cents, card)] = count

    duplicate = pd.Series(False, index=tx.index)
    for _, rows in tx.groupby("file", sort=True):
        unmatched = have.copy()  # each file is matched against everything before it, separately
        added = collections.Counter()
        for index, row in rows.iterrows():
            key = (row["date"], row["cents"], row["card"])
            if unmatched[key] > 0:
                unmatched[key] -= 1
                duplicate[index] = True
            else:
                added[key] += 1
        have.update(added)
    return duplicate


def find_duplicates(transactions):
    """
    The same check import_transactions() makes, without importing: True for
    each transaction already in your data. For the import preview.
    """
    tx = _new_transactions(transactions)
    with db.connect() as conn:
        return _duplicates(conn, tx).tolist()


def import_transactions(files, transactions):
    """
    Add newly read transactions, skipping ones already in the database (see
    _duplicates), so overlapping statements can be imported safely.

    The database is backed up first. Files imported together form one batch,
    which undo_import() removes as a whole.

    Args:
        files (list[dict]): One per file: name, sha256, card, period_start, period_end.
        transactions (pd.DataFrame): Date, Amount, Description, Card and File,
            the index of the transaction's file in `files`; optionally the
            categorizer's Category, Source, Confidence and Reason. A Category
            of "Uncategorized" or blank is stored as uncategorized; a category
            without a Source counts as set by hand.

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

    tx = _new_transactions(transactions)
    batch_id = uuid.uuid4().hex
    created_at = dt.datetime.now().isoformat(timespec="seconds")
    result = {"batch_id": batch_id, "files": [], "added": 0, "duplicates": 0,
              "purchases": 0.0, "refunds": 0.0, "categorized": 0, "uncategorized": 0}

    with db.connect() as conn:
        names = _category_names(conn)
        duplicate = _duplicates(conn, tx)

        for index, meta in enumerate(files):
            import_id = conn.execute(
                """
                INSERT INTO imports (batch_id, filename, sha256, card, period_start, period_end, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (batch_id, meta["name"], meta.get("sha256"), meta.get("card"),
                 meta.get("period_start"), meta.get("period_end"), created_at),
            ).lastrowid

            rows = tx[tx["file"] == index]
            added = 0
            for i, row in rows.iterrows():
                if duplicate[i]:
                    continue
                category = names.get(row["category"].strip().lower()) if isinstance(row["category"], str) else None
                source = row["source"] if row["source"] in SOURCES else "manual"
                confidence = row["confidence"] if pd.notna(row["confidence"]) else None
                conn.execute(db.INSERT_TRANSACTION, (
                    row["date"], int(row["cents"]), row["description"], merchant.name(row["description"]),
                    row["card"], category,
                    source if category else None,
                    float(confidence) if category and confidence is not None else None,
                    row["reason"] if category and isinstance(row["reason"], str) else None,
                    import_id,
                ))
                added += 1
                if row["cents"] >= 0:
                    result["purchases"] += row["cents"] / 100
                else:
                    result["refunds"] -= row["cents"] / 100
                result["categorized" if category else "uncategorized"] += 1

            skipped = int(duplicate[rows.index].sum())
            conn.execute("UPDATE imports SET rows_added = ?, duplicates = ? WHERE id = ?", (added, skipped, import_id))
            result["files"].append({"name": meta["name"], "added": added, "duplicates": skipped})
            result["added"] += added
            result["duplicates"] += skipped

        if result["added"]:
            db.labels_changed(conn)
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
        db.labels_changed(conn)
    return removed


# ---------- Editing ----------

def snapshot(ids):
    """
    The current state of some transactions, for restore() to put back: their
    columns, with "splits" ([category, cents] for each part) and "tags".
    """
    ids = [int(i) for i in ids]
    if not ids:
        return []
    with db.connect() as conn:
        rows = [dict(row) for row in conn.execute(
            f"SELECT {', '.join(SNAPSHOT_COLUMNS)} FROM transactions WHERE id IN ({_placeholders(ids)})", ids)]
        parts, tagged = collections.defaultdict(list), collections.defaultdict(list)
        for row in conn.execute(f"SELECT transaction_id, category, amount_cents FROM splits "
                                f"WHERE transaction_id IN ({_placeholders(ids)}) ORDER BY id", ids):
            parts[row[0]].append([row[1], row[2]])
        for row in conn.execute(f"SELECT transaction_id, tag FROM transaction_tags "
                                f"WHERE transaction_id IN ({_placeholders(ids)}) ORDER BY tag", ids):
            tagged[row[0]].append(row[1])
    for row in rows:
        row["splits"], row["tags"] = parts[row["id"]], tagged[row["id"]]
    return rows


def restore(saved):
    """
    Put transactions back as snapshot() saw them: the undo for a change.

    Returns:
        int: How many transactions were restored (ones deleted since are skipped).
    """
    _require_writable()
    if not saved:
        return 0
    fields = [c for c in SNAPSHOT_COLUMNS if c != "id"]
    with db.connect() as conn:
        restored = 0
        for row in saved:
            found = conn.execute(
                f"UPDATE transactions SET {', '.join(f'{f} = ?' for f in fields)} WHERE id = ?",
                (*(row[f] for f in fields), row["id"]),
            ).rowcount
            restored += found
            if not found:
                continue
            if "splits" in row:
                conn.execute("DELETE FROM splits WHERE transaction_id = ?", (row["id"],))
                conn.executemany("INSERT INTO splits (transaction_id, category, amount_cents) VALUES (?, ?, ?)",
                                 [(row["id"], category, cents) for category, cents in row["splits"]])
            if "tags" in row:
                conn.execute("DELETE FROM transaction_tags WHERE transaction_id = ?", (row["id"],))
                conn.executemany("INSERT OR IGNORE INTO tags (name) VALUES (?)", [(t,) for t in row["tags"]])
                conn.executemany("INSERT INTO transaction_tags (transaction_id, tag) VALUES (?, ?)",
                                 [(row["id"], t) for t in row["tags"]])
        conn.execute("DELETE FROM tags WHERE NOT left_out AND name NOT IN (SELECT tag FROM transaction_tags)")
        db.labels_changed(conn)
    return restored


def set_category(ids, category, source="manual", confidence=None, reason=None):
    """
    Give transactions a category; None or "Uncategorized" clears it. A split
    transaction is put back in one piece.

    Args:
        ids (list[int]): The transactions.
        category (str): One of your categories, in any case.
        source (str): Who decided: 'manual' (you), or 'rule' when one of your
            rules was applied.

    Returns:
        list[dict]: The transactions as they were, for restore() to undo the change.

    Raises:
        ValueError: If the category doesn't exist.
        PermissionError: In demo mode.
    """
    _require_writable()
    ids = [int(i) for i in ids]
    if not ids:
        return []
    with db.connect() as conn:
        names = _category_names(conn)
    name = clean_text(category)
    if not name or name.lower() == UNCATEGORIZED.lower():
        name, source, confidence, reason = None, None, None, None
    elif name.lower() in names:
        name = names[name.lower()]
    else:
        raise ValueError(f"'{name}' isn't one of your categories.")

    before = snapshot(ids)
    db.backup("edit", unless_newer_than=EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        conn.execute(
            f"""
            UPDATE transactions SET category = ?, category_source = ?, confidence = ?, reason = ?
            WHERE id IN ({_placeholders(ids)})
            """,
            (name, source, confidence, reason, *ids),
        )
        conn.execute(f"DELETE FROM splits WHERE transaction_id IN ({_placeholders(ids)})", ids)
        db.labels_changed(conn)
    return before


def confirm_categories(ids):
    """
    Mark the categories the categorizer suggested as checked by you, without
    changing them. Uncategorized transactions are left alone.

    Returns:
        list[dict]: The transactions as they were, for restore().
    """
    _require_writable()
    ids = [int(i) for i in ids]
    if not ids:
        return []
    before = [row for row in snapshot(ids) if row["category"] is not None]
    if not before:
        return []
    db.backup("edit", unless_newer_than=EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        confirmed = [row["id"] for row in before]
        conn.execute(
            f"""
            UPDATE transactions SET category_source = 'manual', confidence = NULL, reason = NULL
            WHERE id IN ({_placeholders(confirmed)})
            """,
            confirmed,
        )
        db.labels_changed(conn)
    return before


def _validated(row, names):
    """The editable fields of a table row as database values. Raises ValueError with a message for the user."""
    description = clean_text(row.get("Description", ""))[:40]

    def problem(text):
        """Say which row, when there's a description to say it with (a table of several)."""
        if description:
            return ValueError(f"The {row.get('Date', '')} {description} row: {text}".replace("  ", " "))
        return ValueError(text[0].upper() + text[1:])

    values = {}

    if "Date" in row:
        date = pd.to_datetime(str(row["Date"]).strip(), format="ISO8601", errors="coerce")
        if pd.isna(date):
            raise problem(f"'{row['Date']}' isn't a date. Use YYYY-MM-DD.")
        values["date"] = date.strftime("%Y-%m-%d")

    if "Amount" in row:
        amount = pd.to_numeric(pd.Series([row["Amount"]]), errors="coerce")[0]
        if pd.isna(amount):
            raise problem(f"the amount '{row['Amount']}' isn't a number.")
        values["amount_cents"] = to_cents(amount)

    if "Description" in row:
        values["description_raw"] = clean_text(row["Description"])
        values["merchant"] = merchant.name(values["description_raw"])

    if "Card" in row:
        values["card"] = clean_text(row["Card"])

    if "Category" in row:
        category = clean_text(row["Category"])
        if not category or category.lower() == UNCATEGORIZED.lower():
            values["category"] = None
        elif category.lower() in names:
            values["category"] = names[category.lower()]
        else:
            raise problem(f"'{category}' isn't one of your categories.")

    if "Notes" in row:
        values["notes"] = clean_text(row["Notes"]) or None

    return values


def update_transactions(rows):
    """
    Save edits to transactions. Rows are matched by id, and only fields that
    changed are written. Changing a category marks it as set by hand, and
    puts a split transaction back in one piece. The amount of a split one
    can't change: its parts add up to it. The database is backed up first if
    anything changed.

    Args:
        rows (list[dict]): Rows with id and any of Date, Amount, Description,
            Card, Category and Notes.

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
            for row in conn.execute(
                "SELECT id, date, amount_cents, description_raw, merchant, card, category, notes FROM transactions"
            )
        }
        split = {row[0] for row in conn.execute("SELECT DISTINCT transaction_id FROM splits")}
        updates = []
        for row in rows:
            row_id = int(row["id"]) if str(row.get("id", "")).isdigit() else None
            if row_id not in current:
                raise ValueError("Some rows aren't in your data anymore. Reload the page and try again.")
            changes = {
                field: value for field, value in _validated(row, names).items()
                if value != current[row_id][field]
            }
            if "amount_cents" in changes and row_id in split:
                raise ValueError("This transaction is split, so its amount has to match its parts. Change the "
                                 "split, or put it back in one piece, first.")
            if "category" in changes:
                changes.update(category_source="manual" if changes["category"] else None, confidence=None, reason=None)
            if changes:
                updates.append((row_id, changes))

    if not updates:
        return 0

    db.backup("edit", unless_newer_than=EDIT_BACKUP_INTERVAL)
    with db.connect() as conn:
        for transaction_id, changes in updates:
            assignments = ", ".join(f"{field} = ?" for field in changes)  # field names are ours, not user input
            conn.execute(f"UPDATE transactions SET {assignments} WHERE id = ?", (*changes.values(), transaction_id))
            if "category" in changes:
                conn.execute("DELETE FROM splits WHERE transaction_id = ?", (transaction_id,))
        db.labels_changed(conn)
    return len(updates)


# ---------- Categories ----------

def _check_category_name(name):
    name = clean_text(name)
    if not name:
        raise ValueError("Give the category a name.")
    if name.lower() == UNCATEGORIZED.lower():
        raise ValueError(f"'{UNCATEGORIZED}' is kept for transactions without a category.")
    if len(name) > 40:
        raise ValueError("Keep the name to 40 characters or fewer.")
    return name


def _check_necessity(necessity):
    if necessity not in NECESSITIES:
        raise ValueError("Choose Needs or Wants.")
    return necessity


def _check_color(color):
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise ValueError("Choose a color.")
    return color.upper()


def add_category(name, necessity, color):
    """
    Add a category at the end of the list.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode.
    """
    _require_writable()
    name, necessity, color = _check_category_name(name), _check_necessity(necessity), _check_color(color)
    with db.connect() as conn:
        if name.lower() in _category_names(conn):
            raise ValueError(f"There's already a category called '{name}'.")
        order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM categories").fetchone()[0]
        conn.execute(
            "INSERT INTO categories (name, necessity, color, sort_order) VALUES (?, ?, ?, ?)",
            (name, necessity, color, order),
        )
        db.labels_changed(conn)
    return name


def update_category(name, new_name, necessity, color):
    """
    Rename a category or change its need/want or color. Its transactions and
    rules follow a new name.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode.
    """
    _require_writable()
    new_name, necessity, color = _check_category_name(new_name), _check_necessity(necessity), _check_color(color)
    with db.connect() as conn:
        names = _category_names(conn)
        if clean_text(name).lower() not in names:
            raise ValueError(f"'{name}' isn't one of your categories.")
        old = names[clean_text(name).lower()]
        if new_name.lower() != old.lower() and new_name.lower() in names:
            raise ValueError(f"There's already a category called '{names[new_name.lower()]}'. Merge into it instead.")

        db.backup("categories", unless_newer_than=EDIT_BACKUP_INTERVAL)
        conn.execute("UPDATE categories SET name = ?, necessity = ?, color = ? WHERE name = ?",
                     (new_name, necessity, color, old))
        # Names match ignoring case, so a change of case alone doesn't cascade by itself
        conn.execute("UPDATE transactions SET category = ? WHERE category = ?", (new_name, old))
        conn.execute("UPDATE splits SET category = ? WHERE category = ?", (new_name, old))
        conn.execute("UPDATE rules SET category = ? WHERE category = ?", (new_name, old))
        db.labels_changed(conn)
    return new_name


def merge_category(name, into):
    """
    Move every transaction and rule from one category to another, then remove
    the first.

    Returns:
        int: How many transactions moved.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode.
    """
    _require_writable()
    with db.connect() as conn:
        names = _category_names(conn)
        source, target = names.get(clean_text(name).lower()), names.get(clean_text(into).lower())
        if source is None or target is None:
            raise ValueError("Choose two of your categories.")
        if source == target:
            raise ValueError("Choose a different category to merge into.")

    db.backup("merge")
    with db.connect() as conn:
        moved = conn.execute("UPDATE transactions SET category = ? WHERE category = ?", (target, source)).rowcount
        conn.execute("UPDATE splits SET category = ? WHERE category = ?", (target, source))
        conn.execute("UPDATE rules SET category = ? WHERE category = ?", (target, source))
        conn.execute("DELETE FROM categories WHERE name = ?", (source,))
        db.labels_changed(conn)
    return moved


def delete_category(name):
    """
    Remove a category no transaction uses. Rules for it are removed too.

    Raises:
        ValueError: If transactions use it (merge it instead), or it doesn't exist.
        PermissionError: In demo mode.
    """
    _require_writable()
    with db.connect() as conn:
        names = _category_names(conn)
        target = names.get(clean_text(name).lower())
        if target is None:
            raise ValueError(f"'{name}' isn't one of your categories.")
        used = conn.execute("SELECT COUNT(*) FROM transactions WHERE category = ? OR id IN "
                            "(SELECT transaction_id FROM splits WHERE category = ?)", (target, target)).fetchone()[0]
        if used:
            raise ValueError(f"{used} transaction{'s use' if used != 1 else ' uses'} '{target}'. "
                             "Merge it into another category instead.")
        conn.execute("DELETE FROM categories WHERE name = ?", (target,))
        db.labels_changed(conn)
    return target


# ---------- Budgets ----------

MAX_BUDGET = 1_000_000


def set_budget(category, amount):
    """
    What you'd like to spend in a category a month. None or "" removes the budget.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In the demo without a sandbox.
    """
    _require_writable()
    if amount in (None, ""):
        cents = None
    else:
        try:
            cents = to_cents(amount)
        except (TypeError, ValueError):
            raise ValueError("The budget has to be an amount, such as 400.") from None
        if not 0 < cents <= MAX_BUDGET * 100:
            raise ValueError(f"The budget has to be more than $0 and at most ${MAX_BUDGET:,}, or empty.")
    with db.connect() as conn:
        names = _category_names(conn)
        if clean_text(category).lower() not in names:
            raise ValueError(f"'{category}' isn't one of your categories.")
        conn.execute("UPDATE categories SET budget_cents = ? WHERE name = ?",
                     (cents, names[clean_text(category).lower()]))


# ---------- Trips ----------

MAX_TRIP_DAYS = 366


def trips():
    """Your trips, latest first: id, name, first_day and last_day (YYYY-MM-DD)."""
    with db.connect() as conn:
        return pd.read_sql_query(
            "SELECT id, name, first_day, last_day FROM trips ORDER BY first_day DESC, id DESC", conn)


def _day(value, what):
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        raise ValueError(f"Choose the {what}.") from None


def add_trip(name, first_day, last_day):
    """
    Add the days of a trip, first and last included.

    Returns:
        int: The trip's id.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In the demo without a sandbox.
    """
    _require_writable()
    name = clean_text(name)
    if not name:
        raise ValueError("Give the trip a name, such as where you went.")
    if len(name) > 40:
        raise ValueError("Keep the name to 40 characters or fewer.")
    first, last = _day(first_day, "first day"), _day(last_day, "last day")
    if last < first:
        raise ValueError("The last day is before the first.")
    if (last - first).days >= MAX_TRIP_DAYS:
        raise ValueError(f"A trip can be at most {MAX_TRIP_DAYS} days long.")
    with db.connect() as conn:
        return conn.execute("INSERT INTO trips (name, first_day, last_day) VALUES (?, ?, ?)",
                            (name, first.isoformat(), last.isoformat())).lastrowid


def delete_trip(trip_id):
    _require_writable()
    with db.connect() as conn:
        conn.execute("DELETE FROM trips WHERE id = ?", (int(trip_id),))


# ---------- Rules ----------

def rules():
    """Your rules, newest first: id, pattern, is_regex, category, card, min_cents, max_cents, created_at."""
    with db.connect() as conn:
        df = pd.read_sql_query("SELECT * FROM rules ORDER BY id DESC", conn)
    df["is_regex"] = df["is_regex"].astype(bool)
    return df


def add_rule(pattern, category, is_regex=False, card=None, min_amount=None, max_amount=None):
    """
    Add a rule: transactions whose description matches `pattern` get `category`.

    Args:
        pattern (str): Words to find in the description (whole words, any
            case), or a regular expression if is_regex.
        card (str): Only for this card, or None for any.
        min_amount, max_amount (float): Only for amounts in this range, if given.

    Returns:
        int: The new rule's id.

    Raises:
        ValueError: With a message for the user.
        PermissionError: In demo mode.
    """
    _require_writable()
    pattern = clean_text(pattern)
    if not pattern:
        raise ValueError("Enter the words to look for.")
    if is_regex:
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"That isn't a valid regular expression ({e}).") from None
    elif not merchant.words(pattern):
        raise ValueError("Enter at least one letter or number to look for.")

    min_cents = to_cents(min_amount) if min_amount not in (None, "") else None
    max_cents = to_cents(max_amount) if max_amount not in (None, "") else None
    if min_cents is not None and max_cents is not None and min_cents > max_cents:
        raise ValueError("The smallest amount is more than the largest.")

    with db.connect() as conn:
        names = _category_names(conn)
        if clean_text(category).lower() not in names:
            raise ValueError("Choose one of your categories.")
        rule_id = conn.execute(
            """
            INSERT INTO rules (pattern, is_regex, category, card, min_cents, max_cents, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (pattern, int(bool(is_regex)), names[clean_text(category).lower()], card or None,
             min_cents, max_cents, dt.datetime.now().isoformat(timespec="seconds")),
        ).lastrowid
        db.labels_changed(conn)
    return rule_id


def delete_rule(rule_id):
    _require_writable()
    with db.connect() as conn:
        conn.execute("DELETE FROM rules WHERE id = ?", (int(rule_id),))
        db.labels_changed(conn)


# ---------- Export ----------

def export_csv():
    """Every transaction as CSV text, newest first, with its tags and, if it's split, its parts."""
    from core import splits  # splits imports this module
    df = load_transactions()
    df["Date"] = df["Date"].dt.strftime("%Y-%m-%d")
    parts = splits.all_parts()
    df["Split"] = df["id"].map(lambda i: splits.describe(parts[i]) if i in parts else "")
    return df[["Date", "Amount", "Description", "Card", "Category", "Necessity", "Tags", "Split",
               "Notes"]].to_csv(index=False)
