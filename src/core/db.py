"""
The SQLite database that stores transactions, categories and imports.

Your own data lives in settings.DB_PATH. In demo mode the database is built in
memory from data/demo/demo.csv when the app starts, so the demo never reads or
writes personal data.

Settings are looked up when each function runs, not when this module is
imported, so tests can point the app at a temporary folder.
"""
import contextlib
import datetime as dt
import json
import os
import sqlite3

import pandas as pd

from config import settings

SCHEMA_VERSION = 1
KEEP_BACKUPS = 20

# Category colors, in stack and legend order (needs first). Neighbouring colors
# were checked to stay distinguishable for colour-blind viewers.
CATEGORY_PALETTE = {
    "Groceries": "#5A8F29",
    "Wellbeing/Health Care": "#D17A9B",
    "Transportation": "#3A6EA5",
    "Restaurants": "#C8553D",
    "Travel": "#14998A",
    "Recreation/entertainment": "#7B4F9D",
    "Shopping": "#D4A017",
    "Miscellaneous": "#A8435A",
}
OTHER_CATEGORY_COLOR = "#6E6E6E"  # for a category that isn't in the palette

SCHEMA = """
CREATE TABLE categories (
    name        TEXT PRIMARY KEY COLLATE NOCASE,
    necessity   TEXT NOT NULL CHECK (necessity IN ('Needs', 'Wants')),
    color       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL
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

-- amount_cents: purchases are positive, refunds negative.
-- category is NULL for an uncategorized transaction.
-- import_id is NULL for transactions from before the database (root.csv).
CREATE TABLE transactions (
    id               INTEGER PRIMARY KEY,
    date             TEXT NOT NULL,
    amount_cents     INTEGER NOT NULL,
    description_raw  TEXT NOT NULL,
    merchant         TEXT,
    card             TEXT NOT NULL,
    category         TEXT REFERENCES categories (name) ON UPDATE CASCADE,
    category_source  TEXT CHECK (category_source IN ('rule', 'memory', 'model', 'manual', 'legacy')),
    confidence       REAL,
    import_id        INTEGER REFERENCES imports (id) ON DELETE CASCADE,
    notes            TEXT
);
CREATE INDEX transactions_date ON transactions (date);
CREATE INDEX transactions_match ON transactions (date, amount_cents, card);

CREATE TABLE meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""

INSERT_TRANSACTION = """
    INSERT INTO transactions (date, amount_cents, description_raw, card, category, category_source, import_id)
    VALUES (?, ?, ?, ?, ?, ?, ?)
"""

_DEMO_URI = "file:moneytracker-demo?mode=memory&cache=shared"
_demo_keeper = None  # an open connection that keeps the in-memory demo database alive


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
    conn = _open(_DEMO_URI, uri=True) if settings.DEMO_MODE else _open(settings.DB_PATH)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    """
    Create or update the database. Called once when the app starts.

    Creates the tables on first run, keeps the categories in step with
    config/necessity_mapping.json, and moves an old root.csv into the database.
    """
    if settings.DEMO_MODE:
        _init_demo()
        return

    os.makedirs(settings.PERSONAL_DIR, exist_ok=True)
    with connect() as conn:
        _create_or_upgrade(conn)
        sync_categories(conn)
    migrate_root_csv()


def _create_or_upgrade(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(f"BEGIN; {SCHEMA} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;")
    elif version > SCHEMA_VERSION:
        raise RuntimeError(
            f"{settings.DB_PATH} was made by a newer version of moneyTracker "
            f"(database version {version}; this version reads up to {SCHEMA_VERSION})."
        )
    # Upgrades from older versions go here when the schema changes.


def _init_demo():
    global _demo_keeper
    if _demo_keeper is not None:
        return
    _demo_keeper = _open(_DEMO_URI, uri=True)
    with connect() as conn:
        _create_or_upgrade(conn)
        sync_categories(conn)
        conn.executemany(INSERT_TRANSACTION, legacy_rows(pd.read_csv(settings.DEMO_DATA_PATH), conn))


# ---------- Categories ----------

def load_category_config():
    """(name, necessity) pairs from config/necessity_mapping.json, in file order."""
    with open(os.path.join(settings.CONFIG_DIR, "necessity_mapping.json"), encoding="utf-8") as f:
        mapping = json.load(f)
    return [(name.strip(), necessity) for necessity, names in mapping.items() for name in names]


def sync_categories(conn):
    """
    Bring the categories table in step with necessity_mapping.json: add new
    categories, and update the spelling and need/want of existing ones.
    Categories are never deleted here, because transactions may still use them.
    """
    palette = {name.lower(): (i, color) for i, (name, color) in enumerate(CATEGORY_PALETTE.items())}
    for position, (name, necessity) in enumerate(load_category_config()):
        row = conn.execute("SELECT name, necessity FROM categories WHERE name = ?", (name,)).fetchone()
        if row is None:
            order, color = palette.get(name.lower(), (len(palette) + position, OTHER_CATEGORY_COLOR))
            conn.execute(
                "INSERT INTO categories (name, necessity, color, sort_order) VALUES (?, ?, ?, ?)",
                (name, necessity, color, order),
            )
        elif (row["name"], row["necessity"]) != (name, necessity):
            conn.execute("UPDATE categories SET name = ?, necessity = ? WHERE name = ?", (name, necessity, name))
            # Names match ignoring case, so a change of case alone may not cascade
            conn.execute("UPDATE transactions SET category = ? WHERE category = ?", (name, row["name"]))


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
        rows.append((
            dates[i].strftime("%Y-%m-%d"),
            int(round(amounts[i] * 100)),
            " ".join(description.split()) if isinstance(description, str) else "",
            card.strip() if isinstance(card, str) else "",
            category,
            "legacy",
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

        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated_from_csv', ?)",
            (json.dumps({"rows": len(rows), "at": dt.datetime.now().isoformat(timespec="seconds")}),),
        )

    new_path = os.path.join(settings.PERSONAL_DIR, f"root.migrated-{dt.datetime.now():%Y%m%d-%H%M%S}.csv")
    os.replace(csv_path, new_path)
    print(f"[moneyTracker] Moved {len(rows)} transactions from root.csv into {settings.DB_PATH}. "
          f"root.csv is now {os.path.basename(new_path)}.")
    return new_path


# ---------- Backups ----------

def backup(reason):
    """
    Copy the database into settings.BACKUP_DIR before a change, keeping the
    newest KEEP_BACKUPS copies. Does nothing in demo mode.

    Returns:
        str or None: The backup's path.
    """
    if settings.DEMO_MODE or not os.path.exists(settings.DB_PATH):
        return None

    os.makedirs(settings.BACKUP_DIR, exist_ok=True)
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
