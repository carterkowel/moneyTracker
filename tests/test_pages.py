"""The pages, through their real callbacks, called the way the browser calls them."""
import builtins
import glob
import json
import os
from urllib.parse import urlsplit

import dash
import pytest

from components.period_filter import MANUAL, period_ids, show_period_inputs
from core import categorize, db, importer, repo, splits
from core.cards import catalog as card_catalog
from core.plot_theme import DARK, DARK_STEPS, NEEDS_COLOR, NEUTRAL, NOT_SORTED_COLOR, WANTS_COLOR
from support import (
    BMO_CSV, BMO_PDF_LINES, SCOTIA_CSV, data_url, find_props, id_key, make_pdf, text_of, texts, transactions, values, write_root_csv,
    year_of_data,
)

PAGES = ["/", "/transactions", "/import", "/settings", "/tools/cards", "/tools/50_30_20", "/tools/recurring", "/help"]
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOWN, INLINE, HIDDEN = {"display": "block"}, {"display": "inline-block"}, {"display": "none"}
NO_DATA = "No transactions yet. Upload a statement to get started."

NEW_MERCHANTS_CSV = (
    "Following data is valid as of 20251201101010 (Year/Month/Day/Hour/Minute/Second)\n"
    "\n"
    "Item #,Card #,Transaction Date,Posting Date,Transaction Amount,Description\n"
    "1,'5191230000001234',20251103,20251104,48.00,KINTSUGI CERAMICS VANCOUVER BC\n"
    "2,'5191230000001234',20251105,20251106,22.40,SQ *THE BIRDHOUSE VANCOUVER BC\n"
    "3,'5191230000001234',20251112,20251113,12.50,STARBUCKS 0123 VANCOUVER BC\n"
).encode()


def period_values(page, preset, year=None, start=None, end=None):
    ids = {name: id_key(component_id) for name, component_id in period_ids(page).items()}
    return {(ids["preset"], "value"): preset, (ids["year"], "value"): year,
            (ids["dates"], "start_date"): start, (ids["dates"], "end_date"): end}


def load_years(data_dir, *years, extra=()):
    """Put year_of_data rows in the database the way an old install would: through root.csv."""
    write_root_csv(data_dir, [row for year in years for row in year_of_data(year)] + list(extra))
    db.init_db()


def ids_by_description():
    """{description: [transaction ids, newest first]}."""
    df = repo.load_transactions()
    return {d: group["id"].tolist() for d, group in df.groupby("Description", sort=False)}


def message_of(out, component_id):
    return texts(out[component_id]["children"])


def test_no_two_callbacks_set_the_same_output(client):
    """The browser refuses the whole app, every page blank, if two callbacks set one output without allow_duplicate."""
    outputs = [spec for cb in client.callbacks for spec in cb["output"].strip(".").split("...")]
    plain = [spec for spec in outputs if "@" not in spec]
    assert len(outputs) > 100 and sorted({s for s in plain if plain.count(s) > 1}) == []


# ---------- The Import page ----------

def upload(client, files):
    """Drop files on the Import page."""
    contents = [data_url(raw, "application/pdf" if raw.startswith(b"%PDF") else "text/csv") for raw, _ in files]
    return client.call(("import-upload", "contents"), {
        ("import-upload", "contents"): contents,
        ("import-upload", "filename"): [name for _, name in files],
    })


def show(client, store):
    """What the page shows for the files read."""
    return client.call(("import-store", "data"), {("import-store", "data"): store})


def import_files(client, store):
    return client.call(("import-button", "n_clicks"), {
        ("import-button", "n_clicks"): 1,
        ("import-store", "data"): store,
    })


# ---------- The Transactions page ----------

def grid_rows(layout):
    return find_props(layout, "tx-grid")["rowData"]


def page_state(view="all", limit=5):
    return {("tx-view", "value"): view, ("review-limit", "data"): limit}


def pick(client, transaction_id, category, similar=None, always=False):
    """Click a category's button on an item in the review list, with its checkboxes set."""
    txn = str(transaction_id)
    button = {"type": "review-pick", "txn": txn, "category": category}
    state = {
        (id_key(button), "n_clicks"): 1,
        (id_key({"type": "review-always", "txn": txn}), "value"): always,
        **page_state(),
    }
    if similar is not None:  # the checkbox is only there when the merchant has others to review
        state[(id_key({"type": "review-similar", "txn": txn}), "value")] = similar
    return client.call((button, "n_clicks"), state)


def edit_cell(client, transaction_id, column, value, old=None):
    """Change a cell in the table."""
    change = {"rowIndex": 0, "rowId": str(transaction_id), "data": {"id": str(transaction_id)},
              "oldValue": old, "value": value, "colId": column}
    return client.call(("tx-grid", "cellValueChanged"), {("tx-grid", "cellValueChanged"): [change], **page_state()})


def undo(client, undo_store):
    return client.call(("tx-undo", "n_clicks"), {
        ("tx-undo", "n_clicks"): 1, ("tx-undo-store", "data"): undo_store, **page_state(),
    })


def set_selected(client, transaction_ids, category):
    return client.call(("bulk-apply", "n_clicks"), {
        ("bulk-apply", "n_clicks"): 1,
        ("tx-grid", "selectedRows"): [{"id": str(i)} for i in transaction_ids],
        ("bulk-category", "value"): category,
        **page_state(),
    })


def open_details(client, transaction_ids):
    return client.call(("details-open", "n_clicks"), {
        ("details-open", "n_clicks"): 1,
        ("tx-grid", "selectedRows"): [{"id": str(i)} for i in transaction_ids],
    })


def save_details(client, transaction_id, date, amount, notes=""):
    return client.call(("details-save", "n_clicks"), {
        ("details-save", "n_clicks"): 1,
        ("details-id", "data"): transaction_id,
        ("details-date", "value"): date,
        ("details-amount", "value"): amount,
        ("details-notes", "value"): notes,
        **page_state(),
    })


# ---------- The Settings page ----------

def edit_category(client, name):
    button = {"type": "category-edit", "name": name}
    return client.call((button, "n_clicks"), {(id_key(button), "n_clicks"): 1})


def save_category(client, editing, name, necessity, color):
    return client.call(("category-save", "n_clicks"), {
        ("category-save", "n_clicks"): 1,
        ("category-editing", "data"): editing,
        ("category-name", "value"): name,
        ("category-necessity", "value"): necessity,
        ("category-color", "value"): color,
    })


def add_rule(client, pattern, category, is_regex=False, apply=True):
    return client.call(("rule-add", "n_clicks"), {
        ("rule-add", "n_clicks"): 1,
        ("rule-pattern", "value"): pattern,
        ("rule-regex", "value"): is_regex,
        ("rule-category", "value"): category,
        ("rule-apply", "value"): apply,
    })


# ---------- The Overview and the tools ----------

def overview_values(preset="by_year", year=2025, card="all", category="all", group="Category", **period):
    return {
        **period_values("overview", preset, year=year, **period),
        ("ov-card", "value"): card,
        ("ov-category", "value"): category,
        ("ov-group", "value"): group,
    }


def overview(client, **choices):
    """The Overview for one set of filters; by default, all of 2025 by category."""
    return client.call((period_ids("overview")["preset"], "value"), overview_values(**choices))


def drill(client, trigger, value=1, **choices):
    """Click a month in the chart, or a name in a table."""
    component_id, prop = trigger
    return client.call(trigger, {(id_key(component_id), prop): value, **overview_values(**choices)},
                       status=200 if value else 204)


def bars(out):
    return [trace for trace in out["ov-chart"]["figure"]["data"] if trace["type"] == "bar"]


# Made-up cards, so these tests don't change when real cards do. Two have the ids of cards in the test data.
TEST_CARDS = [
    {"id": "bmo_cashback", "name": "Grocer Card", "short": "Grocer", "base": 0.5,
     "tiers": [{"categories": ["groceries"], "rate": 3, "cap": 500, "per": "month"}]},
    {"id": "scotia_scene", "name": "Flat Card", "short": "Flat", "base": 1},
    {"id": "fee_card", "name": "Fee Card", "short": "Fee", "base": 5, "annual_fee": 120, "first_year_fee": 0,
     "welcome": {"text": "A made-up offer", "value": 50}, "source_url": "https://example.com/fee-card",
     "last_verified": "2026-01-01"},
]


@pytest.fixture
def test_cards(monkeypatch):
    with open(card_catalog.REWARD_CATEGORIES_FILE, encoding="utf-8") as f:
        categories = json.load(f)
    built = card_catalog.build({"last_checked": "2026-01-01", "cards": TEST_CARDS}, categories)
    monkeypatch.setattr(card_catalog, "load", lambda: built)
    return built


def spend_ids(catalog):
    return [{"type": "cards-spend", "key": key} for key in catalog.keys]


def cards_spending(client, catalog, preset, **period):
    """What the card comparison fills in for a period: (store, {kind: amount per year}, cards shown)."""
    values = {**period_values("cards", preset, **period),
              **{(id_key(spend_id), "value"): None for spend_id in spend_ids(catalog)}}
    out = client.call((period_ids("cards")["preset"], "value"), values, output="cards-actual.data")
    amounts = {json.loads(key)["key"]: props["value"] for key, props in out.items() if key.startswith("{")}
    return out["cards-actual"]["data"], amounts, out["cards-compare"]["value"]


def compare_cards(client, catalog, store, amounts, first_year=False, custom=None, shown=None):
    values = {("cards-actual", "data"): store, ("cards-first-year", "value"): first_year,
              ("cards-custom", "data"): custom, ("cards-compare", "value"): shown}
    for spend_id in spend_ids(catalog):
        values[(id_key(spend_id), "value")] = amounts.get(spend_id["key"])
        values[(id_key(spend_id), "id")] = spend_id
    return client.call(("cards-actual", "data"), values, output="cards-ranking.children")


def words(tree):
    """The text of a serialized layout as one string, pieces joined by spaces."""
    return " ".join(texts(tree))


def table_rows(table, part="Tbody"):
    """The text of each cell, row by row, in one part of a serialized html.Table."""
    section = next(c for c in table["props"]["children"] if c["type"] == part)
    rows = section["props"]["children"]
    rows = rows if isinstance(rows, list) else [rows]
    return [[" ".join(texts(cell)) for cell in row["props"]["children"]] for row in rows]


def edit_custom(client, trigger=("custom-add", "n_clicks"), value=1, saved=None, status=200, name=None, fee=None,
                base=None, bonuses=()):
    values = {(id_key(trigger[0]), trigger[1]): value, ("custom-name", "value"): name, ("custom-fee", "value"): fee,
              ("custom-base", "value"): base, ("cards-custom", "data"): saved}
    for row in range(3):
        kind, pct, cap = bonuses[row] if row < len(bonuses) else (None, None, None)
        values[(id_key({"type": "custom-kind", "row": row}), "value")] = kind
        values[(id_key({"type": "custom-rate", "row": row}), "value")] = pct
        values[(id_key({"type": "custom-cap", "row": row}), "value")] = cap
    return client.call(trigger, values, output="cards-custom.data", status=status)


def budget(client, preset, **period):
    """The card spending the budget page fills in for a period."""
    return client.call((period_ids("budget")["preset"], "value"), period_values("budget", preset, **period),
                       output="needs-cc.value")


def budget_split(client, income=None, needs_cc=None, housing=None, needs_other=None, wants_cc=None,
                 wants_other=None, savings=None):
    out = client.call(("budget-income", "value"), {
        ("budget-income", "value"): income, ("needs-cc", "value"): needs_cc, ("needs-housing", "value"): housing,
        ("needs-other", "value"): needs_other, ("wants-cc", "value"): wants_cc,
        ("wants-other", "value"): wants_other, ("savings-input", "value"): savings,
    }, output="budget-result.children")
    return out["budget-result"]["children"]


def budget_trend(client, preset, income=None, housing=None, needs_other=None, wants_other=None, **period):
    out = client.call((period_ids("budget")["preset"], "value"), {
        **period_values("budget", preset, **period),
        ("budget-income", "value"): income, ("needs-housing", "value"): housing,
        ("needs-other", "value"): needs_other, ("wants-other", "value"): wants_other,
    }, output="budget-trend.figure")
    return out["budget-trend"]["figure"], out["budget-legend"]["children"]


# ---------- A new install ----------

def test_every_page_works_with_no_data(client):
    for path in PAGES:
        assert client.visit(path)

    welcome = "No transactions yet. Import a statement to get started."
    assert "".join(texts(find_props(client.visit("/"), "ov-empty"))) == welcome
    page = client.visit("/transactions")
    assert "".join(texts(find_props(page, "review-panel"))) == welcome
    assert grid_rows(page) == []
    assert texts(find_props(client.visit("/import"), "import-card-status")) == [NO_DATA]

    page = client.visit("/settings")
    assert "Groceries" in texts(find_props(page, "categories-table"))
    assert "No rules yet" in text_of(find_props(page, "rules-table"))
    status = texts(find_props(page, "categorizer-status"))
    assert status[0].startswith("Learned from 0 transactions you labeled, across 0 merchants: categories you picked "
                                "or accepted, your rules' and the old CSV's, never its own guesses.")
    assert status[1] == f"The model starts once you've labeled {categorize.MIN_EXAMPLES} transactions."
    assert find_props(page, "backtest-result")["children"] is None

    # The budget starts with typing your own numbers; the card comparison with amounts you type
    assert find_props(client.visit("/tools/50_30_20"), period_ids("budget")["preset"])["value"] == MANUAL
    catalog = card_catalog.load()
    assert find_props(client.visit("/tools/cards"), {"type": "cards-spend", "key": "groceries"}) is not None
    store, amounts, _ = cards_spending(client, catalog, "all")
    assert set(amounts.values()) == {0}
    out = compare_cards(client, catalog, store, {**amounts, "groceries": 1000})
    assert "Your cards now" not in words(out["cards-ranking"])
    assert words(out["cards-ranking-note"]).endswith("on your what-if spending of $1,000 a year.")


# ---------- Help ----------

def hrefs(tree):
    """Where every link in a serialized layout goes."""
    if isinstance(tree, list):
        return [href for item in tree for href in hrefs(item)]
    if not isinstance(tree, dict):
        return []
    props = tree.get("props")
    own = [props["href"]] if isinstance(props, dict) and isinstance(props.get("href"), str) else []
    return own + [href for value in tree.values() for href in hrefs(value)]


def test_help_says_how_to_use_the_app(client, monkeypatch):
    from pages.help.components import DESK_GADGET

    assert "/help" in hrefs(client.http.get("/_dash-layout").get_json()), "Help is in the navigation bar"
    monkeypatch.delenv("MONEYTRACKER_MQTT_HOST", raising=False)
    page = client.visit("/help")
    shown = texts(page)
    assert "How to use moneyTracker" in shown and "BMO CashBack Mastercard:" in shown
    assert DESK_GADGET not in shown, "no gadget to send the score to"

    # Every link goes to one of the app's pages
    links = hrefs(page)
    assert len(links) > 15
    assert {urlsplit(href).path for href in links} <= {p["path"] for p in dash.page_registry.values()}

    # The tick boxes are kept in the browser, and counted
    checks = find_props(page, "help-checks")
    keys = [option["value"] for option in checks["options"]]
    assert keys == ["bmo", "gaps", "month", "yours", "split", "whatif", "merchant", "copies", "learn"]
    assert (checks["persistence"], checks["persistence_type"], checks["value"]) == (True, "local", [])
    out = client.call(("help-checks", "value"), {("help-checks", "value"): ["month", "bmo", "gone"]})
    assert out["help-tally"]["children"] == "2 of 9 checked", "a key from an older version isn't counted"

    monkeypatch.setenv("MONEYTRACKER_MQTT_HOST", "broker.example")
    assert DESK_GADGET in texts(client.visit("/help"))


# ---------- Importing ----------

def test_upload_limits(client):
    upload_box = find_props(client.visit("/import"), "import-upload")
    assert upload_box["accept"] == ".csv,.pdf"
    assert upload_box["max_size"] == importer.MAX_UPLOAD_BYTES
    assert upload_box["disabled"] is False

    resp = client.http.post("/_dash-update-component", data=b"x" * (33 * 1024 * 1024), content_type="application/json")
    assert resp.status_code == 413


def test_uploads_are_read_in_memory_and_names_never_become_paths(client, data_dir, monkeypatch):
    writes = []
    real_open = builtins.open

    def spy_open(file, mode="r", *args, **kwargs):
        if any(m in mode for m in "wax+"):
            writes.append((file, mode))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    out = upload(client, [
        (b"hello", "../../pwned.txt"),
        (BMO_CSV, "..\\..\\pwned2.csv"),
        (make_pdf(["hi"]), "C:/Windows/Temp/pwned3.pdf"),
        (SCOTIA_CSV, "/tmp/pwned4-momentum.csv"),
    ])

    assert writes == []
    assert message_of(out, "import-problems") == [
        "../../pwned.txt: skipped. Unrecognized file. Upload a BMO or Scotia CSV export, or a BMO PDF statement.",
        "C:/Windows/Temp/pwned3.pdf: skipped. This PDF doesn't look like a BMO CashBack statement, "
        "the only PDF supported so far.",
    ]
    files = out["import-store"]["data"]["files"]
    assert [(f["name"], f["card"]) for f in files] == [
        ("..\\..\\pwned2.csv", "bmo_cashback"), ("/tmp/pwned4-momentum.csv", "scotia_momentum")]
    found = glob.glob(os.path.join(REPO_ROOT, "**", "pwned*"), recursive=True)
    found += glob.glob(os.path.join(str(data_dir.parent), "**", "pwned*"), recursive=True)
    assert found == []


def test_import_then_undo(client):
    out = upload(client, [(BMO_CSV, "bmo.csv")])
    store = out["import-store"]["data"]
    assert out["import-problems"]["children"] is None
    assert out["import-upload"]["contents"] is None, "cleared, so the same file can be dropped again"

    out = show(client, store)
    assert out["import-button"]["children"] == "Import 3 transactions"
    assert out["import-button"]["disabled"] is False and out["import-actions"]["style"] == SHOWN
    summary = texts(out["import-files"]["children"])
    assert summary[:3] == ["bmo.csv", "BMO CashBack CSV",
                           "Nov 3, 2025 to Nov 15, 2025 · 3 new transactions · $58.17 in purchases"]
    assert "Kept 1 refund, which lower your spending: AMAZON.CA RETURN AMAZON.CA ON -$20.00" in summary
    assert "Left out 2 payments and reward credits ($525.00)" in summary
    preview = out["import-preview"]["children"]
    assert "3 new transactions: 3 labeled automatically." in texts(preview)
    rows = {row["Description"]: row for row in find_props(preview, "import-preview-grid")["rowData"]}
    assert (rows["SAVE ON FOODS #2231 VANCOUVER BC"]["Category"], rows["STARBUCKS 0123 VANCOUVER BC"]["Category"]) \
        == ("Groceries", "Restaurants")

    out = import_files(client, store)
    assert message_of(out, "import-result") == ["Added 3 new transactions: $58.17 in purchases, $20.00 in refunds."]
    batch_id = out["import-batch"]["data"]
    assert batch_id and out["import-undo"]["style"] == INLINE
    assert out["import-store"]["data"] is None, "used up, so a second click can't import them twice"
    assert "BMO CashBack" in texts(out["import-card-status"]["children"])

    df = repo.load_transactions()
    assert df["Date"].dt.strftime("%Y-%m-%d").tolist() == ["2025-11-12", "2025-11-05", "2025-11-03"]
    saved = df.set_index("Description").loc["SAVE ON FOODS #2231 VANCOUVER BC"]
    assert saved[["Merchant", "Category", "Source"]].tolist() == ["SAVE ON FOODS", "Groceries", "seed"]

    # The same statement again adds nothing
    out = import_files(client, store)
    assert message_of(out, "import-result") == ["No new transactions found. Skipped 3 already in your data."]
    assert out["import-batch"]["data"] is None and out["import-undo"]["style"] == HIDDEN
    assert len(repo.load_transactions()) == 3

    out = client.call(("import-undo", "n_clicks"), {("import-undo", "n_clicks"): 1, ("import-batch", "data"): batch_id})
    assert message_of(out, "import-result") == ["Import undone: removed 3 transactions."]
    assert out["import-batch"]["data"] is None and out["import-undo"]["style"] == HIDDEN
    assert texts(out["import-card-status"]["children"]) == [NO_DATA]
    assert repo.load_transactions().empty

    out = import_files(client, None)
    assert message_of(out, "import-result") == ["Nothing to import. Drop a statement first."]


def test_a_pdf_statement_after_the_csv_adds_only_whats_new(client):
    """The PDF and CSV readers give a purchase the same date and amount, so the PDF's copies are noticed."""
    import_files(client, upload(client, [(BMO_CSV, "bmo.csv")])["import-store"]["data"])

    # The statement for the same days, plus a purchase made after the CSV was downloaded
    lines = BMO_PDF_LINES[:-2] + ["Nov. 20", "Nov. 21", "PETRO-CANADA 1234 VANCOUVER BC", "61.20",
                                  "Subtotal for card number XXXX XXXX XXXX 1234", "$119.37"]
    store = upload(client, [(make_pdf(lines), "statement.pdf")])["import-store"]["data"]
    out = show(client, store)
    assert out["import-button"]["children"] == "Import 1 transaction"
    out = import_files(client, store)
    assert message_of(out, "import-result")[0].startswith("Added 1 new transaction: $61.20 in purchases.")
    df = repo.load_transactions()
    assert sorted(df["Amount"]) == [-20.00, 12.50, 45.67, 61.20]


def test_new_merchants_wait_for_review(client):
    store = upload(client, [(NEW_MERCHANTS_CSV, "bmo.csv")])["import-store"]["data"]
    preview = show(client, store)["import-preview"]["children"]
    assert "3 new transactions: 1 labeled automatically, 2 left for you to categorize." in texts(preview)
    rows = find_props(preview, "import-preview-grid")["rowData"]
    assert [(row["Description"], row["review"]) for row in rows][:2] == [
        ("KINTSUGI CERAMICS VANCOUVER BC", True), ("SQ *THE BIRDHOUSE VANCOUVER BC", True)], "ones to check first"

    out = import_files(client, store)
    assert "2 transactions to check. " in message_of(out, "import-result")
    assert '"href": "/transactions?view=review"' in text_of(out["import-result"])

    # The link opens the Transactions page on the transactions to review
    page = client.visit("/transactions", search="?view=review")
    assert find_props(page, "tx-view")["value"] == "review"
    assert [row["Description"] for row in grid_rows(page)] == [
        "SQ *THE BIRDHOUSE VANCOUVER BC", "KINTSUGI CERAMICS VANCOUVER BC"]


def test_a_scotia_csv_asks_which_card(client):
    store = upload(client, [(SCOTIA_CSV, "scotia.csv")])["import-store"]["data"]
    assert store["files"][0]["card"] is None

    out = show(client, store)
    assert out["import-button"]["children"] == "Choose the card for each statement first"
    assert out["import-button"]["disabled"] is True
    card = {"type": "import-card", "file": 0}
    assert [o["value"] for o in find_props(out["import-files"]["children"], card)["options"]] == [
        "scotia_momentum", "scotia_scene"]

    store = client.call((card, "value"), {(id_key(card), "value"): "scotia_scene", ("import-store", "data"): store},
                        )["import-store"]["data"]
    assert store["files"][0]["card"] == "scotia_scene"
    assert {row["Card"] for row in store["transactions"]} == {"scotia_scene"}
    assert show(client, store)["import-button"]["children"] == "Import 3 transactions"

    # The next Scotia CSV starts with the card chosen last time
    store = upload(client, [(SCOTIA_CSV, "scotia.csv")])["import-store"]["data"]
    assert (store["files"][0]["card"], store["files"][0]["card_from"]) == ("scotia_scene", "last time")


def test_a_file_with_nothing_to_import(client):
    out = upload(client, [(b"hello", "notes.txt")])
    assert out["import-store"]["data"] is None
    assert message_of(out, "import-problems") == [
        "notes.txt: skipped. Unrecognized file. Upload a BMO or Scotia CSV export, or a BMO PDF statement."]

    out = show(client, None)
    assert out["import-button"]["disabled"] is True and out["import-actions"]["style"] == HIDDEN


# ---------- The Transactions page ----------

def test_pages_show_new_data_without_a_restart(client, data_dir):
    load_years(data_dir, 2024, 2025)

    rows = grid_rows(client.visit("/transactions"))
    assert len(rows) == 26
    assert set(rows[0]) == {"id", "Date", "Description", "Amount", "Card", "Category", "Necessity", "How", "Why",
                            "Tags", "Notes", "review", "split"}
    assert (rows[0]["Date"], rows[0]["Card"], rows[0]["How"]) == ("2025-12-15", "BMO CashBack", "Old CSV")

    for path, page in [("/", "overview"), ("/tools/cards", "cards"), ("/tools/50_30_20", "budget")]:
        layout = client.visit(path)
        year = find_props(layout, period_ids(page)["year"])
        assert year["value"] == 2025 and [o["value"] for o in year["options"]] == [2025, 2024]
        dates = find_props(layout, period_ids(page)["dates"])
        assert (dates["start_date"], dates["end_date"]) == ("2024-01-15", "2025-12-15")


def review_data(data_dir):
    """A year of categorized spending and six transactions nobody has categorized."""
    unknown = [
        ("2025-11-20", 22.40, "SQ *THE BIRDHOUSE VANCOUVER BC"),
        ("2025-11-14", 48.00, "KINTSUGI CERAMICS VANCOUVER BC"),
        ("2025-11-02", 18.00, "SQ *THE BIRDHOUSE VANCOUVER BC"),
        ("2025-10-30", 9.99, "ZORBAS BAKERY"),
        ("2025-10-21", 64.00, "HARBOUR KAYAK RENTALS"),
        ("2025-10-05", 31.50, "GREENLEAF NURSERY"),
    ]
    load_years(data_dir, 2025, extra=[[d, a, desc, "bmo_cashback", "Uncategorized", "Unknown"] for d, a, desc in unknown])


def test_reviewing(client, data_dir):
    review_data(data_dir)
    ids = ids_by_description()
    birdhouse, older_birdhouse = ids["SQ *THE BIRDHOUSE VANCOUVER BC"]
    [kintsugi] = ids["KINTSUGI CERAMICS VANCOUVER BC"]

    page = client.visit("/transactions")
    panel = find_props(page, "review-panel")
    assert "To review · 6" in texts(panel)
    assert text_of(panel).count("mt-review-item") == 5
    assert "Show all 6" in texts(panel)
    assert find_props(panel, {"type": "review-similar", "txn": str(birdhouse)})["label"] == \
        "Also the 1 other one from THE BIRDHOUSE"
    assert [row["id"] for row in grid_rows(page) if row["review"]] == [str(i) for i in (
        birdhouse, kintsugi, older_birdhouse, *ids["ZORBAS BAKERY"], *ids["HARBOUR KAYAK RENTALS"],
        *ids["GREENLEAF NURSERY"])]

    out = client.call(("review-more", "n_clicks"), {("review-more", "n_clicks"): 1})
    limit = out["review-limit"]["data"]
    out = client.call(("review-limit", "data"), {("review-limit", "data"): limit})
    assert text_of(out["review-panel"]).count("mt-review-item") == 6

    # One click for both Birdhouse transactions, and a rule for the merchant
    out = pick(client, birdhouse, "Restaurants", similar=True, always=True)
    assert message_of(out, "tx-message") == [
        "Set 2 transactions to Restaurants. New rule: THE BIRDHOUSE is always Restaurants."]
    assert out["tx-undo"]["style"] == INLINE
    assert "To review · 4" in texts(out["review-panel"]["children"])
    df = repo.load_transactions().set_index("id")
    assert df.loc[[birdhouse, older_birdhouse], "Category"].tolist() == ["Restaurants", "Restaurants"]
    assert df.loc[birdhouse, "Source"] == "manual"
    assert repo.rules()[["pattern", "category"]].values.tolist() == [["THE BIRDHOUSE", "Restaurants"]]

    out = undo(client, out["tx-undo-store"]["data"])
    assert message_of(out, "tx-message") == ["Undone."]
    assert out["tx-undo"]["style"] == HIDDEN
    assert "To review · 6" in texts(out["review-panel"]["children"])
    assert repo.rules().empty
    assert repo.load_transactions().set_index("id").loc[birdhouse, "Category"] == "Uncategorized"

    # Only this one, and without a rule
    out = pick(client, birdhouse, "Restaurants", similar=False)
    assert message_of(out, "tx-message") == ["Set 1 transaction to Restaurants."]
    assert repo.load_transactions().set_index("id").loc[older_birdhouse, "Category"] == "Uncategorized"

    # A category that isn't suggested, from the dropdown
    other = {"type": "review-other", "txn": str(kintsugi)}
    out = client.call((other, "value"), {(id_key(other), "value"): "Shopping", **page_state()})
    assert message_of(out, "tx-message") == ["Set 1 transaction to Shopping."]

    # The categorizer's unsure guesses can be accepted all at once
    [zorbas] = ids["ZORBAS BAKERY"]
    repo.set_category([zorbas], "Groceries", source="model", confidence=0.6, reason="Similar to SAVE ON FOODS")
    panel = find_props(client.visit("/transactions"), "review-panel")
    assert "Accept the 1 suggested category" in texts(panel)
    out = client.call(("review-accept-all", "n_clicks"), {("review-accept-all", "n_clicks"): 1, **page_state()})
    assert message_of(out, "tx-message") == ["Accepted 1 suggested category."]
    saved = repo.load_transactions().set_index("id").loc[zorbas]
    assert saved[["Category", "Source"]].tolist() == ["Groceries", "manual"]


def test_editing_in_the_table(client, data_dir):
    load_years(data_dir, 2025)
    groceries = ids_by_description()["SAVE ON FOODS"]
    newest = groceries[0]

    out = edit_cell(client, newest, "Category", "Restaurants", old="Groceries")
    assert message_of(out, "tx-message") == ["Set to Restaurants."]
    assert out["tx-undo"]["style"] == INLINE
    row = next(r for r in out["tx-grid"]["rowData"] if r["id"] == str(newest))
    assert (row["Category"], row["Necessity"], row["How"]) == ("Restaurants", "Wants", "You")
    saved = repo.load_transactions().set_index("id").loc[newest]
    assert saved[["Category", "Necessity", "Source"]].tolist() == ["Restaurants", "Wants", "manual"]

    out = undo(client, out["tx-undo-store"]["data"])
    assert message_of(out, "tx-message") == ["Undone."]
    assert repo.load_transactions().set_index("id").loc[newest, "Category"] == "Groceries"

    # A category that doesn't exist is refused, and the table is redrawn so the cell goes back
    out = edit_cell(client, newest, "Category", "Nope")
    assert message_of(out, "tx-message") == ["'Nope' isn't one of your categories."]
    assert next(r for r in out["tx-grid"]["rowData"] if r["id"] == str(newest))["Category"] == "Groceries"

    out = edit_cell(client, newest, "Notes", "birthday dinner")
    assert message_of(out, "tx-message") == ["Note saved."]
    assert repo.load_transactions().set_index("id").loc[newest, "Notes"] == "birthday dinner"

    # Several at once
    out = set_selected(client, groceries[:2], "Shopping")
    assert message_of(out, "tx-message") == ["Set 2 transactions to Shopping."]
    assert repo.load_transactions().set_index("id").loc[groceries[:3], "Category"].tolist() == [
        "Shopping", "Shopping", "Groceries"]
    assert message_of(set_selected(client, [], "Shopping"), "tx-message") == ["Tick the transactions to change first."]
    assert message_of(set_selected(client, groceries[:2], None), "tx-message") == ["Choose a category first."]

    # The views, and the search box
    assert client.call(("tx-view", "value"), {("tx-view", "value"): "uncategorized"})["tx-grid"]["rowData"] == []
    assert len(client.call(("tx-view", "value"), {("tx-view", "value"): "all"})["tx-grid"]["rowData"]) == 13
    patch = client.call(("tx-search", "value"), {("tx-search", "value"): "save on"})["tx-grid"]["dashGridOptions"]
    assert patch["operations"] == [{"operation": "Assign", "location": ["quickFilterText"], "params": {"value": "save on"}}]


def test_editing_one_transactions_details(client, data_dir):
    load_years(data_dir, 2025)
    groceries = ids_by_description()["SAVE ON FOODS"]
    newest = groceries[0]

    out = open_details(client, groceries[:2])
    assert out["details-dialog"]["is_open"] is False
    assert message_of(out, "tx-message") == ["Tick one transaction to edit its details."]

    out = open_details(client, [newest])
    assert out["details-dialog"]["is_open"] is True and out["details-id"]["data"] == newest
    assert (out["details-description"]["children"], out["details-date"]["value"], out["details-amount"]["value"],
            out["details-notes"]["value"]) == ("SAVE ON FOODS", "2025-12-15", 100.0, "")

    out = save_details(client, newest, "2025-12-15", None)
    assert out["details-error"]["children"] == "Enter the amount." and out["details-dialog"]["is_open"] is True
    out = save_details(client, newest, "nope", 100)
    assert out["details-error"]["children"] == "'nope' isn't a date. Use YYYY-MM-DD."

    out = save_details(client, newest, "2025-12-14", 99.5, "split with a friend")
    assert message_of(out, "tx-message") == ["Saved."]
    assert out["details-dialog"]["is_open"] is False and out["tx-undo"]["style"] == INLINE
    saved = repo.load_transactions().set_index("id").loc[newest]
    assert (f"{saved['Date']:%Y-%m-%d}", saved["Amount"], saved["Notes"]) == ("2025-12-14", 99.5, "split with a friend")

    out = save_details(client, newest, "2025-12-14", 99.5, "split with a friend")
    assert message_of(out, "tx-message") == ["Nothing changed."] and out["details-dialog"]["is_open"] is False

    out = undo(client, {"snapshot": repo.snapshot([newest])})
    assert message_of(out, "tx-message") == ["Undone."]

    out = client.call(("details-cancel", "n_clicks"), {("details-cancel", "n_clicks"): 1})
    assert out["details-dialog"]["is_open"] is False


def test_export(client, data_dir):
    load_years(data_dir, 2025)
    download = client.call(("export-csv-btn", "n_clicks"), {("export-csv-btn", "n_clicks"): 1})["export-download"]["data"]
    assert download["filename"].startswith("moneytracker-") and download["filename"].endswith(".csv")
    lines = download["content"].splitlines()
    assert lines[0] == "Date,Amount,Description,Card,Category,Necessity,Tags,Split,Notes"
    assert len(lines) == 14


# ---------- The Settings page ----------

def test_categories(client, data_dir):
    load_years(data_dir, 2025)

    out = client.call(("category-add", "n_clicks"), {("category-add", "n_clicks"): 1})
    assert out["category-dialog"]["is_open"] is True and out["category-editing"]["data"] is None
    assert out["category-title"]["children"] == "Add a category"
    assert out["category-existing"]["style"] == HIDDEN
    color = out["category-color"]["value"]
    assert color == db.OTHER_CATEGORY_COLOR, "every palette color is taken"

    out = save_category(client, None, "Gifts", None, color)
    assert out["category-error"]["children"] == "Choose Needs or Wants." and out["category-dialog"]["is_open"] is True
    out = save_category(client, None, "Gifts", "Wants", color)
    assert message_of(out, "categories-message") == ["Added Gifts."]
    assert out["category-dialog"]["is_open"] is False
    assert "Gifts" in texts(out["categories-table"]["children"]) and "Gifts" in out["rule-category"]["options"]

    out = edit_category(client, "Groceries")
    assert out["category-title"]["children"] == "Edit Groceries" and out["category-name"]["value"] == "Groceries"
    assert out["category-existing"]["style"] == {}
    assert out["category-delete"]["disabled"] is True
    assert out["category-delete-help"]["children"] == (
        "12 transactions use it, so it can't be deleted. Merge it into another category instead.")
    assert "Groceries" not in out["category-merge-into"]["options"]

    out = save_category(client, "Gifts", "Presents", "Wants", color)
    assert message_of(out, "categories-message") == ["Renamed Gifts to Presents."]

    # Merging moves the transactions, after asking
    def merge(name, into, submit=False):
        trigger = ("category-merge-confirm", "submit_n_clicks") if submit else ("category-merge", "n_clicks")
        return client.call(trigger, {trigger: 1, ("category-editing", "data"): name,
                                     ("category-merge-into", "value"): into})

    assert merge("Travel", None)["category-error"]["children"] == "Choose the category to merge into."
    out = merge("Travel", "Presents")
    assert out["category-merge-confirm"] == {
        "displayed": True,
        "message": "Move 1 transaction and 0 rules from Travel to Presents, and remove Travel? A backup is saved first.",
    }
    out = merge("Travel", "Presents", submit=True)
    assert message_of(out, "categories-message") == ["Merged Travel into Presents: moved 1 transaction."]
    assert repo.load_transactions().set_index("Description").loc["AIR CANADA", "Category"] == "Presents"
    assert "Travel" not in repo.category_names()

    # Deleting: only a category nothing uses
    def delete(name, submit=False):
        trigger = ("category-delete-confirm", "submit_n_clicks") if submit else ("category-delete", "n_clicks")
        return client.call(trigger, {trigger: 1, ("category-editing", "data"): name})

    assert delete("Presents", submit=True)["category-error"]["children"].startswith("1 transaction uses 'Presents'")
    repo.add_category("Temp", "Needs", "#5A8F29")
    assert delete("Temp")["category-delete-confirm"] == {"displayed": True, "message": "Delete Temp?"}
    out = delete("Temp", submit=True)
    assert message_of(out, "categories-message") == ["Deleted Temp."]
    assert "Temp" not in repo.category_names()


def test_rules(client, data_dir):
    load_years(data_dir, 2025, extra=[
        ["2025-05-05", 5.0, "JJ BEAN COFFEE", "bmo_cashback", "Uncategorized", "Unknown"],
        ["2025-05-06", 6.0, "JJ BEAN COFFEE", "bmo_cashback", "Recreation/entertainment", "Wants"],
    ])

    out = client.call(("rule-pattern", "value"), {("rule-pattern", "value"): "jj bean"})
    assert out["rule-apply"]["label"] == (
        "Also apply it to the 1 past transaction it matches that you haven't categorized yourself")
    out = client.call(("rule-pattern", "value"), {("rule-pattern", "value"): "nothing like it"})
    assert out["rule-apply"]["label"] == (
        "Also apply it to past transactions (none you haven't categorized yourself match it yet)")

    assert message_of(add_rule(client, "jj bean", None), "rules-message") == ["Choose the category the rule sets."]
    assert message_of(add_rule(client, "jj (bean", "Restaurants", is_regex=True), "rules-message")[0].startswith(
        "That isn't a valid regular expression")

    out = add_rule(client, "jj bean", "Restaurants")
    assert message_of(out, "rules-message") == ["Added the rule. It set 1 past transaction to Restaurants."]
    assert out["rule-pattern"]["value"] == ""
    assert "jj bean" in text_of(out["rules-table"])
    df = repo.load_transactions()
    jj = df[df["Description"] == "JJ BEAN COFFEE"].set_index("Amount")
    assert jj.loc[5.0, ["Category", "Source"]].tolist() == ["Restaurants", "rule"]
    assert jj.loc[6.0, "Category"] == "Recreation/entertainment", "a category from the old CSV is kept"

    rule = {"type": "rule-delete", "rule": int(repo.rules()["id"].iloc[0])}
    out = client.call((rule, "n_clicks"), {(id_key(rule), "n_clicks"): 1})
    assert message_of(out, "rules-message") == ["Deleted the rule. Transactions it labeled keep their category."]
    assert repo.rules().empty
    assert "No rules yet" in text_of(out["rules-table"])


def test_threshold_and_backtest(client, data_dir):
    load_years(data_dir, 2024, 2025)

    out = client.call(("auto-threshold", "value"), {("auto-threshold", "value"): 0.9})
    assert message_of(out, "categorizer-message") == ["Saved. A guess less than 90% sure now waits for your review."]
    assert categorize.auto_threshold() == 0.9

    out = client.call(("backtest-run", "n_clicks"), {("backtest-run", "n_clicks"): 1})
    result = texts(out["backtest-result"]["children"])
    assert result[0].startswith("Replayed 12 months (Jan 2025 to Dec 2025), 13 transactions.")
    assert "90% (yours)" in result

    # Kept for the next visit
    assert "90% (yours)" in texts(find_props(client.visit("/settings"), "backtest-result"))


def test_too_little_history_for_a_backtest(client, data_dir):
    write_root_csv(data_dir, year_of_data(2025)[:1])
    db.init_db()
    out = client.call(("backtest-run", "n_clicks"), {("backtest-run", "n_clicks"): 1})
    assert texts(out["backtest-result"]["children"])[0].startswith("Not enough history yet")


# ---------- The Overview and the tools ----------

MYSTERY = ["2025-05-05", 5.0, "MYSTERY", "bmo_cashback", "Uncategorized", "Unknown"]


def test_overview(client, data_dir):
    load_years(data_dir, 2025, extra=[MYSTERY])

    out = overview(client)
    assert out["ov-subtitle"]["children"] == "January 2025 – December 2025 · 2 cards · 14 transactions"

    # Stacked columns, needs at the bottom. A month with nothing in a series draws nothing there.
    series = bars(out)
    assert [bar["name"] for bar in series] == ["Groceries", "Travel", "Uncategorized"]
    assert values(series[1]["y"]) == [None] * 6 + [1200.0] + [None] * 5
    assert series[1]["marker"]["color"] == db.CATEGORY_PALETTE["Travel"]
    assert series[2]["marker"]["color"] == NEUTRAL
    # The data stops on December 15, so December isn't complete: it's drawn faded and left out of the average
    assert values(series[0]["marker"]["opacity"]) == [1.0] * 11 + [0.45]
    assert out["ov-chart-note"]["children"] == (
        "Click a month to list its transactions. The faded column is a month your data doesn't cover "
        "in full yet: it runs to Dec 15, 2025.")
    # The line is the typical month: the middle one of January to November, without the July trip
    [typical] = out["ov-chart"]["figure"]["layout"]["shapes"]
    assert typical["y0"] == pytest.approx(100)
    assert texts(out["ov-legend"]["children"]) == ["Groceries", "Travel", "Uncategorized", "Typical month $100"]
    assert [trace["name"] for trace in out["ov-chart"]["figure"]["data"][3:]] == ["Total", "Typical month"], \
        "in the hover list"

    # In the dark theme the chart is drawn on the dark panel, needs and wants in their dark steps,
    # and the legend's swatches follow the stylesheet
    dark = client.call((period_ids("overview")["preset"], "value"),
                       {**overview_values(group="Necessity"), ("mt-theme", "data"): "dark"})
    assert dark["ov-chart"]["figure"]["layout"]["template"]["layout"]["paper_bgcolor"] == DARK["surface"]
    assert [bar["marker"]["color"] for bar in bars(dark)] == \
        [DARK_STEPS[NEEDS_COLOR], DARK_STEPS[WANTS_COLOR], DARK_STEPS[NOT_SORTED_COLOR]]
    assert f"var(--mt-c-1f3a5f, {NEEDS_COLOR})" in json.dumps(dark["ov-legend"])

    tiles = [texts(tile) for tile in out["ov-tiles"]["children"]]
    assert tiles == [
        ["Spent in November 2025", "$100", "About the same as your typical month"],
        ["Typical month", "$100", "The middle month of Jan 2025 – Nov 2025, 11 months",
         "Without travel, which averages $109 a month"],
        ["Needs and wants", "50% · 50%", "Needs $1,200 · Wants $1,200", "Plus $5 not sorted yet"],
        ["To review", "1", "Review them"],
    ]
    assert '"href": "/transactions?view=review"' in text_of(out["ov-tiles"])

    # Habits: groceries against eating out. Transit and rides have nothing in them, so they aren't shown.
    assert out["ov-habits"]["hidden"] is False
    habits = texts(out["ov-habits"]["children"])
    assert habits[:5] == ["Habits", "November 2025, against your typical month", "Food", "0% eating out", "typical 0%"]
    assert "Getting around" not in habits

    # July, with the trip: the tile compares the rest, and says what it left out
    july = overview(client, preset="custom", start="2025-01-01", end="2025-07-31")
    assert texts(july["ov-tiles"]["children"][0]) == [
        "Spent in July 2025", "$100", "About the same as your typical month", "Not counting $1,200 of travel"]
    # Travel picked on its own is compared as it is
    travel = overview(client, category="Travel")
    assert texts(travel["ov-tiles"]["children"][1])[:2] == ["Typical month", "$0"]

    assert texts(out["ov-groups"]["children"]) == [
        "By category", "Category", "Avg / month", "Nov 2025", "vs average",
        "Groceries", "$100", "$100", "0%",
        "Travel", "$109", "$0", "none",
        "Uncategorized", "$0", "$0", "none",
        "Total", "$210", "$100", "−52%",
    ]
    assert texts(out["ov-merchants"]["children"]) == [
        "Top merchants, Jan 2025 – Dec 2025", "Merchant", "Purchases", "Total",
        "Air Canada", "Travel", "1", "$1,200",
        "Save On Foods", "Groceries", "12", "$1,200",
        "Mystery", "Uncategorized", "1", "$5",
    ]

    # Grouped by card or by need/want: names, not ids, and the needs/wants colors
    assert [bar["name"] for bar in bars(overview(client, group="Card"))] == ["BMO CashBack", "Scotia Scene"]
    out = overview(client, group="Necessity")
    assert [(bar["name"], bar["marker"]["color"]) for bar in bars(out)] == [
        ("Needs", NEEDS_COLOR), ("Wants", WANTS_COLOR), ("Not sorted", NOT_SORTED_COLOR)]
    assert texts(out["ov-groups"]["children"])[:2] == ["Needs and wants", "Need or want"]

    # The filters narrow everything on the page
    out = overview(client, card="scotia_scene")
    assert [bar["name"] for bar in bars(out)] == ["Travel"]
    assert out["ov-subtitle"]["children"].endswith("1 card · 1 transaction")
    out = overview(client, category="Needs")
    assert [bar["name"] for bar in bars(out)] == ["Groceries"]
    assert texts(out["ov-tiles"]["children"][2])[:2] == ["Needs and wants", "100% · 0%"]
    out = overview(client, year=2019)
    assert out["ov-subtitle"]["children"] == "No transactions match these filters."
    for preset in ["all", "last12", "custom"]:
        for group in ["Card", "Category", "Necessity"]:
            overview(client, preset=preset, group=group, start="2025-02-01", end="2025-09-30")


def test_overview_lists_the_transactions_behind_a_number(client, data_dir):
    load_years(data_dir, 2025, extra=[MYSTERY])

    # A month in the chart
    out = drill(client, ("ov-chart", "clickData"), {"points": [{"x": "2025-07-01", "curveNumber": 0}]})
    assert out["ov-detail"]["is_open"] is True
    assert out["ov-detail-title"]["children"] == "July 2025"
    body = out["ov-detail-body"]["children"]
    assert texts(body)[0] == "2 transactions · $1,300.00"
    assert texts(body)[6:11] == ["Jul 15, 2025", "Save On Foods", "BMO CashBack", "Groceries", "$100.00"]
    assert '"href": "/transactions?q=2025-07"' in text_of(body)

    # A row of the table under the chart, or a merchant
    out = drill(client, ({"type": "ov-drill", "kind": "group", "value": "Travel"}, "n_clicks"))
    assert out["ov-detail-title"]["children"] == "Travel · Jan 2025 – Dec 2025"
    assert texts(out["ov-detail-body"]["children"])[0] == "1 transaction · $1,200.00"
    out = drill(client, ({"type": "ov-drill", "kind": "merchant", "value": "SAVE ON FOODS"}, "n_clicks"))
    assert out["ov-detail-title"]["children"] == "Save On Foods · Jan 2025 – Dec 2025"
    assert texts(out["ov-detail-body"]["children"])[0] == "12 transactions · $1,200.00"
    assert '"href": "/transactions?q=SAVE+ON+FOODS"' in text_of(out["ov-detail-body"])
    out = drill(client, ({"type": "ov-drill", "kind": "group", "value": "scotia_scene"}, "n_clicks"), group="Card")
    assert out["ov-detail-title"]["children"] == "Scotia Scene · Jan 2025 – Dec 2025"
    assert "q=Scotia+Scene" in text_of(out["ov-detail-body"])

    # Redrawing a table clicks nothing
    drill(client, ({"type": "ov-drill", "kind": "group", "value": "Travel"}, "n_clicks"), value=None)

    # The search link opens Transactions with the search filled in
    page = client.visit("/transactions", search="?q=SAVE+ON+FOODS")
    assert find_props(page, "tx-search")["value"] == "SAVE ON FOODS"
    assert find_props(page, "tx-grid")["dashGridOptions"]["quickFilterText"] == "SAVE ON FOODS"

    # Old links to the Analysis page land on the Overview
    response = client.http.get("/analysis")
    assert response.status_code in (301, 302, 308) and response.headers["Location"].endswith("/")


def test_period_filter_shows_the_inputs_a_preset_needs():
    shown, hidden = {"display": "block"}, {"display": "none"}
    assert show_period_inputs("by_year") == (shown, hidden)
    assert show_period_inputs("custom") == (hidden, shown)
    assert show_period_inputs("all") == show_period_inputs(MANUAL) == (hidden, hidden)


def test_card_comparison(client, data_dir, test_cards):
    load_years(data_dir, 2025)  # $100 of groceries a month on bmo_cashback, a $1,200 trip on scotia_scene
    page = client.visit("/tools/cards")
    for spend_id in spend_ids(test_cards):
        assert find_props(page, spend_id) is not None

    # December's data stops on the 15th, so it's left out like on the Overview: 11 months
    store, amounts, shown = cards_spending(client, test_cards, "by_year", year=2025)
    assert amounts["groceries"] == 1200 and amounts["travel"] == round(1200 * 12 / 11)
    assert sum(amounts.values()) == 1200 + 1309
    assert shown == ["bmo_cashback", "scotia_scene", "fee_card"], "your cards first"

    out = compare_cards(client, test_cards, store, amounts, shown=shown)
    assert words(out["cards-badge"]) == "Actual"
    assert texts(out["cards-total"]) == ["Total", "$2,509", "$209 a month"]
    assert words(out["cards-ranking-note"]) == ("Rewards less the annual fee, on $2,509 a year, your average month "
                                                  "in January 2025 – November 2025 times 12.")
    rows = table_rows(out["cards-ranking"]["children"])
    # Grocer: 3% of $1,200 = $36; Flat: 1% of $1,309 = $13
    assert rows[0] == ["Your cards now As you used them: Grocer, Flat", "$0", "$49", "$49", "now"]
    assert rows[1] == ["Grocer + Flat Grocer for groceries, Flat for the rest", "$0", "$49", "$49", "same"]
    assert [r[0].split(" Yours")[0].split(" 5%")[0] for r in rows[2:]] == ["Grocer Card", "Flat Card", "Fee Card"]
    assert [r[-1] for r in rows[2:]] == ["−$7", "−$24", "−$44"]
    summary = texts(out["cards-summary"])
    assert summary[:2] == ["Best with the cards you hold", "You already use them about as well as they can be used."]
    assert summary[3].endswith("Nothing here beats how you use your cards now.")

    # Where each card earns: only the kinds you spend on
    earn = out["cards-earn"]["children"]
    assert table_rows(earn) == [["Groceries", "$1,200", "$36 3% to $500/mo", "$12 1%", "$60 5%"],
                                ["Travel", "$1,309", "$7 0.5%", "$13 1%", "$65 5%"]]
    assert table_rows(earn, "Tfoot")[-1] == ["You keep", "", "$43", "$25", "$5"]
    notes = words(out["cards-notes"])
    assert "Fee Card" in notes and "pays off against the best no-fee card from about $300 a month" in notes
    assert "you're under that" in notes and "checked 2026-01-01" in notes
    assert "Grocer Card (yours)" in notes

    # A what-if: ten times the groceries goes over the $500 monthly cap
    out = compare_cards(client, test_cards, store, {**amounts, "groceries": 12000}, shown=shown)
    assert words(out["cards-badge"]) == "What-if"
    assert "your what-if spending of $13,309 a year" in words(out["cards-ranking-note"])
    rows = table_rows(out["cards-ranking"]["children"])
    assert rows[0][0].startswith("Fee Card") and rows[0][3] == "$545"  # 5% of $13,309 less $120
    assert "3% on groceries up to $500 a month: you went over it in 11 of 11 months" in words(out["cards-notes"])

    # The first year: the fee card's fee is waived and its offer counts; yours have none left
    out = compare_cards(client, test_cards, store, amounts, first_year=True, shown=shown)
    header = texts(next(c for c in out["cards-ranking"]["children"]["props"]["children"] if c["type"] == "Thead"))
    assert header[:3] == ["Card", "Fee (first year)", "Rewards and welcome offer"]
    rows = table_rows(out["cards-ranking"]["children"])
    assert rows[0][0].startswith("Fee Card") and rows[0][1:4] == ["$0", "$175", "$175"]
    assert "Welcome offer: A made-up offer" in words(out["cards-notes"])

    # Old links to the cashback calculator land here
    response = client.http.get("/tools/cashback")
    assert response.status_code in (301, 302, 308) and response.headers["Location"].endswith("/tools/cards")


def test_adding_your_own_card(client, data_dir, test_cards):
    load_years(data_dir, 2025)
    out = edit_custom(client, name="  ", base=2)
    assert out["custom-message"]["children"] == "Give the card a name."
    out = edit_custom(client, name="Mine", bonuses=[("dining", None, None)])
    assert out["custom-message"]["children"] == "Each higher rate needs a kind of spending and a rate."

    out = edit_custom(client, name="Mine", fee=10, base=1, bonuses=[("groceries", 10, 50), ("travel", 4, None)])
    (card,) = out["cards-custom"]["data"]
    assert card["tiers"] == [{"categories": ["groceries"], "rate": 10, "cap": 50, "per": "month"},
                             {"categories": ["travel"], "rate": 4}]
    assert out["custom-message"]["children"] == "Added Mine. It's in the ranking now."
    assert out["custom-name"]["value"] == ""
    saved = out["cards-custom"]["data"]

    listed = client.call(("cards-custom", "data"), {("cards-custom", "data"): saved}, output="custom-list.children")
    assert "Mine" in words(listed["custom-list"])
    assert "$10 fee · 10% groceries to $50 a month, 4% travel, 1% the rest" in words(listed["custom-list"])

    store, amounts, shown = cards_spending(client, test_cards, "by_year", year=2025)
    out = compare_cards(client, test_cards, store, amounts, custom=saved, shown=shown + [card["id"]])
    names = [row[0] for row in table_rows(out["cards-ranking"]["children"])]
    mine = next(n for n in names if n.startswith("Mine"))
    assert "Your own card" in mine
    assert "Your own card, kept in this browser." in words(out["cards-notes"])

    remove = ({"type": "custom-remove", "id": card["id"]}, "n_clicks")
    edit_custom(client, trigger=remove, value=None, saved=saved, status=204)  # the button appearing
    out = edit_custom(client, trigger=remove, value=1, saved=saved)
    assert out["cards-custom"]["data"] == [] and out["custom-message"]["children"] == "Removed Mine."


def test_budget(client, data_dir):
    load_years(data_dir, 2025)

    out = budget(client, "by_year", year=2025)
    assert out["needs-cc"]["value"] == pytest.approx(100.0)
    assert out["wants-cc"]["value"] == pytest.approx(100.0)
    assert out["needs-cc"]["disabled"] is True
    out = budget(client, MANUAL)
    assert "value" not in out["needs-cc"] and out["needs-cc"]["disabled"] is False

    # Shares of take-home pay; savings is what's left unless you enter it
    result = budget_split(client, income=5000, needs_cc=1000, housing=1500, wants_cc=1000)
    assert texts(result) == [
        "Out of $5,000 a month in take-home pay, savings is what's left after needs and wants.",
        "Needs", "$2,500", " · 50%", "On the 50% target",
        "Wants", "$1,000", " · 20%", "10 points under the 30% target",
        "Savings", "$1,500", " · 30%", "10 points over the 20% target",
        "The tick on each bar marks its target.",
    ]
    assert text_of(result).count("mt-meter-note mt-good") == 2
    result = budget_split(client, income=5000, needs_cc=1000, housing=1500, wants_cc=1000, savings=500)
    assert texts(result)[0] == "Out of $5,000 a month in take-home pay."
    assert texts(result)[9:13] == ["Savings", "$500", " · 10%", "10 points under the 20% target"]

    # Spending more than you take home
    result = budget_split(client, income=2000, needs_cc=2500)
    assert "Spending is $500 more than your pay" in texts(result)
    assert '"width": "0.0%"' in text_of(result) and '"width": "100.0%"' in text_of(result)

    # Without your pay, the parts are compared with their total
    result = budget_split(client, needs_cc=500, wants_cc=300, savings=200)
    assert texts(result)[0].startswith("Out of $1,000 a month in needs, wants and savings together.")
    assert texts(result)[1:5] == ["Needs", "$500", " · 50%", "On the 50% target"]
    assert texts(budget_split(client)) == ["Enter your take-home pay to see how it splits."]

    # Month by month: card spending plus the amounts typed in, against take-home pay
    figure, legend = budget_trend(client, "by_year", year=2025, income=3000, housing=1000)
    needs, wants = [trace for trace in figure["data"] if trace["type"] == "bar"]
    assert values(needs["y"]) == [1100.0] * 12 and needs["marker"]["color"] == NEEDS_COLOR
    assert values(wants["y"]) == [None] * 6 + [1200.0] + [None] * 5 and wants["marker"]["color"] == WANTS_COLOR
    assert texts(legend) == ["Needs", "Wants", "Take-home pay $3,000"]
    figure, legend = budget_trend(client, MANUAL)
    assert "Pick a period" in text_of(figure) and legend == []


def test_budget_remembers_what_you_typed(client):
    typed = {"budget-income": 5000, "needs-housing": 1500, "needs-other": None, "wants-other": None,
             "savings-input": None}
    out = client.call(("budget-income", "value"), {(k, "value"): v for k, v in typed.items()},
                      output="budget-saved.data")
    assert out == {"budget-saved": {"data": typed}}, "saved, and the boxes left alone"

    # The next visit fills them in again
    out = client.call(("budget-saved", "data"), {("budget-saved", "data"): typed}, output="budget-saved.data")
    assert "budget-saved" not in out
    assert {k: out[k]["value"] for k in typed} == typed


# ---------- Trips, budgets, eating out (Phase 7) ----------

SIX_MONTHS = [{"name": "s.csv", "sha256": "s", "card": "scotia_scene",
               "period_start": "2026-06-01", "period_end": "2026-12-10"}]


def six_months_of_eating_out():
    rows = []
    for month in range(6, 12):
        rows += [(f"2026-{month:02d}-06", 150.0, "JJ BEAN", "scotia_scene", "Restaurants"),
                 (f"2026-{month:02d}-13", 250.0, "PHO HOA", "scotia_scene", "Restaurants"),
                 (f"2026-{month:02d}-14", 300.0, "SAFEWAY", "scotia_scene", "Groceries")]
    rows += [("2026-11-21", 100.0, "PIKE PLACE CHOWDER", "scotia_scene", "Restaurants"),
             ("2026-12-04", 120.0, "JJ BEAN", "scotia_scene", "Restaurants"),
             ("2026-12-10", 20.0, "SAFEWAY", "scotia_scene", "Groceries")]
    repo.import_transactions(SIX_MONTHS, transactions(rows))


def add_trip(client, name, first, last):
    return client.call(("trip-add", "n_clicks"), {
        ("trip-add", "n_clicks"): 1, ("trip-name", "value"): name,
        ("trip-dates", "start_date"): first, ("trip-dates", "end_date"): last,
    })


def test_trips_and_budgets_in_settings_and_on_the_overview(client, data_dir):
    six_months_of_eating_out()

    assert "No budgets yet." in words(overview(client, year=2026)["ov-budgets"]["children"])
    out = add_trip(client, "Seattle", "2026-11-20", "2026-11-22")
    assert message_of(out, "trips-message") == ["Added Seattle. 1 transaction on those days now counts as travel."]
    assert table_rows(out["trips-table"]["children"]) == [["Seattle", "Nov 20–22, 2026", "1 transaction · $100", "Delete"]]
    out = add_trip(client, "", "2026-11-20", None)
    assert message_of(out, "trips-message") == ["Give the trip a name, such as where you went."]

    out = edit_category(client, "Restaurants")
    assert out["category-budget"]["value"] is None
    out = client.call(("category-save", "n_clicks"), {
        ("category-save", "n_clicks"): 1, ("category-editing", "data"): "Restaurants",
        ("category-name", "value"): "Restaurants", ("category-necessity", "value"): "Wants",
        ("category-color", "value"): db.CATEGORY_PALETTE["Restaurants"], ("category-budget", "value"): 400})
    assert message_of(out, "categories-message") == ["Saved Restaurants."]
    assert ["Restaurants", "Wants", "$400", "14", "0", "Edit"] in table_rows(out["categories-table"]["children"])
    assert edit_category(client, "Restaurants")["category-budget"]["value"] == 400

    out = overview(client, year=2026)
    # November: the trip's chowder counts as travel, so eating out is the usual $400
    assert words(out["ov-budgets"]["children"][1]) == \
        "Restaurants $400 a month Nov 2026 $400 On budget Dec 1–10 $120 $9 under pace", "pace: $400 x 10/31"
    assert out["ov-budgets"]["hidden"] is False
    eating = words(out["ov-eating"]["children"])
    assert "Visits 2 2" in eating and "Per visit $200 $200" in eating
    assert "Not counting 1 meal ($100) on trips." in eating
    detail = drill(client, ({"type": "ov-drill", "kind": "group", "value": "Travel"}, "n_clicks"), year=2026)
    assert "Restaurants, on Seattle" in words(detail["ov-detail-body"]["children"])

    trip = {"type": "trip-delete", "trip": int(repo.trips()["id"][0])}
    out = client.call((trip, "n_clicks"), {(id_key(trip), "n_clicks"): 1})
    assert message_of(out, "trips-message") == ["Deleted the trip. Its days count as everyday spending again."]
    assert repo.trips().empty


def test_merchant_names_and_copies_in_settings(client, data_dir):
    repo.import_transactions(SIX_MONTHS, transactions(
        [(f"2026-{m:02d}-02", 50.0, "SAFEWAY #12 VANCOUVER BC", "scotia_scene", "Groceries") for m in range(6, 12)]
        + [("2026-11-09", 31.0, "DSAFEWAY #12 VANCOUVER BC", "scotia_scene", "Groceries"),
           ("2026-11-10", 8.0, "JJ BEAN COFFEE", "scotia_scene", "Restaurants"),
           ("2026-11-11", 6.0, "JJ BEAN", "scotia_scene", "Restaurants")]))
    page = client.visit("/settings")
    assert "Safeway  and  Dsafeway 7 transactions" in " ".join(texts(find_props(page, "merchants-body")))
    assert texts(find_props(page, "copies-body")) == ["Nothing is in your data twice."]

    button = {"type": "merge-suggested", "keep": "SAFEWAY", "other": "DSAFEWAY"}
    out = client.call((button, "n_clicks"), {(id_key(button), "n_clicks"): 1})
    assert message_of(out, "merchants-message") == ["Merged into SAFEWAY. 1 transaction now shows it."]
    assert set(repo.load_transactions()["Merchant"]) == {"SAFEWAY", "JJ BEAN", "JJ BEAN COFFEE"}

    button = {"type": "not-same", "keep": "JJ BEAN", "other": "JJ BEAN COFFEE"}
    out = client.call((button, "n_clicks"), {(id_key(button), "n_clicks"): 1})
    assert "These look like one merchant" not in words(out["merchants-body"]["children"])

    assert client.call(("merge-names", "value"), {("merge-names", "value"): ["JJ BEAN COFFEE", "JJ BEAN"]}) == \
        {"merge-into": {"placeholder": "JJ BEAN"}}
    out = client.call(("merge-run", "n_clicks"), {("merge-run", "n_clicks"): 1,
                                                  ("merge-names", "value"): ["JJ BEAN COFFEE", "JJ BEAN"],
                                                  ("merge-into", "placeholder"): "JJ BEAN"})
    assert message_of(out, "merchants-message") == ["Merged into JJ BEAN. 1 transaction now shows it."]
    assert "Names you've merged (2)" in words(out["merchants-body"]["children"])

    button = {"type": "unmerge", "name": "JJ BEAN", "variant": "JJ BEAN COFFEE"}
    out = client.call((button, "n_clicks"), {(id_key(button), "n_clicks"): 1})
    assert message_of(out, "merchants-message") == ["JJ BEAN COFFEE has its own name again."]
    assert "JJ BEAN COFFEE" in set(repo.load_transactions()["Merchant"])


def test_recurring_charges(client, data_dir):
    rows = [(f"2026-{m:02d}-03", 20.99 if m < 10 else 22.99, "NETFLIX.COM", "scotia_scene",
             "Recreation/entertainment") for m in range(1, 13)]
    rows += [("2026-12-05", 64.0, "CANADIAN TIRE", "scotia_scene", "Shopping")]
    repo.import_transactions(SIX_MONTHS, transactions(rows))
    page = client.visit("/tools/recurring")
    text = words(page)
    assert "A year $276" in text and "Price went up 1" in text
    assert "Netflix.Com" in text and "monthly" in text and "from $20.99 on Oct 3" in text
    assert "Canadian Tire" not in text


# ---------- Tags and splits ----------

def tag_ids_state(transaction_ids):
    return {("tag-ids", "data"): transaction_ids, **page_state()}


def open_tags(client, transaction_ids):
    return client.call(("tag-open", "n_clicks"), {
        ("tag-open", "n_clicks"): 1,
        ("tx-grid", "selectedRows"): [{"id": str(i), "Description": "COSTCO"} for i in transaction_ids],
    })


def add_tag(client, transaction_ids, name):
    return client.call(("tag-add", "n_clicks"), {("tag-add", "n_clicks"): 1, ("tag-name", "value"): name,
                                                 **tag_ids_state(transaction_ids)})


def remove_tag(client, transaction_ids, name):
    button = {"type": "tag-remove", "tag": name}
    return client.call((button, "n_clicks"), {(id_key(button), "n_clicks"): 1, **tag_ids_state(transaction_ids)})


def test_tagging_transactions(client, data_dir):
    repo.import_transactions(SIX_MONTHS, transactions([
        ("2026-11-03", 120.0, "FLORIST", "scotia_scene", "Shopping"),
        ("2026-11-05", 80.0, "BAKERY", "scotia_scene", "Restaurants"),
        ("2026-11-07", 30.0, "SUSHI", "scotia_scene", "Restaurants")]))
    ids = {name: found[0] for name, found in ids_by_description().items()}
    wedding = [ids["FLORIST"], ids["BAKERY"]]

    out = open_tags(client, [])
    assert out["tag-dialog"]["is_open"] is False
    assert message_of(out, "tx-message") == ["Tick the transactions to tag first."]
    out = open_tags(client, wedding)
    assert out["tag-dialog"]["is_open"] is True and out["tag-title"]["children"] == "Tag 2 transactions"
    assert words(out["tag-current"]["children"]) == "No tags on these yet."

    out = add_tag(client, wedding, " Wedding ")
    assert message_of(out, "tx-message") == ["Added Wedding to 2 transactions."]
    assert {row["Description"]: row["Tags"] for row in out["tx-grid"]["rowData"]} == {
        "FLORIST": "Wedding", "BAKERY": "Wedding", "SUSHI": ""}
    assert words(out["tag-current"]["children"]) == "On these Wedding 2 of 2 Remove"
    assert {"label": "Tagged Wedding", "value": "tag:Wedding"} in out["tx-view"]["options"]
    out = add_tag(client, wedding, "wedding")
    assert message_of(out, "tx-message") == ["They all have Wedding already."] and out["tag-error"]["children"] is None
    assert add_tag(client, wedding, "a, b")["tag-error"]["children"] == "A tag can't have a comma in it."

    out = remove_tag(client, [ids["BAKERY"]], "Wedding")
    assert message_of(out, "tx-message") == ["Took Wedding off 1 transaction."]
    out = undo(client, out["tx-undo-store"]["data"])
    assert {row["Description"]: row["Tags"] for row in out["tx-grid"]["rowData"]}["BAKERY"] == "Wedding"

    # The tag's own view, from a link in Settings
    page = client.visit("/transactions", "?tag=WEDDING")
    assert find_props(page, "tx-view")["value"] == "tag:Wedding"
    assert sorted(row["Description"] for row in grid_rows(page)) == ["BAKERY", "FLORIST"]

    # Settings: the total, leaving it out of spending, renaming and deleting
    page = client.visit("/settings")
    assert words(find_props(page, "tags-table")["children"]).startswith(
        "Tag Transactions Total Dates Not my spending Delete Wedding 2 $200 Nov 3–5, 2026")
    switch = {"type": "tag-left-out", "tag": "Wedding"}
    out = client.call((switch, "value"), {(id_key(switch), "value"): True})
    assert message_of(out, "tags-message")[0].startswith("Wedding is left out of your spending now")
    assert repo.load_transactions(spending=True)["Description"].tolist() == ["SUSHI"]
    client.call((switch, "value"), {(id_key(switch), "value"): True}, status=204)  # a redraw, not a switch

    out = client.call(("tag-rename", "n_clicks"), {("tag-rename", "n_clicks"): 1,
                                                   ("tag-rename-from", "value"): "Wedding",
                                                   ("tag-rename-to", "value"): "Big day"})
    assert message_of(out, "tags-message") == ["Renamed Wedding to Big day."]
    assert out["tag-rename-from"]["options"] == ["Big day"]
    delete = {"type": "tag-delete", "tag": "Big day"}
    out = client.call((delete, "n_clicks"), {(id_key(delete), "n_clicks"): 1})
    assert message_of(out, "tags-message") == ["Deleted Big day from 2 transactions."]
    assert words(out["tags-table"]["children"]).startswith("No tags yet.")


def split_state(transaction_id, categories=(), amounts=(), count=2):
    state = {("split-id", "data"): transaction_id, ("split-count", "data"): count, **page_state()}
    for i in range(splits.MAX_PARTS):
        state[(id_key({"type": "split-category", "i": i}), "value")] = (list(categories) + [None] * 10)[i]
        state[(id_key({"type": "split-amount", "i": i}), "value")] = (list(amounts) + [None] * 10)[i]
    return state


def test_splitting_a_transaction(client, data_dir):
    repo.import_transactions(SIX_MONTHS, transactions([
        ("2026-11-08", 200.0, "COSTCO", "scotia_scene", "Groceries"),
        ("2026-11-09", 30.0, "SUSHI", "scotia_scene", "Restaurants")]))
    ids = {name: found[0] for name, found in ids_by_description().items()}
    costco = ids["COSTCO"]

    def open_split(selected):
        return client.call(("split-open", "n_clicks"), {
            ("split-open", "n_clicks"): 1, ("tx-grid", "selectedRows"): [{"id": str(i)} for i in selected],
            **split_state(None)})

    out = open_split([costco, ids["SUSHI"]])
    assert out["split-dialog"]["is_open"] is False
    assert message_of(out, "tx-message") == ["Tick one transaction to split it."]
    out = open_split([costco])
    assert out["split-dialog"]["is_open"] is True
    assert (out["split-id"]["data"], out["split-total"]["data"], out["split-summary"]["children"]) == \
        (costco, 20000, "COSTCO · 2026-11-08 · $200.00")
    assert out[id_key({"type": "split-category", "i": 0})]["value"] == "Groceries"
    assert out["split-count"]["data"] == 2 and out["split-remove"]["style"] == HIDDEN

    first = {"type": "split-amount", "i": 1}
    out = client.call((first, "value"), {**split_state(costco, amounts=[None, 50]), ("split-total", "data"): 20000},
                      output="split-left.children")
    assert out["split-left"]["children"] == "$50.00 of $200.00 so far: $150.00 left."
    out = client.call(("split-more", "n_clicks"), {("split-more", "n_clicks"): 1, ("split-count", "data"): 2})
    assert out["split-count"]["data"] == 3

    def save(categories, amounts):
        return client.call(("split-save", "n_clicks"), {("split-save", "n_clicks"): 1,
                                                        **split_state(costco, categories, amounts)})

    out = save(["Groceries", "Shopping"], [100, 50])
    assert out["split-error"]["children"] == "The parts add up to $150.00, but the transaction is $200.00."
    assert out["split-dialog"]["is_open"] is True
    out = save(["Groceries", "Shopping"], [None, 50])
    assert message_of(out, "tx-message") == ["Split COSTCO into 2 parts."]
    assert out["split-dialog"]["is_open"] is False and out["tx-undo"]["style"] == INLINE
    row = next(r for r in out["tx-grid"]["rowData"] if r["Description"] == "COSTCO")
    assert (row["Category"], row["How"], row["Why"], row["split"]) == \
        ("Groceries + Shopping", "Split", "Groceries $150.00 · Shopping $50.00", True)

    # The Split view, and the amount, which has to match the parts
    out = client.call(("tx-view", "value"), {("tx-view", "value"): "split"})
    assert [r["Description"] for r in out["tx-grid"]["rowData"]] == ["COSTCO"]
    out = save_details(client, costco, "2026-11-08", 210)
    assert out["details-error"]["children"].startswith("This transaction is split")

    # The Overview counts the parts
    page = overview(client, year=2026)
    assert "Shopping $50" in words(page["ov-groups"]["children"])
    assert page["ov-subtitle"]["children"].endswith("1 card · 2 transactions")  # a split one counts once

    out = open_split([costco])
    assert [out[id_key({"type": "split-amount", "i": i})]["value"] for i in range(2)] == [150.0, 50.0]
    assert out["split-remove"]["style"] == INLINE
    out = client.call(("split-remove", "n_clicks"), {("split-remove", "n_clicks"): 1, ("split-id", "data"): costco,
                                                     **page_state()})
    assert message_of(out, "tx-message") == ["COSTCO is in one piece again, in Groceries."]
    assert splits.parts(costco) == []
