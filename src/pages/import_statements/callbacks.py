"""
The Import page: read the dropped files, show what's in them, import them,
and undo the import.

Every callback that changes data checks on the server that changes can be
saved (in the demo, that the visitor has a sandbox), since a request can be
made without the page.
"""
from dash import ALL, Input, Output, State, callback, ctx, html, no_update
from dash.exceptions import PreventUpdate
import dash_bootstrap_components as dbc

from components.card_status import card_status
from core import categorize, importer, repo
from .components import counts, file_summary, import_result, preview

SHOWN = {"display": "block"}
INLINE = {"display": "inline-block"}
HIDDEN = {"display": "none"}


def _problems(messages):
    if not messages:
        return None
    return dbc.Alert([html.Div(m) for m in messages], color="warning", className="py-2 mb-2")


@callback(
    Output("import-store", "data"),
    Output("import-problems", "children"),
    Output("import-upload", "contents"),
    Input("import-upload", "contents"),
    State("import-upload", "filename"),
    prevent_initial_call=True,
)
def read_files(contents, names):
    if not repo.writable() or not contents:
        raise PreventUpdate
    uploads, problems = importer.read_uploads(contents, names)
    store = importer.prepare(importer.to_store(uploads)) if uploads else None
    # Clearing the upload lets the same file be dropped again, e.g. after editing statement_rules.json
    return store, _problems(problems), None


@callback(
    Output("import-files", "children"),
    Output("import-preview", "children"),
    Output("import-button", "children"),
    Output("import-button", "disabled"),
    Output("import-actions", "style"),
    Input("import-store", "data"),
)
def show_files(store):
    if not store:
        return None, None, "Import", True, HIDDEN

    rows = store["transactions"]
    summaries = [file_summary(i, f, [r for r in rows if r["File"] == i]) for i, f in enumerate(store["files"])]
    new = sum(1 for r in rows if not r.get("Duplicate"))
    ready = importer.ready_to_import(store)
    if not ready:
        label = "Choose the card for each statement first"
    else:
        label = f"Import {new} transaction{'s' if new != 1 else ''}"
    return summaries, preview(rows, categorize.auto_threshold()), label, not (ready and new), SHOWN


@callback(
    Output("import-store", "data", allow_duplicate=True),
    Input({"type": "import-card", "file": ALL}, "value"),
    State("import-store", "data"),
    prevent_initial_call=True,
)
def choose_card(values, store):
    if not repo.writable() or not store or not isinstance(ctx.triggered_id, dict):
        raise PreventUpdate
    index = ctx.triggered_id["file"]
    card = ctx.triggered[0]["value"]
    if not card or index >= len(store["files"]) or store["files"][index]["card"] == card:
        raise PreventUpdate
    return importer.prepare(importer.set_card(store, index, card))


@callback(
    Output("import-result", "children"),
    Output("import-store", "data", allow_duplicate=True),
    Output("import-batch", "data"),
    Output("import-undo", "style"),
    Output("import-card-status", "children"),
    Output("import-problems", "children", allow_duplicate=True),
    Input("import-button", "n_clicks"),
    State("import-store", "data"),
    prevent_initial_call=True,
)
def import_files(n_clicks, store):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if not store:
        return (dbc.Alert("Nothing to import. Drop a statement first.", color="secondary"),
                no_update, no_update, no_update, no_update, None)
    if not importer.ready_to_import(store):
        raise PreventUpdate

    try:
        result = repo.import_transactions(*importer.to_import(store))
    except Exception as e:
        return dbc.Alert(f"Nothing was imported: {e}", color="danger"), no_update, no_update, no_update, no_update, None

    sure, unsure, unknown = counts(store["transactions"], categorize.auto_threshold())
    review = unsure + unknown if result["added"] else 0
    # The files are used up, so a second click can't import them twice
    return (import_result(result, review), None, result["batch_id"] if result["added"] else None,
            INLINE if result["added"] else HIDDEN, card_status(repo.load_transactions()), None)


@callback(
    Output("import-store", "data", allow_duplicate=True),
    Output("import-problems", "children", allow_duplicate=True),
    Input("import-cancel", "n_clicks"),
    prevent_initial_call=True,
)
def cancel(n_clicks):
    return None, None


@callback(
    Output("import-result", "children", allow_duplicate=True),
    Output("import-batch", "data", allow_duplicate=True),
    Output("import-undo", "style", allow_duplicate=True),
    Output("import-card-status", "children", allow_duplicate=True),
    Input("import-undo", "n_clicks"),
    State("import-batch", "data"),
    prevent_initial_call=True,
)
def undo_import(n_clicks, batch_id):
    if not repo.writable() or not n_clicks or not batch_id:
        raise PreventUpdate
    try:
        removed = repo.undo_import(batch_id)
    except Exception as e:
        return dbc.Alert(f"Couldn't undo the import: {e}", color="danger"), no_update, no_update, no_update
    message = dbc.Alert(f"Import undone: removed {removed} transaction{'s' if removed != 1 else ''}.",
                        color="secondary")
    return message, None, HIDDEN, card_status(repo.load_transactions())
