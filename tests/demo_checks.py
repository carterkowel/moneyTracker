"""
Checks for demo mode, the setup of the live demo. test_demo_mode.py runs this
file in a process of its own, because demo mode is chosen when the app starts.

Expects MONEYTRACKER_MODE=demo, and MONEYTRACKER_DATA_DIR set to a folder that
must not get created.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
sys.path.insert(0, HERE)

import pandas as pd  # noqa: E402

import app as app_module  # noqa: E402
from components.period_filter import period_ids  # noqa: E402
from config import settings  # noqa: E402
from core import categorize, importer, repo  # noqa: E402
from support import BMO_CSV, DashClient, data_url, find_props, id_key, texts  # noqa: E402

PAGES = ["/", "/transactions", "/import", "/settings", "/tools/cashback", "/tools/50_30_20"]


def refused(change):
    try:
        change()
    except PermissionError:
        return True
    return False


def check_controls_are_off(client):
    page = client.visit("/import")
    assert find_props(page, "import-upload")["disabled"] is True

    page = client.visit("/transactions")
    for component_id in ("bulk-category", "bulk-apply", "details-open"):
        assert find_props(page, component_id)["disabled"] is True, component_id
    columns = {c["field"]: c for c in find_props(page, "tx-grid")["columnDefs"]}
    assert not columns["Category"]["editable"] and not columns["Notes"]["editable"]

    page = client.visit("/settings")
    for component_id in ("category-add", "rule-pattern", "rule-category", "rule-add", "auto-threshold"):
        assert find_props(page, component_id)["disabled"] is True, component_id
    groceries = find_props(page, {"type": "category-edit", "name": "Groceries"})
    assert groceries["disabled"] is True


def check_requests_are_refused(client, df):
    """Requests made without the page are refused by the server too: 204, nothing changed."""
    def refuse(trigger, values=None, value=1):
        component_id, prop = trigger
        client.call(trigger, {(id_key(component_id), prop): value, **(values or {})}, status=204)

    txn = str(int(df["id"].iloc[0]))
    uploads, _ = importer.read_uploads([data_url(BMO_CSV)], ["bmo.csv"])
    store = importer.prepare(importer.to_store(uploads))
    page = {("tx-view", "value"): "all", ("review-limit", "data"): 5}

    # Import
    refuse(("import-upload", "contents"), {("import-upload", "filename"): ["../../pwned.csv"]},
           value=[data_url(BMO_CSV)])
    refuse(("import-button", "n_clicks"), {("import-store", "data"): store})
    refuse(("import-undo", "n_clicks"), {("import-batch", "data"): "any"})
    refuse(({"type": "import-card", "file": 0}, "value"), {("import-store", "data"): store}, value="scotia_scene")

    # Transactions
    refuse(({"type": "review-pick", "txn": txn, "category": "Travel"}, "n_clicks"), page)
    refuse(({"type": "review-other", "txn": txn}, "value"), page, value="Travel")
    refuse(("review-accept-all", "n_clicks"), page)
    change = {"rowIndex": 0, "rowId": txn, "data": {}, "oldValue": None, "value": "changed", "colId": "Notes"}
    refuse(("tx-grid", "cellValueChanged"), page, value=[change])
    refuse(("bulk-apply", "n_clicks"), {("tx-grid", "selectedRows"): [{"id": txn}],
                                        ("bulk-category", "value"): "Travel", **page})
    refuse(("details-open", "n_clicks"), {("tx-grid", "selectedRows"): [{"id": txn}]})
    refuse(("details-save", "n_clicks"), {("details-id", "data"): int(txn), ("details-date", "value"): "2024-01-01",
                                          ("details-amount", "value"): 1, ("details-notes", "value"): "changed", **page})
    refuse(("tx-undo", "n_clicks"), {("tx-undo-store", "data"): {"snapshot": repo.snapshot([int(txn)])}, **page})

    # Settings
    refuse(("category-add", "n_clicks"))
    refuse(({"type": "category-edit", "name": "Groceries"}, "n_clicks"))
    refuse(("category-save", "n_clicks"), {("category-editing", "data"): None, ("category-name", "value"): "New",
                                           ("category-necessity", "value"): "Wants",
                                           ("category-color", "value"): "#6E6E6E"})
    refuse(("category-merge", "n_clicks"), {("category-editing", "data"): "Travel",
                                            ("category-merge-into", "value"): "Groceries"})
    refuse(("category-merge-confirm", "submit_n_clicks"), {("category-editing", "data"): "Travel",
                                                           ("category-merge-into", "value"): "Groceries"})
    refuse(("category-delete", "n_clicks"), {("category-editing", "data"): "Travel"})
    refuse(("category-delete-confirm", "submit_n_clicks"), {("category-editing", "data"): "Travel"})
    refuse(("rule-add", "n_clicks"), {("rule-pattern", "value"): "air", ("rule-category", "value"): "Travel",
                                      ("rule-apply", "value"): True})
    refuse(({"type": "rule-delete", "rule": 1}, "n_clicks"))
    refuse(("auto-threshold", "value"), value=0.7)


def main():
    assert settings.DEMO_MODE, "run with MONEYTRACKER_MODE=demo"
    client = DashClient(app_module.app.server.test_client())

    # The demo data, from data/demo/demo.csv, held in memory
    df = repo.load_transactions()
    assert len(df) == len(pd.read_csv(settings.DEMO_DATA_PATH))
    assert set(df["Card"]) == {"demo_card"}
    before = repo.export_csv(), repo.categories().to_dict("records")

    # Changes are refused
    first = int(df["id"].iloc[0])
    assert refused(lambda: repo.update_transactions([{"id": first, "Notes": "x"}]))
    assert refused(lambda: repo.set_category([first], "Travel"))
    assert refused(lambda: repo.undo_import("any"))
    assert refused(lambda: repo.add_rule("air", "Travel"))
    assert refused(lambda: repo.set_setting("auto_threshold", 0.7))
    uploads, _ = importer.read_uploads([data_url(BMO_CSV)], ["bmo.csv"])
    assert refused(lambda: repo.import_transactions(*importer.to_import(importer.to_store(uploads))))

    # The controls are switched off, and a hand-made request is refused by the server too
    check_controls_are_off(client)
    check_requests_are_refused(client, df)
    assert (repo.export_csv(), repo.categories().to_dict("records")) == before
    assert repo.rules().empty and categorize.auto_threshold() == categorize.AUTO_THRESHOLD

    # Every page works, with the demo data
    for path in PAGES:
        assert client.visit(path), path

    # The Overview opens on a period that has data, even when the demo data is old
    page = client.visit("/")
    preset = find_props(page, period_ids("overview")["preset"])["value"]
    assert find_props(page, "ov-subtitle") is not None
    out = client.call((period_ids("overview")["preset"], "value"), {
        (id_key(period_ids("overview")["preset"]), "value"): preset,
        ("ov-card", "value"): "all", ("ov-category", "value"): "all", ("ov-group", "value"): "Category",
    })
    bars = [trace for trace in out["ov-chart"]["figure"]["data"] if trace["type"] == "bar"]
    assert len(bars) > 1 and "transactions" in out["ov-subtitle"]["children"]

    # The backtest only reads, so it runs in the demo too
    out = client.call(("backtest-run", "n_clicks"), {("backtest-run", "n_clicks"): 1})
    assert texts(out["backtest-result"]["children"])[0].startswith("Replayed 12 months")

    # Exporting the demo data is allowed
    out = client.call(("export-csv-btn", "n_clicks"), {("export-csv-btn", "n_clicks"): 1})
    assert len(out["export-download"]["data"]["content"].splitlines()) == len(df) + 1

    # Nothing was written for personal data
    assert not os.path.exists(settings.PERSONAL_DIR), settings.PERSONAL_DIR
    print("demo checks passed")


if __name__ == "__main__":
    main()
