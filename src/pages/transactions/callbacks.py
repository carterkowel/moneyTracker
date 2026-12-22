"""
The Transactions page: review the categorizer's suggestions, change
categories and notes in the table, tag transactions, split one across
categories, edit a transaction's details, and undo the last change.

Every callback that changes data checks on the server that changes can be
saved (in the demo, that the visitor has a sandbox), since a request can be
made without the page.
"""
import datetime as dt

from dash import ALL, Input, Output, Patch, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from components.links import merchant_href
from core import categorize, merchant, merchant_stats, repo, splits, tags
from core.fmt import money
from .components import REVIEW_PAGE, grid_rows, in_view, review_panel, similar_ids, tags_on, view_options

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
    return grid_rows(in_view(df, view, review_ids), review_ids, splits.all_parts())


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
    text = f"Set {_plural(len(before), 'transaction')} to {category}."
    joined = sum(1 for row in before if row["splits"])
    if joined:
        text += f" {_plural(joined, 'split one is', 'split ones are')} in one piece again."
    return after_change(view, limit, text, {"snapshot": before})


@callback(
    Output("tx-grid", "rowData", allow_duplicate=True),
    Input("tx-view", "value"),
    prevent_initial_call=True,
)
def change_view(view):
    return view_rows(repo.load_transactions(), view)


def merchant_link(text, rows=None):
    """A search for a merchant's name links to the merchant's page."""
    text = (text or "").strip()
    if len(text) < 2:
        return None
    name = merchant_stats.find(repo.load_transactions() if rows is None else rows, text)
    if name is None:
        return None
    return dcc.Link(f"{merchant.display(name)} has a page of its own →", href=merchant_href(name))


@callback(
    Output("tx-grid", "dashGridOptions"),
    Output("tx-merchant-link", "children"),
    Input("tx-search", "value"),
    prevent_initial_call=True,
)
def search(text):
    options = Patch()
    options["quickFilterText"] = text or ""
    return options, merchant_link(text)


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


# ---------- Tags ----------

def _tags_on(ids):
    found = tags.of(ids)
    counts = {}
    for names in found.values():
        for name in names:
            counts[name] = counts.get(name, 0) + 1
    return tags_on(sorted(counts.items(), key=lambda item: item[0].lower()), len(ids))


def _tag_options():
    return [html.Option(value=name) for name in tags.names()]


@callback(
    Output("tag-dialog", "is_open"),
    Output("tag-ids", "data"),
    Output("tag-title", "children"),
    Output("tag-current", "children"),
    Output("tag-options", "children"),
    Output("tag-name", "value"),
    Output("tag-error", "children"),
    Output("tx-message", "children", allow_duplicate=True),
    Input("tag-open", "n_clicks"),
    State("tx-grid", "selectedRows"),
    prevent_initial_call=True,
)
def open_tags(n_clicks, selected):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if not selected:
        return (False, *[no_update] * 6, message("Tick the transactions to tag first.", ok=False))
    ids = [int(row["id"]) for row in selected]
    title = f"Tag {_plural(len(ids), 'transaction')}" if len(ids) > 1 else f"Tag {selected[0]['Description']}"
    return True, ids, title, _tags_on(ids), _tag_options(), "", None, no_update


def tag_outputs():
    return [
        *change_outputs(),
        Output("tag-current", "children", allow_duplicate=True),
        Output("tag-options", "children", allow_duplicate=True),
        Output("tag-name", "value", allow_duplicate=True),
        Output("tag-error", "children", allow_duplicate=True),
        Output("tx-view", "options", allow_duplicate=True),
    ]


def _after_tags(ids, view, limit, text, before):
    return (*after_change(view, limit, text, {"snapshot": before}), _tags_on(ids), _tag_options(), "", None,
            view_options(tags.names()))


@callback(
    *tag_outputs(),
    Input("tag-add", "n_clicks"),
    Input("tag-name", "n_submit"),
    State("tag-ids", "data"),
    State("tag-name", "value"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def add_tag(_clicks, _submit, ids, name, view, limit):
    if not repo.writable() or not ids:
        raise PreventUpdate
    before = repo.snapshot(ids)
    try:
        name, added = tags.add(ids, name or "")
    except (ValueError, PermissionError) as e:
        return (*[no_update] * 8, str(e), no_update)
    if not added:
        text = f"{'They all have' if len(ids) > 1 else 'It has'} {name} already."
    else:
        text = f"Added {name} to {_plural(added, 'transaction')}."
    return _after_tags(ids, view, limit, text, before)


@callback(
    *tag_outputs(),
    Input({"type": "tag-remove", "tag": ALL}, "n_clicks"),
    State("tag-ids", "data"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def remove_tag(_clicks, ids, view, limit):
    if not repo.writable() or not ids or not isinstance(ctx.triggered_id, dict) or not ctx.triggered[0]["value"]:
        raise PreventUpdate  # new buttons appearing, not a click
    name = ctx.triggered_id["tag"]
    before = repo.snapshot(ids)
    try:
        removed = tags.remove(ids, name)
    except PermissionError as e:
        return (*[no_update] * 8, str(e), no_update)
    return _after_tags(ids, view, limit, f"Took {name} off {_plural(removed, 'transaction')}.", before)


@callback(Output("tag-dialog", "is_open", allow_duplicate=True), Input("tag-close", "n_clicks"),
          prevent_initial_call=True)
def close_tags(_n_clicks):
    return False


# ---------- Splitting one ----------

PARTS = range(splits.MAX_PARTS)


@callback(
    Output("split-dialog", "is_open"),
    Output("split-id", "data"),
    Output("split-total", "data"),
    Output("split-summary", "children"),
    Output({"type": "split-category", "i": ALL}, "value"),
    Output({"type": "split-amount", "i": ALL}, "value"),
    Output("split-count", "data"),
    Output("split-remove", "style"),
    Output("split-error", "children"),
    Output("tx-message", "children", allow_duplicate=True),
    Input("split-open", "n_clicks"),
    State("tx-grid", "selectedRows"),
    prevent_initial_call=True,
)
def open_split(n_clicks, selected):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    unchanged = [no_update] * splits.MAX_PARTS  # a pattern (ALL) output takes a list
    nothing = [no_update, no_update, no_update, unchanged, unchanged, no_update, no_update, no_update]
    if not selected or len(selected) != 1:
        return (False, *nothing, message("Tick one transaction to split it.", ok=False))
    [row] = repo.snapshot([int(selected[0]["id"])]) or [None]
    if row is None:
        return (False, *nothing, message("That transaction isn't in your data anymore.", ok=False))
    found = splits.parts(row["id"])
    if found:
        categories = [p["category"] or splits.PAID_BACK for p in found]
        amounts = [p["amount"] for p in found]
    else:  # the whole of it in its category; the empty amount gets what the other parts don't
        categories, amounts = [row["category"], None], [None, None]
    count = max(2, len(categories))
    categories += [None] * (splits.MAX_PARTS - len(categories))
    amounts += [None] * (splits.MAX_PARTS - len(amounts))
    summary = f"{row['description_raw']} · {row['date']} · {money(row['amount_cents'] / 100)}"
    return (True, row["id"], row["amount_cents"], summary, categories, amounts, count,
            INLINE if found else HIDDEN, None, no_update)


@callback(Output("split-count", "data", allow_duplicate=True), Input("split-more", "n_clicks"),
          State("split-count", "data"), prevent_initial_call=True)
def add_part(n_clicks, count):
    if not n_clicks or (count or 2) >= splits.MAX_PARTS:
        raise PreventUpdate
    return (count or 2) + 1


@callback(Output({"type": "split-row", "i": ALL}, "style"), Output("split-more", "style"),
          Input("split-count", "data"))
def show_parts(count):
    count = count or 2
    return [None if i < count else HIDDEN for i in PARTS], HIDDEN if count >= splits.MAX_PARTS else None


@callback(
    Output("split-left", "children"),
    Input({"type": "split-amount", "i": ALL}, "value"),
    Input("split-count", "data"),
    State("split-total", "data"),
)
def parts_so_far(amounts, count, total):
    if total is None:
        return None
    entered = [a for a in amounts[:count or 2] if a not in (None, "")]
    try:
        so_far = sum(repo.to_cents(a) for a in entered)
    except (TypeError, ValueError):
        return None
    left = total - so_far
    if not left:
        return f"The parts add up to {money(total / 100)}."
    return f"{money(so_far / 100)} of {money(total / 100)} so far: {money(left / 100)} left."


@callback(
    *change_outputs(),
    Output("split-dialog", "is_open", allow_duplicate=True),
    Output("split-error", "children", allow_duplicate=True),
    Input("split-save", "n_clicks"),
    State("split-id", "data"),
    State({"type": "split-category", "i": ALL}, "value"),
    State({"type": "split-amount", "i": ALL}, "value"),
    State("split-count", "data"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def save_split(n_clicks, transaction_id, categories, amounts, count, view, limit):
    if not repo.writable() or not n_clicks or transaction_id is None:
        raise PreventUpdate
    count = count or 2
    rows = [{"category": c, "amount": a} for c, a in zip(categories[:count], amounts[:count])]
    try:
        before = splits.split(transaction_id, rows)
    except (ValueError, PermissionError) as e:
        return no_update, no_update, no_update, no_update, no_update, True, str(e)
    found = splits.parts(transaction_id)
    text = f"Split {before[0]['description_raw']} into {len(found)} parts."
    return (*after_change(view, limit, text, {"snapshot": before}), False, None)


@callback(
    *change_outputs(),
    Output("split-dialog", "is_open", allow_duplicate=True),
    Input("split-remove", "n_clicks"),
    State("split-id", "data"),
    State("tx-view", "value"),
    State("review-limit", "data"),
    prevent_initial_call=True,
)
def remove_split(n_clicks, transaction_id, view, limit):
    if not repo.writable() or not n_clicks or transaction_id is None:
        raise PreventUpdate
    try:
        before = splits.unsplit(transaction_id)
    except PermissionError as e:
        return (*refused(e), False)
    text = f"{before[0]['description_raw']} is in one piece again, in {before[0]['category']}."
    return (*after_change(view, limit, text, {"snapshot": before}), False)


@callback(Output("split-dialog", "is_open", allow_duplicate=True), Input("split-cancel", "n_clicks"),
          prevent_initial_call=True)
def close_split(_n_clicks):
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
