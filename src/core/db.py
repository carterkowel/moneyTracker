"""
The SQLite database that stores transactions, categories, rules and imports.

Your own data lives in settings.DB_PATH. In demo mode each visitor gets a
copy of the demo data of their own (core.demo.sandbox), so the demo never
reads or writes personal data.

Settings are looked up when each function runs, not when this module is
imported, so tests can point the app at a temporary folder.
"""
import contextlib
import datetime as dt
import json
import os
import pathlib
import sqlite3

import pandas as pd

from config import settings
from core import merchant

SCHEMA_VERSION = 4
KEEP_BACKUPS = 20

# Category colors, in stack and legend order (needs first). Neighbouring colors
# were checked to stay distinguishable for colour-blind viewers.
CATEGORY_PALETTE = {
    "Groceries": "#5A8F29",
    "Wellbeing/Health Care": "#D17A9B",
    "Transit": "#3A6EA5",
    "Rides": "#6CA0DC",
    "Restaurants": "#C8553D",
    "Travel": "#14998A",
    "Recreation/entertainment": "#7B4F9D",
    "Shopping": "#D4A017",
    "Miscellaneous": "#A8435A",
}
OTHER_CATEGORY_COLOR = "#6E6E6E"  # for a category that isn't in the palette

# budget_cents: what you'd like to spend in the category a month; NULL for no budget.
# Days you were away (core/trips.py), first and last day included, as YYYY-MM-DD.
TRIPS_TABLE = """
CREATE TABLE trips (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    first_day  TEXT NOT NULL,
    last_day   TEXT NOT NULL CHECK (last_day >= first_day)
);
"""

SCHEMA = """
CREATE TABLE categories (
    name          TEXT PRIMARY KEY COLLATE NOCASE,
    necessity     TEXT NOT NULL CHECK (necessity IN ('Needs', 'Wants')),
    color         TEXT NOT NULL,
    sort_order    INTEGER NOT NULL,
    budget_cents  INTEGER CHECK (budget_cents > 0)
);

-- One row per imported file. Files imported together share a batch_id.
CREATE TABLE imports (
    id            INTEGER PRIMARY KEY,
    batch_id      TEXT NOT NULL,
    filename      TEXT NOT NULL,
    sha256        TEXT,
    card          TEXT,
    period_start  TEXT,
    period_end    TEXT,
    rows_added    INTEGER NOT NULL DEFAULT 0,
    duplicates    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX imports_batch ON imports (batch_id);

-- Your rules: transactions whose description matches get the category.
-- pattern is matched as whole words, or as a regular expression if is_regex.
CREATE TABLE rules (
    id          INTEGER PRIMARY KEY,
    pattern     TEXT NOT NULL,
    is_regex    INTEGER NOT NULL DEFAULT 0,
    category    TEXT NOT NULL REFERENCES categories (name) ON UPDATE CASCADE ON DELETE CASCADE,
    card        TEXT,
    min_cents   INTEGER,
    max_cents   INTEGER,
    created_at  TEXT NOT NULL
);

CREATE TABLE meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
""" + TRIPS_TABLE

# amount_cents: purchases are positive, refunds negative.
# category is NULL for an uncategorized transaction. category_source says who
# set it: your rule, a seed keyword, merchant memory, the model, you by hand,
# or root.csv (legacy); confidence is how sure the categorizer was, and
# reason says why.
# import_id is NULL for transactions from before the database (root.csv).
TRANSACTIONS_TABLE = """
CREATE TABLE {name} (
    id               INTEGER PRIMARY KEY,
    date             TEXT NOT NULL,
    amount_cents     INTEGER NOT NULL,
    description_raw  TEXT NOT NULL,
    merchant         TEXT,
    card             TEXT NOT NULL,
    category         TEXT REFERENCES categories (name) ON UPDATE CASCADE,
    category_source  TEXT CHECK (category_source IN ('rule', 'seed', 'memory', 'model', 'manual', 'legacy')),
    confidence       REAL,
    reason           TEXT,
    import_id        INTEGER REFERENCES imports (id) ON DELETE CASCADE,
    notes            TEXT
);
"""
TRANSACTION_INDEXES = """
CREATE INDEX transactions_date ON transactions (date);
CREATE INDEX transactions_match ON transactions (date, amount_cents, card);
CREATE INDEX transactions_merchant ON transactions (merchant);
"""

# A transaction split across categories (core/splits.py) has two or more
# parts, whose amounts add up to the transaction's. A part with no category
# isn't your spending: someone paid you back for it. The transaction itself
# keeps the category of its biggest part, for the categorizer to learn from.
# Tags (core/tags.py) are your own labels on transactions, such as
# "wedding". A tag that's left_out marks what isn't your spending, such as
# work expenses paid back, and is left out of every total.
SPLITS_AND_TAGS = """
CREATE TABLE splits (
    id              INTEGER PRIMARY KEY,
    transaction_id  INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    category        TEXT REFERENCES categories (name) ON UPDATE CASCADE,
    amount_cents    INTEGER NOT NULL,
    note            TEXT
);
CREATE INDEX splits_transaction ON splits (transaction_id);
CREATE TABLE tags (
    name      TEXT PRIMARY KEY COLLATE NOCASE,
    left_out  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE transaction_tags (
    transaction_id  INTEGER NOT NULL REFERENCES transactions (id) ON DELETE CASCADE,
    tag             TEXT NOT NULL COLLATE NOCASE REFERENCES tags (name) ON UPDATE CASCADE ON DELETE CASCADE,
    PRIMARY KEY (transaction_id, tag)
);
CREATE INDEX transaction_tags_tag ON transaction_tags (tag);
"""

INSERT_TRANSACTION = """
    INSERT INTO transactions (date, amount_cents, description_raw, merchant, card,
                              category, category_source, confidence, reason, import_id)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

def _open(target, uri=False):
    conn = sqlite3.connect(target, uri=uri, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextlib.contextmanager
def connect():
    """
    A database connection for one unit of work. Changes are committed when the
    block finishes and rolled back if it raises.
    """
    path, read_only = _target()
    conn = _open(pathlib.Path(path).as_uri() + "?mode=ro", uri=True) if read_only else _open(path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _target():
    """The database file for this request, and whether it may only be read."""
    if not settings.DEMO_MODE:
        return settings.DB_PATH, False
    from core.demo import sandbox
    path = sandbox.current_path()
    return (path, False) if path else (sandbox.template(), True)


def writable():
    """Whether changes can be saved: always with your own data; in the demo, when the visitor has a sandbox."""
    if not settings.DEMO_MODE:
        return True
    from core.demo import sandbox
    return sandbox.current_path() is not None


def data_key(conn):
    """
    Tells apart the data this connection reads, for caches of what's learned
    from it. Demo sandboxes whose labels are still the template's share one.
    """
    if not settings.DEMO_MODE:
        return ("file", str(settings.DB_PATH))
    from core.demo import sandbox
    template = get_meta(conn, "demo_template")
    if get_meta(conn, "labels_version", 0) == sandbox.TEMPLATE_LABELS_VERSION:
        return ("template", template)
    return ("sandbox", sandbox.current_path())


def init_db():
    """
    Create or update the database. Called once when the app starts.

    Creates the tables on first run (with the categories in
    config/necessity_mapping.json), upgrades a database made by an older
    version, and moves an old root.csv into the database.
    """
    if settings.DEMO_MODE:
        from core.demo import sandbox
        sandbox.prepare()
        return

    os.makedirs(settings.PERSONAL_DIR, exist_ok=True)
    with connect() as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    if 0 < version < SCHEMA_VERSION:
        backup(f"before-upgrade-to-v{SCHEMA_VERSION}")

    with connect() as conn:
        create_tables(conn)
    migrate_root_csv()
    with connect() as conn:
        fill_merchants(conn)


def create_tables(conn):
    """Create the tables, or upgrade them, and fill an empty categories table."""
    _create_or_upgrade(conn)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM categories)").fetchone()[0]:
        with conn:
            seed_categories(conn)


def _create_or_upgrade(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(
            f"BEGIN; {SCHEMA} {TRANSACTIONS_TABLE.format(name='transactions')} {TRANSACTION_INDEXES} "
            f"{SPLITS_AND_TAGS} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;"
        )
    elif version > SCHEMA_VERSION:
        raise RuntimeError(
            f"{settings.DB_PATH} was made by a newer version of moneyTracker "
            f"(database version {version}; this version reads up to {SCHEMA_VERSION})."
        )
    else:
        if version == 1:
            _upgrade_1_to_2(conn)
        if version <= 2:
            _upgrade_2_to_3(conn)
        if version <= 3:
            _upgrade_3_to_4(conn)


def _upgrade_1_to_2(conn):
    """
    Version 2 adds the rules table, a reason for each category, and 'seed' (a
    keyword from rule_mapping.json) as a category source. SQLite can't change
    a CHECK constraint in place, so the transactions table is copied into a new
    one, as its documentation recommends.
    """
    conn.execute("PRAGMA foreign_keys = OFF")  # only takes effect outside a transaction
    conn.executescript(f"""
        BEGIN;
        {TRANSACTIONS_TABLE.format(name='transactions_v2')}
        INSERT INTO transactions_v2 (id, date, amount_cents, description_raw, merchant, card,
                                     category, category_source, confidence, import_id, notes)
            SELECT id, date, amount_cents, description_raw, merchant, card, category,
                   CASE WHEN category IS NULL THEN NULL ELSE category_source END,  -- version 1 marked
                   CASE WHEN category IS NULL THEN NULL ELSE confidence END,       -- some uncategorized rows
                   import_id, notes
            FROM transactions;
        DROP TABLE transactions;
        ALTER TABLE transactions_v2 RENAME TO transactions;
        {TRANSACTION_INDEXES}
        CREATE TABLE rules (
            id          INTEGER PRIMARY KEY,
            pattern     TEXT NOT NULL,
            is_regex    INTEGER NOT NULL DEFAULT 0,
            category    TEXT NOT NULL REFERENCES categories (name) ON UPDATE CASCADE ON DELETE CASCADE,
            card        TEXT,
            min_cents   INTEGER,
            max_cents   INTEGER,
            created_at  TEXT NOT NULL
        );
        PRAGMA user_version = 2;
        COMMIT;
    """)
    problems = conn.execute("PRAGMA foreign_key_check").fetchall()
    conn.execute("PRAGMA foreign_keys = ON")
    if problems:
        raise RuntimeError(f"Upgrading the database left {len(problems)} broken references. Restore the backup.")


def _upgrade_2_to_3(conn):
    """Version 3 adds a monthly budget to each category, and trips."""
    conn.executescript(f"""
        BEGIN;
        ALTER TABLE categories ADD COLUMN budget_cents INTEGER CHECK (budget_cents > 0);
        {TRIPS_TABLE}
        PRAGMA user_version = 3;
        COMMIT;
    """)


def _upgrade_3_to_4(conn):
    """Version 4 adds split transactions and tags."""
    conn.executescript(f"""
        BEGIN;
        {SPLITS_AND_TAGS}
        PRAGMA user_version = 4;
        COMMIT;
    """)


def _has_table(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def spending_sql(conn):
    """
    SQL for your spending, to use in place of the transactions table: a row
    per transaction, or per part of a split one, with the transactions
    table's columns (amount_cents and category are the part's) and part (the
    split's id, or NULL). Parts someone paid you back for, and transactions
    with a tag that's left out, aren't in it.

    Works on a database from before splits and tags too, which the score API
    can open before the app has upgraded it.
    """
    columns = "t.id, t.date, t.description_raw, t.merchant, t.card, t.category_source, t.confidence, t.reason, t.notes"
    if not _has_table(conn, "splits"):
        return f"SELECT {columns}, t.amount_cents, t.category, NULL AS part FROM transactions t"
    return f"""
        SELECT {columns},
               CASE WHEN s.id IS NULL THEN t.amount_cents ELSE s.amount_cents END AS amount_cents,
               CASE WHEN s.id IS NULL THEN t.category ELSE s.category END AS category,
               s.id AS part
        FROM transactions t LEFT JOIN splits s ON s.transaction_id = t.id
        WHERE (s.id IS NULL OR s.category IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM transaction_tags tt JOIN tags g ON g.name = tt.tag
                          WHERE tt.transaction_id = t.id AND g.left_out)
    """


def fill_merchants(conn):
    """
    Work out the merchant of every transaction that doesn't have one yet, or
    of every transaction when the merchant-name cleaner has changed since
    the names were stored, so old and new transactions from one merchant
    still match.

    Returns:
        int: How many merchant names changed.
    """
    outdated = get_meta(conn, "merchant_cleaner") != merchant.version()
    rows = conn.execute(
        "SELECT id, description_raw, merchant FROM transactions" + ("" if outdated else " WHERE merchant IS NULL")
    ).fetchall()
    changes = [(name, row["id"]) for row in rows
               if (name := merchant.name(row["description_raw"])) != row["merchant"]]
    conn.executemany("UPDATE transactions SET merchant = ? WHERE id = ?", changes)
    if outdated:
        set_meta(conn, "merchant_cleaner", merchant.version())
    if changes:
        labels_changed(conn)
    return len(changes)


# ---------- Settings kept in the database ----------

def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_meta(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


def labels_changed(conn):
    """
    Note that categories, rules or labels changed, so the categorizer learns
    again before its next suggestion. Called in the same transaction as the change.
    """
    set_meta(conn, "labels_version", get_meta(conn, "labels_version", 0) + 1)


# ---------- Categories ----------

def load_category_config():
    """(name, necessity) pairs from config/necessity_mapping.json, in file order."""
    with open(os.path.join(settings.CONFIG_DIR, "necessity_mapping.json"), encoding="utf-8") as f:
        mapping = json.load(f)
    return [(name.strip(), necessity) for necessity, names in mapping.items() for name in names]


def seed_categories(conn):
    """
    Fill an empty categories table from necessity_mapping.json. After that,
    categories are changed on the Settings page.
    """
    palette = {name.lower(): (i, color) for i, (name, color) in enumerate(CATEGORY_PALETTE.items())}
    for position, (name, necessity) in enumerate(load_category_config()):
        order, color = palette.get(name.lower(), (len(palette) + position, OTHER_CATEGORY_COLOR))
        conn.execute(
            "INSERT OR IGNORE INTO categories (name, necessity, color, sort_order) VALUES (?, ?, ?, ?)",
            (name, necessity, color, order),
        )


# ---------- Moving root.csv into the database ----------

def legacy_rows(df, conn):
    """
    Turn rows of the old root.csv layout (Date, Amount, Description, Card,
    Category, Necessity) into transaction rows. Categories are respelled to
    match the categories table; a category it doesn't have is added.

    Raises:
        RuntimeError: If a column is missing or a date or amount can't be read.
    """
    missing = [col for col in ("Date", "Amount", "Description", "Card") if col not in df.columns]
    if missing:
        raise RuntimeError(f"root.csv has no {' or '.join(missing)} column.")

    dates = pd.to_datetime(df["Date"], format="ISO8601", errors="coerce")
    amounts = pd.to_numeric(df["Amount"], errors="coerce")
    unreadable = dates.isna() | amounts.isna()
    if unreadable.any():
        first = unreadable.idxmax()
        raise RuntimeError(
            f"Row {first + 2} of root.csv has a date or amount that can't be read: {df.loc[first].to_dict()}"
        )

    names = {row["name"].lower(): row["name"] for row in conn.execute("SELECT name FROM categories")}
    categories = df["Category"] if "Category" in df.columns else pd.Series(None, index=df.index, dtype=object)
    necessities = df["Necessity"] if "Necessity" in df.columns else pd.Series(None, index=df.index, dtype=object)

    rows = []
    for i in df.index:
        category = categories[i].strip() if isinstance(categories[i], str) else ""
        if not category or category.lower() == "uncategorized":
            category = None
        elif category.lower() in names:
            category = names[category.lower()]
        else:
            necessity = necessities[i] if necessities[i] in ("Needs", "Wants") else "Wants"
            conn.execute(
                "INSERT INTO categories (name, necessity, color, sort_order) VALUES (?, ?, ?, ?)",
                (category, necessity, OTHER_CATEGORY_COLOR, 100 + len(names)),
            )
            names[category.lower()] = category

        description, card = df.at[i, "Description"], df.at[i, "Card"]
        description = " ".join(description.split()) if isinstance(description, str) else ""
        rows.append((
            dates[i].strftime("%Y-%m-%d"),
            int(round(amounts[i] * 100)),
            description,
            merchant.name(description),
            card.strip() if isinstance(card, str) else "",
            category,
            "legacy" if category else None,
            None,
            None,
            None,
        ))
    return rows


def migrate_root_csv():
    """
    Move the transactions in root.csv, from before the database, into it. Runs
    once: only while the database has no transactions.

    The row count and every month's total are checked before the result is
    kept. root.csv is then renamed, so it isn't mistaken for live data.

    Returns:
        str or None: root.csv's new path, if it was moved.
    """
    csv_path = os.path.join(settings.PERSONAL_DIR, "root.csv")
    if not os.path.exists(csv_path):
        return None

    with connect() as conn:
        if conn.execute("SELECT EXISTS (SELECT 1 FROM transactions)").fetchone()[0]:
            print(f"[moneyTracker] Ignoring {csv_path}: the database already has transactions.")
            return None

        df = pd.read_csv(csv_path)
        rows = legacy_rows(df, conn)
        conn.executemany(INSERT_TRANSACTION, rows)

        expected = pd.Series([r[1] for r in rows], index=[r[0][:7] for r in rows], dtype="int64")
        expected = expected.groupby(level=0).sum().sort_index()
        stored = pd.read_sql_query(
            "SELECT substr(date, 1, 7) AS month, SUM(amount_cents) AS cents FROM transactions GROUP BY month",
            conn,
        ).set_index("month")["cents"].sort_index()
        if len(rows) != len(df) or not expected.equals(stored.astype("int64")):
            raise RuntimeError("Moving root.csv into the database didn't add up, so nothing was changed.")

        set_meta(conn, "migrated_from_csv", {"rows": len(rows), "at": dt.datetime.now().isoformat(timespec="seconds")})
        labels_changed(conn)

    new_path = os.path.join(settings.PERSONAL_DIR, f"root.migrated-{dt.datetime.now():%Y%m%d-%H%M%S}.csv")
    os.replace(csv_path, new_path)
    print(f"[moneyTracker] Moved {len(rows)} transactions from root.csv into {settings.DB_PATH}. "
          f"root.csv is now {os.path.basename(new_path)}.")
    return new_path


# ---------- Backups ----------

def backup(reason, unless_newer_than=None):
    """
    Copy the database into settings.BACKUP_DIR before a change, keeping the
    newest KEEP_BACKUPS copies. Does nothing in demo mode.

    Args:
        reason (str): Goes in the file name, e.g. 'import'.
        unless_newer_than (dt.timedelta): Skip the backup if the newest one is
            younger than this. For small, frequent changes such as picking a
            category, so a burst of clicks doesn't push out older backups.

    Returns:
        str or None: The backup's path.
    """
    if settings.DEMO_MODE or not os.path.exists(settings.DB_PATH):
        return None

    os.makedirs(settings.BACKUP_DIR, exist_ok=True)
    if unless_newer_than is not None:
        existing = [os.path.join(settings.BACKUP_DIR, f) for f in os.listdir(settings.BACKUP_DIR) if f.endswith(".db")]
        newest = max((os.path.getmtime(f) for f in existing), default=None)
        if newest is not None and dt.datetime.now().timestamp() - newest < unless_newer_than.total_seconds():
            return None

    path = os.path.join(settings.BACKUP_DIR, f"moneytracker-{dt.datetime.now():%Y%m%d-%H%M%S-%f}-{reason}.db")
    source, target = sqlite3.connect(settings.DB_PATH), sqlite3.connect(path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()

    backups = sorted(f for f in os.listdir(settings.BACKUP_DIR) if f.startswith("moneytracker-") and f.endswith(".db"))
    for old in backups[:-KEEP_BACKUPS]:
        os.remove(os.path.join(settings.BACKUP_DIR, old))
    return path
