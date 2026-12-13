"""The pages, through their real callbacks, called the way the browser calls them."""
import builtins
import glob
import os

import pytest

from components.period_filter import MANUAL, period_ids, show_period_inputs
from core import db, importer, repo
from core.plot_theme import BUDGET_COLORS, NEUTRAL
from support import (
    BMO_CSV, SCOTIA_CSV, data_url, find_props, id_key, make_pdf, text_of, values, write_root_csv, year_of_data,
)

PAGES = ["/", "/analysis", "/tools/cashback", "/tools/50_30_20"]
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def period_values(page, preset, year=None, start=None, end=None):
    ids = {name: id_key(component_id) for name, component_id in period_ids(page).items()}
    return {(ids["preset"], "value"): preset, (ids["year"], "value"): year,
            (ids["dates"], "start_date"): start, (ids["dates"], "end_date"): end}


def load_years(data_dir, *years, extra=()):
    """Put year_of_data rows in the database the way an old install would: through root.csv."""
    write_root_csv(data_dir, [row for year in years for row in year_of_data(year)] + list(extra))
    db.init_db()


def upload(client, files):
    contents = [data_url(raw, "application/pdf" if raw.startswith(b"%PDF") else "text/csv") for raw, _ in files]
    return client.call(("upload-data", "contents"), {
        ("upload-data", "contents"): contents,
        ("upload-data", "filename"): [name for _, name in files],
    })


def import_uploaded(client, store):
    return client.call(("run-updater-btn", "n_clicks"), {
        ("run-updater-btn", "n_clicks"): 1,
        ("temp-df-store", "data"): store,
    })


def save_table(client, rows, clicks=1):
    return client.call(("confirm-save-btn", "n_clicks"), {
        ("confirm-save-btn", "n_clicks"): clicks,
        ("root-data-table", "data"): rows,
        ("editor-mode-flag", "data"): True,
        ("editor-toggle-btn", "value"): False,
    }, output="transaction-summary")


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

    assert "No transactions yet" in text_of(find_props(client.visit("/"), "transaction-summary"))
    assert "No transactions yet" in text_of(analysis(client)["monthly-spending-chart"])

    # The tools start with typing your own numbers
    for path, page in [("/tools/cashback", "cashback"), ("/tools/50_30_20", "budget")]:
        assert find_props(client.visit(path), period_ids(page)["preset"])["value"] == MANUAL
    out = cashback(client, MANUAL, groceries=1000, other=2000, rates=(3, 1, 0))
    assert "$50.00" in text_of(out["net-value"])


def test_upload_limits(client):
    upload_box = find_props(client.visit("/"), "upload-data")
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
    report = out["upload-output"]["children"]

    assert writes == []
    assert "../../pwned.txt: skipped. Unrecognized file." in report
    assert "..\\..\\pwned2.csv: BMO CashBack," in report
    assert "/tmp/pwned4-momentum.csv: Scotia Momentum," in report
    found = glob.glob(os.path.join(REPO_ROOT, "**", "pwned*"), recursive=True)
    found += glob.glob(os.path.join(str(data_dir.parent), "**", "pwned*"), recursive=True)
    assert found == []


# ---------- Importing and editing ----------

def test_import_then_undo(client):
    out = upload(client, [(BMO_CSV, "bmo.csv")])
    store = out["temp-df-store"]["data"]
    assert "Click Import transactions" in out["upload-output"]["children"]
    assert out["run-updater-btn"]["disabled"] is False
    assert out["upload-data"]["contents"] is None, "cleared, so the same file can be uploaded again"

    out = import_uploaded(client, store)
    assert out["run-updater-output"]["children"].startswith(
        "Added 3 new transactions: $58.17 in purchases, $20.00 in refunds.")
    batch_id = out["last-import-store"]["data"]
    assert out["data-updated-flag"]["data"] == batch_id
    assert out["temp-df-store"]["data"] is None and out["run-updater-btn"]["disabled"] is True
    assert out["undo-import-btn"]["style"] == {"display": "inline-block"}

    df = repo.load_transactions()
    assert df["Date"].dt.strftime("%Y-%m-%d").tolist() == ["2025-11-12", "2025-11-05", "2025-11-03"]
    assert df.set_index("Description").loc["SAVE ON FOODS #2231 VANCOUVER BC", "Category"] == "Groceries"

    # The same statement again adds nothing
    out = import_uploaded(client, store)
    assert out["run-updater-output"]["children"] == "No new transactions found. Skipped 3 already in your data."
    assert out["undo-import-btn"]["style"] == {"display": "none"}
    assert len(repo.load_transactions()) == 3

    # The summary and table refresh from the new data
    out = client.call(("data-updated-flag", "data"), {
        ("data-updated-flag", "data"): batch_id,
        ("editor-mode-flag", "data"): False,
    })
    assert "BMO CashBack" in text_of(out["transaction-summary"])
    assert "SAVE ON FOODS" in text_of(out["root-table-container"])

    out = client.call(("undo-import-btn", "n_clicks"), {
        ("undo-import-btn", "n_clicks"): 1,
        ("last-import-store", "data"): batch_id,
    })
    assert out["run-updater-output"]["children"] == "Import undone: removed 3 transactions."
    assert out["undo-import-btn"]["style"] == {"display": "none"}
    assert repo.load_transactions().empty

    out = import_uploaded(client, None)
    assert out["run-updater-output"]["children"] == "Nothing to import. Upload a statement first."


def test_a_file_with_nothing_to_import(client):
    out = upload(client, [(b"hello", "notes.txt")])
    assert out["upload-output"]["children"].endswith("There's nothing to import.")
    assert out["temp-df-store"]["data"] is None and out["run-updater-btn"]["disabled"] is True


def test_pages_show_new_data_without_a_restart(client, data_dir):
    load_years(data_dir, 2024, 2025)

    rows = find_props(client.visit("/"), "root-data-table")["data"]
    assert len(rows) == 26
    assert set(rows[0]) == {"id", "Date", "Amount", "Description", "Card", "Category", "Necessity", "Notes"}
    assert rows[0]["Date"] == "2025-12-15"

    for path, page in [("/analysis", "analysis"), ("/tools/cashback", "cashback"), ("/tools/50_30_20", "budget")]:
        layout = client.visit(path)
        year = find_props(layout, period_ids(page)["year"])
        assert year["value"] == 2025 and [o["value"] for o in year["options"]] == [2025, 2024]
        dates = find_props(layout, period_ids(page)["dates"])
        assert (dates["start_date"], dates["end_date"]) == ("2024-01-15", "2025-12-15")


def test_uncategorized_rows_come_first(client, data_dir):
    write_root_csv(data_dir, [
        ["2025-01-02", 10.0, "OLDER MYSTERY", "bmo_cashback", "Uncategorized", "Unknown"],
        ["2025-03-02", 20.0, "NEWEST", "bmo_cashback", "Groceries", "Needs"],
        ["2025-02-02", 30.0, "NEWER MYSTERY", "bmo_cashback", None, None],
    ])
    db.init_db()
    rows = find_props(client.visit("/"), "root-data-table")["data"]
    assert [row["Description"] for row in rows] == ["NEWER MYSTERY", "OLDER MYSTERY", "NEWEST"]


def test_editing(client, data_dir):
    load_years(data_dir, 2025)

    out = client.call(("editor-toggle-btn", "value"), {
        ("editor-toggle-btn", "value"): True,
        ("editor-mode-flag", "data"): False,
    }, output="transaction-summary")
    table = find_props(out["root-table-container"], "root-data-table")
    assert table["editable"] is True and out["editor-mode-flag"]["data"] is True
    options = [option["value"] for option in table["dropdown"]["Category"]["options"]]
    assert options[-1] == "Uncategorized"
    assert {"Travel", "Shopping", "Recreation/entertainment"} <= set(options), "categories not used yet are offered"
    assert next(c for c in table["columns"] if c["id"] == "Necessity")["editable"] is False

    # A text amount is refused: nothing is saved, and editing goes on
    rows = [dict(row) for row in table["data"]]
    rows[0]["Amount"] = "12,50"
    rows[1]["Notes"] = "not saved"
    out = save_table(client, rows)
    assert "the amount '12,50' isn't a number" in text_of(out["save-status"])
    assert out["editor-toggle-btn"]["value"] is True and out["editor-mode-flag"]["data"] is True
    assert repo.load_transactions()["Notes"].isna().all()

    # A new category is saved to that transaction, and its need or want follows
    rows = [dict(row) for row in table["data"]]
    target = next(row for row in rows if row["Category"] == "Groceries")
    target["Category"] = "Restaurants"
    out = save_table(client, rows, clicks=2)
    assert "Saved changes to 1 transaction." in text_of(out["save-status"])
    assert find_props(out["root-table-container"], "root-data-table")["editable"] is False
    saved = repo.load_transactions().set_index("id").loc[target["id"]]
    assert saved[["Category", "Necessity", "Source"]].tolist() == ["Restaurants", "Wants", "manual"]

    # Switching the editor off asks first; Discard reloads the saved data
    out = client.call(("editor-toggle-btn", "value"), {
        ("editor-toggle-btn", "value"): False,
        ("editor-mode-flag", "data"): True,
    }, output="transaction-summary")
    assert out["save-confirm-modal"]["is_open"] is True
    out = client.call(("discard-changes-btn", "n_clicks"), {
        ("discard-changes-btn", "n_clicks"): 1,
        ("editor-mode-flag", "data"): True,
    }, output="transaction-summary")
    assert out["save-confirm-modal"]["is_open"] is False and out["editor-mode-flag"]["data"] is False


def test_export(client, data_dir):
    load_years(data_dir, 2025)
    download = client.call(("export-csv-btn", "n_clicks"), {("export-csv-btn", "n_clicks"): 1})["export-download"]["data"]
    assert download["filename"].startswith("moneytracker-") and download["filename"].endswith(".csv")
    lines = download["content"].splitlines()
    assert lines[0] == "Date,Amount,Description,Card,Category,Necessity,Notes"
    assert len(lines) == 14


# ---------- Analysis and tools ----------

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
