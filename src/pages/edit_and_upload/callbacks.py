import datetime as dt

import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, dcc, no_update
from dash.exceptions import PreventUpdate

from config.settings import DEMO_MODE
from core import importer, repo
from utils import assign_categories
from .components import load_card_currentness, load_root_table

SHOWN = {"display": "inline-block"}
HIDDEN = {"display": "none"}


def render_summary_and_table(editable):
    """The card summary and the transactions table, from the latest data."""
    df = repo.load_transactions()
    return load_card_currentness(df), load_root_table(df, editable=editable)


def notice(message, color):
    return dbc.Alert(message, color=color, dismissable=True, className="py-2 mb-0")


@callback(
    Output('upload-output', 'children'),
    Output('temp-df-store', 'data'),
    Output('run-updater-btn', 'disabled'),
    Output('upload-data', 'contents'),
    Input('upload-data', 'contents'),
    State('upload-data', 'filename'),
    prevent_initial_call=True
)
def handle_file_upload(list_of_contents, list_of_names):
    # The upload box is disabled in demo mode, but the callback can still be called directly
    if DEMO_MODE or not list_of_contents:
        raise PreventUpdate

    uploads, report = importer.read_uploads(list_of_contents, list_of_names)

    # Clearing the upload lets the same file be uploaded again, e.g. after editing statement_rules.json
    if not any(len(upload.kept) for upload in uploads):
        return f"{report}\n\nThere's nothing to import.", None, True, None
    report += "\n\nClick Import transactions to add them to your data. Any already there are skipped."
    return report, importer.to_store(uploads), False, None


@callback(
    Output('run-updater-output', 'children'),
    Output('data-updated-flag', 'data'),
    Output('temp-df-store', 'data', allow_duplicate=True),
    Output('run-updater-btn', 'disabled', allow_duplicate=True),
    Output('last-import-store', 'data'),
    Output('undo-import-btn', 'style'),
    Input('run-updater-btn', 'n_clicks'),
    State('temp-df-store', 'data'),
    prevent_initial_call=True
)
def run_statement_updater(n_clicks, stored):
    if DEMO_MODE:
        raise PreventUpdate

    if not stored:
        return "Nothing to import. Upload a statement first.", no_update, no_update, True, no_update, no_update

    try:
        files, df = importer.from_store(stored)
        result = repo.import_transactions(files, assign_categories(df))
    except Exception as e:
        return f"Nothing was imported: {e}", no_update, no_update, no_update, no_update, no_update

    # The uploaded files are used up, so a second click can't import them twice
    undo_style = SHOWN if result["added"] else HIDDEN
    return importer.describe_import(result), result["batch_id"], None, True, result["batch_id"], undo_style


@callback(
    Output('run-updater-output', 'children', allow_duplicate=True),
    Output('data-updated-flag', 'data', allow_duplicate=True),
    Output('last-import-store', 'data', allow_duplicate=True),
    Output('undo-import-btn', 'style', allow_duplicate=True),
    Input('undo-import-btn', 'n_clicks'),
    State('last-import-store', 'data'),
    prevent_initial_call=True
)
def undo_last_import(n_clicks, batch_id):
    if DEMO_MODE or not batch_id:
        raise PreventUpdate

    try:
        removed = repo.undo_import(batch_id)
    except Exception as e:
        return f"Couldn't undo the import: {e}", no_update, no_update, no_update
    return f"Import undone: removed {removed} transactions.", f"undo-{batch_id}", None, HIDDEN


@callback(
    Output('transaction-summary', 'children'),
    Output('root-table-container', 'children'),
    Output('editor-mode-flag', 'data'),
    Output('save-confirm-modal', 'is_open'),
    Output('save-status', 'children'),
    Output('editor-toggle-btn', 'value'),
    Input('editor-toggle-btn', 'value'),
    Input('confirm-save-btn', 'n_clicks'),
    Input('discard-changes-btn', 'n_clicks'),
    Input('data-updated-flag', 'data'),
    State('editor-mode-flag', 'data'),
    State('root-data-table', 'data'),
    prevent_initial_call=True
)
def handle_editor_and_updates(toggle_on, save_click, discard_click, data_flag, is_editor_mode, table_data):
    triggered_id = ctx.triggered_id

    # Transactions were imported, or an import was undone
    if triggered_id == 'data-updated-flag':
        return *render_summary_and_table(is_editor_mode), is_editor_mode, False, None, no_update

    # Editor toggle
    if triggered_id == 'editor-toggle-btn':
        if toggle_on and not is_editor_mode:
            # Start editing from the latest data
            table = load_root_table(repo.load_transactions(), editable=True)
            return no_update, table, True, False, None, no_update
        if not toggle_on and is_editor_mode:
            # Ask whether to save or discard
            return no_update, no_update, no_update, True, no_update, no_update
        raise PreventUpdate

    # Save
    if triggered_id == 'confirm-save-btn':
        # The save button is disabled in demo mode, but the callback can still be called directly
        if DEMO_MODE:
            raise PreventUpdate
        try:
            changed = repo.update_transactions(table_data or [])
        except Exception as e:
            # Nothing was saved. Keep editing, so the value can be fixed.
            return no_update, no_update, True, False, notice(f"Not saved. {e}", "danger"), True
        if changed:
            message = notice(f"Saved changes to {changed} transaction{'s' if changed != 1 else ''}.", "success")
        else:
            message = notice("There were no changes to save.", "secondary")
        return *render_summary_and_table(False), False, False, message, no_update

    # Discard
    if triggered_id == 'discard-changes-btn':
        return *render_summary_and_table(False), False, False, notice("Changes discarded.", "secondary"), no_update

    raise PreventUpdate


@callback(
    Output('export-download', 'data'),
    Input('export-csv-btn', 'n_clicks'),
    prevent_initial_call=True
)
def export_transactions(n_clicks):
    return dcc.send_string(repo.export_csv(), f"moneytracker-{dt.date.today():%Y-%m-%d}.csv")


@callback(
    Output("editor-toggle-label", "children"),
    Output("editor-toggle-label", "className"),
    Input("editor-toggle-btn", "value")
)
def update_editor_toggle(is_edit_mode):
    if is_edit_mode:
        return "Editing. Switch off to save or discard your changes.", "fw-semibold"
    return "Viewing. Switch on to edit.", "text-secondary"
