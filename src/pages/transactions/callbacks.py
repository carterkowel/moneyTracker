"""
The Transactions page: review the categorizer's suggestions, change
categories and notes in the table, edit a transaction's details, and undo
the last change.

Every callback that changes data checks on the server that changes can be
saved (in the demo, that the visitor has a sandbox), since a request can be
made without the page.
"""
import datetime as dt

from dash import ALL, Input, Output, Patch, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from core import categorize, repo
from .components import REVIEW_PAGE, grid_rows, in_view, review_panel, similar_ids

INLINE = {"display": "inline-block"}
HIDDEN = {"display": "none"}
SHOW_ALL = 100_000


def _plural(n, word, plural=None):
    return f"{n} {word if n == 1 else (plural or word + 's')}"


# ---------- Building the page's parts ----------

def review_section(df, limit):
    """The review queue, with the categorizer's suggestions for the items shown."""
    if df.empty:
        return html.P(["No transactions yet. ", dcc.Link("Import a statement", href="/import"), " to get started."],
                      className="text-secondary")
    known = set(df["id"])
    review_ids = [i for i in repo.needs_review(categorize.auto_threshold()) if i in known]
    shown = df[df["id"].isin(review_ids[:limit])]
    predictions = dict(zip(shown["id"], categorize.predict_frame(shown)))
    return review_panel(df, review_ids, predictions, repo.category_names(), limit, repo.writable())


def view_rows(df, view):
    review_ids = repo.needs_review(categorize.auto_threshold())
    return grid_rows(in_view(df, view, review_ids), review_ids)


def message(text, ok=True):
    icon = "bi bi-check2 me-1" if ok else "bi bi-exclamation-triangle me-1"
    return html.Span([html.I(className=icon), text], className="text-success" if ok else "text-danger")


def change_outputs(first=False):
    """What every change updates: the review queue, the table, the message and the undo."""
    duplicate = not first
    return [
        Output("review-panel", "children", allow_duplicate=duplicate),
        Output("tx-grid", "rowData", allow_duplicate=duplicate),
        Output("tx-message", "children", allow_duplicate=duplicate),
        Output("tx-undo-store", "data", allow_duplicate=duplicate),
        Output("tx-undo", "style", allow_duplicate=duplicate),
    ]


def after_change(view, limit, text, undo):
    df = repo.load_transactions()
    return (review_section(df, limit or REVIEW_PAGE), view_rows(df, view), message(text), undo,
            INLINE if undo else HIDDEN)


def refused(error):
    return no_update, no_update, message(str(error), ok=False), no_update, no_update


# ---------- Review ----------

@callback(
    *change_outputs(first=True),
    Input({"type": "review-pick", "txn": ALL, "category": ALL}, "n_clicks"),
    Input({"type": "review-other", "txn": ALL}, "value"),
    State({"type": "review-similar", "txn": ALL}, "value"),
    State({"type": "review-always", "txn": ALL}, "value"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def pick_category(_picks, _others, _similar, _always, view, limit):
    trigger = ctx.triggered_id
    if not repo.writable() or not isinstance(trigger, dict) or not ctx.triggered[0]["value"]:
        raise PreventUpdate  # new buttons appearing, not a click
    transaction_id = int(trigger["txn"])
    category = trigger["category"] if trigger["type"] == "review-pick" else ctx.triggered[0]["value"]
    with_similar = {item["id"]["txn"]: item.get("value") for item in ctx.states_list[0]}
    always = {item["id"]["txn"]: item.get("value") for item in ctx.states_list[1]}

    df = repo.load_transactions()
    by_id = {row.id: row for row in df.itertuples()}
    if transaction_id not in by_id:
        return refused("That transaction isn't in your data anymore.")
    review_ids = repo.needs_review(categorize.auto_threshold())
    similar = similar_ids(by_id, review_ids, transaction_id) if transaction_id in review_ids else []
    row = by_id[transaction_id]
    name = row.Merchant if isinstance(row.Merchant, str) and row.Merchant else row.Description

    ids = [transaction_id] + (similar if with_similar.get(str(transaction_id)) else [])
    rule_id = None
    try:
        if always.get(str(transaction_id)):
            rule_id = repo.add_rule(name, category)  # first, so a name a rule can't use changes nothing
        before = repo.set_category(ids, category)
        if rule_id:
            before += categorize.apply_rule(rule_id)  # and every other past one you haven't set yourself
    except (ValueError, PermissionError) as e:
        if rule_id:
            repo.delete_rule(rule_id)
        return refused(e)

    text = f"Set {_plural(len(before), 'transaction')} to {category}."
    if rule_id:
        text += f" New rule: {name} is always {category}."
    return after_change(view, limit, text, {"snapshot": before, "rule": rule_id})


@callback(
    *change_outputs(),
    Input("review-accept-all", "n_clicks"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def accept_all(n_clicks, view, limit):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    before = repo.confirm_categories(repo.needs_review(categorize.auto_threshold()))
    text = f"Accepted {_plural(len(before), 'suggested category', 'suggested categories')}."
    return after_change(view, limit, text, {"snapshot": before} if before else None)


@callback(Output("review-limit", "data"), Input("review-more", "n_clicks"), prevent_initial_call=True)
def show_all_to_review(n_clicks):
    if not n_clicks:
        raise PreventUpdate
    return SHOW_ALL


@callback(
    Output("review-panel", "children", allow_duplicate=True),
    Input("review-limit", "data"),
    prevent_initial_call=True,
)
def show_more(limit):
    return review_section(repo.load_transactions(), limit)


# ---------- The table ----------

@callback(
    *change_outputs(),
    Input("tx-grid", "cellValueChanged"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def edit_cell(changes, view, limit):
    if not repo.writable() or not changes:
        raise PreventUpdate
    changes = changes if isinstance(changes, list) else [changes]
    before, texts = [], []
    try:
        for change in changes:
            transaction_id = int(change["rowId"])
            if change["colId"] == "Category":
                before += repo.set_category([transaction_id], change["value"])
                texts.append(f"Set to {change['value']}.")
            elif change["colId"] == "Notes":
                before += repo.snapshot([transaction_id])
                repo.update_transactions([{"id": transaction_id, "Notes": change["value"] or ""}])
                texts.append("Note saved.")
    except (ValueError, PermissionError) as e:
        # Redraw the rows, so the cell goes back to what's saved
        return no_update, view_rows(repo.load_transactions(), view), message(str(e), ok=False), no_update, no_update
    if not texts:
        raise PreventUpdate
    return after_change(view, limit, " ".join(dict.fromkeys(texts)), {"snapshot": before})


@callback(
    *change_outputs(),
    Input("bulk-apply", "n_clicks"),
    State("tx-grid", "selectedRows"),
    State("bulk-category", "value"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def set_selected(n_clicks, selected, category, view, limit):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if not selected:
        return refused("Tick the transactions to change first.")
    if not category:
        return refused("Choose a category first.")
    try:
        before = repo.set_category([int(row["id"]) for row in selected], category)
    except (ValueError, PermissionError) as e:
        return refused(e)
    return after_change(view, limit, f"Set {_plural(len(before), 'transaction')} to {category}.", {"snapshot": before})


@callback(
    Output("tx-grid", "rowData", allow_duplicate=True),
    Input("tx-view", "value"),
    prevent_initial_call=True,
)
def change_view(view):
    return view_rows(repo.load_transactions(), view)


@callback(Output("tx-grid", "dashGridOptions"), Input("tx-search", "value"), prevent_initial_call=True)
def search(text):
    options = Patch()
    options["quickFilterText"] = text or ""
    return options


# ---------- One transaction's details ----------

@callback(
    Output("details-dialog", "is_open"),
    Output("details-id", "data"),
    Output("details-description", "children"),
    Output("details-date", "value"),
    Output("details-amount", "value"),
    Output("details-notes", "value"),
    Output("details-error", "children"),
    Output("tx-message", "children", allow_duplicate=True),
    Input("details-open", "n_clicks"),
    State("tx-grid", "selectedRows"),
    prevent_initial_call=True,
)
def open_details(n_clicks, selected):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if not selected or len(selected) != 1:
        return (False, no_update, no_update, no_update, no_update, no_update, no_update,
                message("Tick one transaction to edit its details.", ok=False))
    [row] = repo.snapshot([int(selected[0]["id"])]) or [None]
    if row is None:
        return (False, no_update, no_update, no_update, no_update, no_update, no_update,
                message("That transaction isn't in your data anymore.", ok=False))
    return (True, row["id"], row["description_raw"], row["date"], row["amount_cents"] / 100,
            row["notes"] or "", None, no_update)


@callback(
    *change_outputs(),
    Output("details-dialog", "is_open", allow_duplicate=True),
    Output("details-error", "children", allow_duplicate=True),
    Input("details-save", "n_clicks"),
    State("details-id", "data"),
    State("details-date", "value"),
    State("details-amount", "value"),
    State("details-notes", "value"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def save_details(n_clicks, transaction_id, date, amount, notes, view, limit):
    if not repo.writable() or not n_clicks or transaction_id is None:
        raise PreventUpdate
    if amount in (None, ""):
        return no_update, no_update, no_update, no_update, no_update, True, "Enter the amount."
    before = repo.snapshot([transaction_id])
    try:
        changed = repo.update_transactions([{"id": transaction_id, "Date": date or "", "Amount": amount,
                                             "Notes": notes or ""}])
    except (ValueError, PermissionError) as e:
        return no_update, no_update, no_update, no_update, no_update, True, str(e)
    if not changed:
        return no_update, no_update, message("Nothing changed."), no_update, no_update, False, None
    return (*after_change(view, limit, "Saved.", {"snapshot": before}), False, None)


@callback(Output("details-dialog", "is_open", allow_duplicate=True), Input("details-cancel", "n_clicks"),
          prevent_initial_call=True)
def close_details(_n_clicks):
    return False


# ---------- Undo and export ----------

@callback(
    *change_outputs(),
    Input("tx-undo", "n_clicks"),
    State("tx-undo-store", "data"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def undo_change(n_clicks, saved, view, limit):
    if not repo.writable() or not n_clicks or not saved:
        raise PreventUpdate
    repo.restore(saved.get("snapshot") or [])
    if saved.get("rule"):
        repo.delete_rule(saved["rule"])
    return after_change(view, limit, "Undone.", None)


@callback(Output("export-download", "data"), Input("export-csv-btn", "n_clicks"), prevent_initial_call=True)
def export_transactions(_n_clicks):
    return dcc.send_string(repo.export_csv(), f"moneytracker-{dt.date.today():%Y-%m-%d}.csv")
