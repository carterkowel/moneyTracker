"""The pages, through their real callbacks, called the way the browser calls them."""
import builtins
import glob
import os

import pytest

from components.period_filter import MANUAL, period_ids, show_period_inputs
from core import categorize, db, importer, repo
from core.plot_theme import BUDGET_COLORS, NEUTRAL
from support import (
    BMO_CSV, SCOTIA_CSV, data_url, find_props, id_key, make_pdf, text_of, texts, values, write_root_csv,
    year_of_data,
)

PAGES = ["/", "/import", "/settings", "/analysis", "/tools/cashback", "/tools/50_30_20"]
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


# ---------- Analysis and the tools ----------

def analysis(client, preset="all", grouping="Category", **period):
    return client.call((period_ids("analysis")["preset"], "value"), {
        **period_values("analysis", preset, **period),
        ("grouping-dropdown", "value"): grouping,
    })


def cashback(client, preset, groceries=None, other=None, rates=(3, 0.5, 0), **period):
    grocery_rate, other_rate, fee = rates
    return client.call((period_ids("cashback")["preset"], "value"), {
        **period_values("cashback", preset, **period),
        ("grocery-rate", "value"): grocery_rate,
        ("other-rate", "value"): other_rate,
        ("annual-cost", "value"): fee,
        ("yearly-groceries", "value"): groceries,
        ("yearly-other", "value"): other,
    })


def budget(client, preset, **period):
    return client.call((period_ids("budget")["preset"], "value"), period_values("budget", preset, **period))


# ---------- A new install ----------

def test_every_page_works_with_no_data(client):
    for path in PAGES:
        assert client.visit(path)

    page = client.visit("/")
    assert "".join(texts(find_props(page, "review-panel"))) == "No transactions yet. Import a statement to get started."
    assert grid_rows(page) == []
    assert texts(find_props(client.visit("/import"), "import-card-status")) == [NO_DATA]
    assert "No transactions yet" in text_of(analysis(client)["monthly-spending-chart"])

    page = client.visit("/settings")
    assert "Groceries" in texts(find_props(page, "categories-table"))
    assert "No rules yet" in text_of(find_props(page, "rules-table"))
    status = texts(find_props(page, "categorizer-status"))
    assert status[0].startswith("Learned from 0 categorized transactions across 0 merchants.")
    assert status[1] == f"The model starts once you have {categorize.MIN_EXAMPLES} categorized transactions."
    assert find_props(page, "backtest-result")["children"] is None

    # The tools start with typing your own numbers
    for path, page_name in [("/tools/cashback", "cashback"), ("/tools/50_30_20", "budget")]:
        assert find_props(client.visit(path), period_ids(page_name)["preset"])["value"] == MANUAL
    out = cashback(client, MANUAL, groceries=1000, other=2000, rates=(3, 1, 0))
    assert "$50.00" in text_of(out["net-value"])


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


def test_new_merchants_wait_for_review(client):
    store = upload(client, [(NEW_MERCHANTS_CSV, "bmo.csv")])["import-store"]["data"]
    preview = show(client, store)["import-preview"]["children"]
    assert "3 new transactions: 1 labeled automatically, 2 left for you to categorize." in texts(preview)
    rows = find_props(preview, "import-preview-grid")["rowData"]
    assert [(row["Description"], row["review"]) for row in rows][:2] == [
        ("KINTSUGI CERAMICS VANCOUVER BC", True), ("SQ *THE BIRDHOUSE VANCOUVER BC", True)], "ones to check first"

    out = import_files(client, store)
    assert "2 transactions to check. " in message_of(out, "import-result")
    assert '"href": "/?view=review"' in text_of(out["import-result"])

    # The link opens the Transactions page on the transactions to review
    page = client.visit("/", search="?view=review")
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

    rows = grid_rows(client.visit("/"))
    assert len(rows) == 26
    assert set(rows[0]) == {"id", "Date", "Description", "Amount", "Card", "Category", "Necessity", "How", "Why",
                            "Notes", "review"}
    assert (rows[0]["Date"], rows[0]["Card"], rows[0]["How"]) == ("2025-12-15", "BMO CashBack", "Old CSV")

    for path, page in [("/analysis", "analysis"), ("/tools/cashback", "cashback"), ("/tools/50_30_20", "budget")]:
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

    page = client.visit("/")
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
    panel = find_props(client.visit("/"), "review-panel")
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
    assert lines[0] == "Date,Amount,Description,Card,Category,Necessity,Notes"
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


# ---------- Analysis and the tools ----------

def test_analysis_counts_empty_months_and_keeps_colors(client, data_dir):
    load_years(data_dir, 2025, extra=[["2025-05-05", 5.0, "MYSTERY", "bmo_cashback", "Uncategorized", "Unknown"]])

    out = analysis(client)
    lines = out["monthly-spending-chart"]["figure"]["data"]
    assert [line["name"] for line in lines] == ["Groceries", "Travel", "Uncategorized"]
    travel = lines[1]
    assert values(travel["y"]).count(0) == 11 and len(values(travel["y"])) == 12, "months without travel are $0"
    assert travel["line"]["color"] == db.CATEGORY_PALETTE["Travel"]
    assert lines[2]["line"]["color"] == NEUTRAL

    bars = {bar["name"]: bar for bar in out["average-monthly-spending-bar-chart"]["figure"]["data"]}
    assert values(bars["Travel"]["y"]) == [pytest.approx(100.0)]

    out = analysis(client, grouping="Card")
    assert [line["name"] for line in out["monthly-spending-chart"]["figure"]["data"]] == ["BMO CashBack", "Scotia Scene"]
    out = analysis(client, grouping="Necessity")
    assert [line["name"] for line in out["monthly-spending-chart"]["figure"]["data"]] == ["Needs", "Wants", "Unknown"]

    assert "No transactions in this period." in text_of(analysis(client, "by_year", year=2019)["monthly-spending-chart"])
    for preset in ["last12", "by_year", "custom"]:
        for grouping in ["Card", "Category", "Necessity"]:
            analysis(client, preset, grouping, year=2025, start="2025-02-01", end="2025-09-30")


def test_period_filter_shows_the_inputs_a_preset_needs():
    shown, hidden = {"display": "block"}, {"display": "none"}
    assert show_period_inputs("by_year") == (shown, hidden)
    assert show_period_inputs("custom") == (hidden, shown)
    assert show_period_inputs("all") == show_period_inputs(MANUAL) == (hidden, hidden)


def test_cashback(client, data_dir):
    load_years(data_dir, 2025)

    out = cashback(client, "all")
    assert out["yearly-groceries"]["value"] == pytest.approx(1200.0)
    assert out["yearly-other"]["value"] == pytest.approx(1200.0)
    assert out["yearly-groceries"]["disabled"] is True
    assert "$42.00" in text_of(out["net-value"])  # 3% of $1,200 + 0.5% of $1,200

    # Your own numbers are left as you typed them
    out = cashback(client, MANUAL, groceries=1000, other=2000, rates=(3, 1, 100))
    assert "value" not in out["yearly-groceries"] and out["yearly-groceries"]["disabled"] is False
    assert "-$50.00" in text_of(out["net-value"])  # $30 + $20 - $100 fee


def test_budget(client, data_dir):
    load_years(data_dir, 2025)

    out = budget(client, "by_year", year=2025)
    assert out["needs-cc"]["value"] == pytest.approx(100.0)
    assert out["wants-cc"]["value"] == pytest.approx(100.0)
    assert out["needs-cc"]["disabled"] is True

    out = budget(client, MANUAL)
    assert "value" not in out["needs-cc"] and out["needs-cc"]["disabled"] is False

    out = client.call(("savings-input", "value"), {
        ("needs-cc", "value"): 100, ("needs-housing", "value"): 400,
        ("wants-cc", "value"): 300, ("savings-input", "value"): 200,
    })
    assert "50.0% of the total" in text_of(out["needs-performance"])
    assert "On the 50% target" in text_of(out["needs-performance"])
    assert "30.0% of the total" in text_of(out["wants-performance"])
    assert "20.0% of the total" in text_of(out["savings-performance"])
    assert out["budget-pie-chart"]["figure"]["data"][0]["marker"]["colors"] == list(BUDGET_COLORS.values())

    # A part with nothing in it isn't drawn as an empty slice
    out = client.call(("savings-input", "value"), {("needs-cc", "value"): 100, ("wants-cc", "value"): 300})
    assert list(out["budget-pie-chart"]["figure"]["data"][0]["labels"]) == ["Needs", "Wants"]
    assert "0.0% of the total" in text_of(out["savings-performance"])

    out = client.call(("savings-input", "value"), {})
    assert "Enter your monthly amounts" in text_of(out["budget-pie-chart"])
