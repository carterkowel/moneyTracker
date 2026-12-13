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
from core import importer, repo  # noqa: E402
from support import BMO_CSV, DashClient, data_url, find_props, id_key  # noqa: E402


def refused(change):
    try:
        change()
    except PermissionError:
        return True
    return False


def main():
    assert settings.DEMO_MODE, "run with MONEYTRACKER_MODE=demo"
    client = DashClient(app_module.app.server.test_client())

    # The demo data, from data/demo/demo.csv, held in memory
    df = repo.load_transactions()
    assert len(df) == len(pd.read_csv(settings.DEMO_DATA_PATH))
    assert set(df["Card"]) == {"demo_card"}

    # Changes are refused
    assert refused(lambda: repo.update_transactions([{"id": int(df["id"].iloc[0]), "Notes": "x"}]))
    assert refused(lambda: repo.undo_import("any"))
    uploads, _ = importer.read_uploads([data_url(BMO_CSV)], ["bmo.csv"])
    assert refused(lambda: repo.import_transactions(*importer.from_store(importer.to_store(uploads))))

    # The controls are switched off
    page = client.visit("/")
    for component_id in ("upload-data", "run-updater-btn", "editor-toggle-btn", "confirm-save-btn"):
        assert find_props(page, component_id)["disabled"] is True, component_id
    rows = find_props(page, "root-data-table")["data"]

    # ...and a hand-made request is refused by the server too
    client.call(("upload-data", "contents"), {
        ("upload-data", "contents"): [data_url(BMO_CSV)],
        ("upload-data", "filename"): ["../../pwned.csv"],
    }, status=204)
    client.call(("run-updater-btn", "n_clicks"), {
        ("run-updater-btn", "n_clicks"): 1,
        ("temp-df-store", "data"): importer.to_store(uploads),
    }, status=204)
    client.call(("undo-import-btn", "n_clicks"), {
        ("undo-import-btn", "n_clicks"): 1,
        ("last-import-store", "data"): "any",
    }, status=204)
    client.call(("confirm-save-btn", "n_clicks"), {
        ("confirm-save-btn", "n_clicks"): 1,
        ("root-data-table", "data"): [dict(row, Notes="changed") for row in rows],
        ("editor-mode-flag", "data"): True,
    }, output="transaction-summary", status=204)
    assert repo.load_transactions()["Notes"].isna().all()

    # Every page works, with the demo data
    for path in ["/", "/analysis", "/tools/cashback", "/tools/50_30_20"]:
        client.visit(path)
    preset = id_key(period_ids("analysis")["preset"])
    out = client.call((preset, "value"), {
        (preset, "value"): "all",
        ("grouping-dropdown", "value"): "Category",
    })
    assert len(out["monthly-spending-chart"]["figure"]["data"]) > 1

    # Exporting the demo data is allowed
    out = client.call(("export-csv-btn", "n_clicks"), {("export-csv-btn", "n_clicks"): 1})
    assert len(out["export-download"]["data"]["content"].splitlines()) == len(df) + 1

    # Nothing was written for personal data
    assert not os.path.exists(settings.PERSONAL_DIR), settings.PERSONAL_DIR
    print("demo checks passed")


if __name__ == "__main__":
    main()
