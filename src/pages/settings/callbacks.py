"""
The Settings page: categories and their budgets, trips, tags, rules,
merchant names, copies, and the categorizer's threshold and backtest.

Every callback that changes data checks on the server that changes can be
saved (in the demo, that the visitor has a sandbox), since a request can be
made without the page. The backtest only reads; its result is kept per
version of the data, so running it again is free.
"""
import threading

import pandas as pd
from dash import ALL, Input, Output, State, callback, ctx, html, no_update
from dash.exceptions import PreventUpdate

from config import settings
from core import categorize, db, duplicates, fmt, merging, repo, score_mqtt, tags, trips
from core.categorize import backtest
from core.parsers import CARD_NAMES, card_label
from core.parsers.common import DEMO_CARDS
from core.score import TARGET_SETTING
from .components import (
    backtest_result, categories_table, categorizer_status, color_options, copies_body, gadget_status,
    merchant_names_body,
    next_color, rules_table, score_now, tags_table, trips_table,
)

HIDDEN = {"display": "none"}
_backtests = {}  # (data, labels version, threshold) -> result
_backtest_lock = threading.Lock()


def _plural(n, word, plural=None):
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def message(text, ok=True):
    icon = "bi bi-check2 me-1" if ok else "bi bi-exclamation-triangle me-1"
    return html.Span([html.I(className=icon), text], className="text-success" if ok else "text-danger")


def card_choices():
    """Cards a rule can be limited to: the ones the app reads statements for, and any in your data."""
    known = set(CARD_NAMES) - set(DEMO_CARDS)
    return sorted(known | set(repo.cards()), key=card_label)


def last_backtest():
    """The last backtest's result, or None. Saved with the data (in the demo, the visitor's sandbox)."""
    return repo.get_setting("last_backtest")


def run_backtest():
    key = (*repo.labels_key(), categorize.auto_threshold())
    with _backtest_lock:
        result = _backtests.get(key)
    if key not in _backtests:
        result = backtest.run()
        with _backtest_lock:
            _backtests[key] = result
            while len(_backtests) > 4:
                _backtests.pop(next(iter(_backtests)))
    if result is not None and repo.writable():
        repo.set_setting("last_backtest", result)
    return result


def refresh_outputs():
    """What a change to categories or rules updates."""
    return [
        Output("categories-table", "children", allow_duplicate=True),
        Output("rules-table", "children", allow_duplicate=True),
        Output("rule-category", "options", allow_duplicate=True),
        Output("categorizer-status", "children", allow_duplicate=True),
    ]


def refreshed():
    editable = repo.writable()
    return (categories_table(repo.category_usage(), editable), rules_table(repo.rules(), editable),
            repo.category_names(), categorizer_status(categorize.current().summary(), categorize.model_available()))


def unchanged():
    return no_update, no_update, no_update, no_update


# ---------- Categories ----------

def _usage(name):
    usage = repo.category_usage()
    match = usage[usage["name"].str.lower() == str(name).lower()]
    return (match.iloc[0], usage) if len(match) else (None, usage)


@callback(
    Output("category-dialog", "is_open"),
    Output("category-editing", "data"),
    Output("category-title", "children"),
    Output("category-name", "value"),
    Output("category-necessity", "value"),
    Output("category-color", "options"),
    Output("category-color", "value"),
    Output("category-budget", "value"),
    Output("category-existing", "style"),
    Output("category-merge-into", "options"),
    Output("category-merge-into", "value"),
    Output("category-merge-help", "children"),
    Output("category-delete", "disabled"),
    Output("category-delete-help", "children"),
    Output("category-error", "children"),
    Input({"type": "category-edit", "name": ALL}, "n_clicks"),
    Input("category-add", "n_clicks"),
    prevent_initial_call=True,
)
def open_category(_edits, _add):
    if not repo.writable() or not ctx.triggered_id or not ctx.triggered[0]["value"]:
        raise PreventUpdate  # in the demo, or the table redrawn rather than a click

    if ctx.triggered_id == "category-add":
        usage = repo.category_usage()
        return (True, None, "Add a category", "", None, color_options(), next_color(usage["color"]), None, HIDDEN,
                [], None, None, True, None, None)

    row, usage = _usage(ctx.triggered_id["name"])
    if row is None:
        raise PreventUpdate
    others = [name for name in usage["name"] if name != row["name"]]
    moves = f"its {_plural(int(row['transactions']), 'transaction')} and {_plural(int(row['rules']), 'rule')}"
    if row["transactions"]:
        delete_help = (f"{_plural(int(row['transactions']), 'transaction')} use it, so it can't be deleted. "
                       "Merge it into another category instead.")
    else:
        delete_help = "No transaction uses it." + (
            f" Its {_plural(int(row['rules']), 'rule')} will be deleted too." if row["rules"] else "")
    budget = None if pd.isna(row["budget"]) else float(row["budget"])
    return (True, row["name"], f"Edit {row['name']}", row["name"], row["necessity"], color_options(row["color"]),
            row["color"], budget, {}, others, None, f"Moves {moves} to the category you choose, then removes "
            f"{row['name']}.", bool(row["transactions"]), delete_help, None)


@callback(Output("category-dialog", "is_open", allow_duplicate=True), Input("category-cancel", "n_clicks"),
          prevent_initial_call=True)
def close_category(_n_clicks):
    return False


@callback(
    *refresh_outputs(),
    Output("categories-message", "children", allow_duplicate=True),
    Output("category-dialog", "is_open", allow_duplicate=True),
    Output("category-error", "children", allow_duplicate=True),
    Input("category-save", "n_clicks"),
    State("category-editing", "data"),
    State("category-name", "value"),
    State("category-necessity", "value"),
    State("category-color", "value"),
    State("category-budget", "value"),
    prevent_initial_call=True,
)
def save_category(n_clicks, editing, name, necessity, color, budget):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if budget not in (None, "") and (not isinstance(budget, (int, float)) or budget <= 0):
        return *unchanged(), no_update, True, "The budget has to be more than $0, or empty for none."
    try:
        if editing is None:
            saved = repo.add_category(name, necessity, color)
            text = f"Added {saved}."
        else:
            saved = repo.update_category(editing, name, necessity, color)
            text = f"Saved {saved}." if saved == editing else f"Renamed {editing} to {saved}."
        repo.set_budget(saved, budget)
    except (ValueError, PermissionError) as e:
        return *unchanged(), no_update, True, str(e)
    return *refreshed(), message(text), False, None


@callback(
    Output("category-merge-confirm", "displayed"),
    Output("category-merge-confirm", "message"),
    Output("category-error", "children", allow_duplicate=True),
    Input("category-merge", "n_clicks"),
    State("category-editing", "data"),
    State("category-merge-into", "value"),
    prevent_initial_call=True,
)
def ask_merge(n_clicks, editing, into):
    if not repo.writable() or not n_clicks or editing is None:
        raise PreventUpdate
    if not into:
        return False, no_update, "Choose the category to merge into."
    row, _ = _usage(editing)
    if row is None:
        return False, no_update, f"'{editing}' isn't one of your categories anymore."
    return (True, f"Move {_plural(int(row['transactions']), 'transaction')} and {_plural(int(row['rules']), 'rule')} "
            f"from {row['name']} to {into}, and remove {row['name']}? A backup is saved first.", None)


@callback(
    *refresh_outputs(),
    Output("categories-message", "children", allow_duplicate=True),
    Output("category-dialog", "is_open", allow_duplicate=True),
    Output("category-error", "children", allow_duplicate=True),
    Input("category-merge-confirm", "submit_n_clicks"),
    State("category-editing", "data"),
    State("category-merge-into", "value"),
    prevent_initial_call=True,
)
def merge_category(submitted, editing, into):
    if not repo.writable() or not submitted or editing is None:
        raise PreventUpdate
    try:
        moved = repo.merge_category(editing, into)
    except (ValueError, PermissionError) as e:
        return *unchanged(), no_update, True, str(e)
    return *refreshed(), message(f"Merged {editing} into {into}: moved {_plural(moved, 'transaction')}."), False, None


@callback(
    Output("category-delete-confirm", "displayed"),
    Output("category-delete-confirm", "message"),
    Input("category-delete", "n_clicks"),
    State("category-editing", "data"),
    prevent_initial_call=True,
)
def ask_delete(n_clicks, editing):
    if not repo.writable() or not n_clicks or editing is None:
        raise PreventUpdate
    row, _ = _usage(editing)
    rules = int(row["rules"]) if row is not None else 0
    return True, f"Delete {editing}?" + (f" Its {_plural(rules, 'rule')} will be deleted too." if rules else "")


@callback(
    *refresh_outputs(),
    Output("categories-message", "children", allow_duplicate=True),
    Output("category-dialog", "is_open", allow_duplicate=True),
    Output("category-error", "children", allow_duplicate=True),
    Input("category-delete-confirm", "submit_n_clicks"),
    State("category-editing", "data"),
    prevent_initial_call=True,
)
def delete_category(submitted, editing):
    if not repo.writable() or not submitted or editing is None:
        raise PreventUpdate
    try:
        deleted = repo.delete_category(editing)
    except (ValueError, PermissionError) as e:
        return *unchanged(), no_update, True, str(e)
    return *refreshed(), message(f"Deleted {deleted}."), False, None


# ---------- Trips ----------

def trip_spending():
    """Trip id -> (transactions, dollars) that the trip counts as travel."""
    found = repo.trips()
    if found.empty:
        return {}
    df = trips.apply(repo.load_transactions(spending=True), found, repo.categories())
    moved = df[df[trips.MOVED_FROM].notna()]
    out = {}
    for trip in found.itertuples(index=False):
        days = moved[(moved["Date"] >= pd.Timestamp(trip.first_day)) & (moved["Date"] <= pd.Timestamp(trip.last_day))]
        out[trip.id] = (days["id"].nunique(), float(days["Amount"].sum()))
    return out


def trips_refreshed():
    return trips_table(repo.trips(), trip_spending(), repo.writable())


@callback(
    Output("trips-table", "children", allow_duplicate=True),
    Output("trips-message", "children", allow_duplicate=True),
    Output("trip-name", "value"),
    Output("trip-dates", "start_date"),
    Output("trip-dates", "end_date"),
    Input("trip-add", "n_clicks"),
    State("trip-name", "value"),
    State("trip-dates", "start_date"),
    State("trip-dates", "end_date"),
    prevent_initial_call=True,
)
def add_trip(n_clicks, name, first, last):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    try:
        trip_id = repo.add_trip(name or "", first, last or first)
    except (ValueError, PermissionError) as e:
        return no_update, message(str(e), ok=False), no_update, no_update, no_update
    count, total = trip_spending().get(trip_id, (0, 0.0))
    text = f"Added {repo.clean_text(name)}." + (
        f" {_plural(count, 'transaction')} on those days now {'counts' if count == 1 else 'count'} as travel."
        if count else
        " None of your transactions on those days are in the categories it moves yet.")
    return trips_refreshed(), message(text), "", None, None


@callback(
    Output("trips-table", "children", allow_duplicate=True),
    Output("trips-message", "children", allow_duplicate=True),
    Input({"type": "trip-delete", "trip": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def delete_trip(_clicks):
    if not repo.writable() or not ctx.triggered_id or not ctx.triggered[0]["value"]:
        raise PreventUpdate
    try:
        repo.delete_trip(ctx.triggered_id["trip"])
    except PermissionError as e:
        return no_update, message(str(e), ok=False)
    return trips_refreshed(), message("Deleted the trip. Its days count as everyday spending again.")


# ---------- Tags ----------

def tags_refreshed():
    found = tags.tags()
    return tags_table(found, repo.writable()), found["name"].tolist()


@callback(
    Output("tags-message", "children", allow_duplicate=True),
    Input({"type": "tag-left-out", "tag": ALL}, "value"),
    prevent_initial_call=True,
)
def tag_left_out(_values):
    trigger = ctx.triggered_id
    if not repo.writable() or not isinstance(trigger, dict):
        raise PreventUpdate
    left_out = bool(ctx.triggered[0]["value"])
    current = tags.tags().set_index("name")["left_out"]
    if trigger["tag"] not in current or bool(current[trigger["tag"]]) == left_out:
        raise PreventUpdate  # the table was redrawn, nothing was switched
    try:
        tags.set_left_out(trigger["tag"], left_out)
    except (ValueError, PermissionError) as e:
        return message(str(e), ok=False)
    if left_out:
        return message(f"{trigger['tag']} is left out of your spending now: totals, budgets and the eating-out "
                       "score don't count it.")
    return message(f"{trigger['tag']} counts as your spending again.")


@callback(
    Output("tags-table", "children", allow_duplicate=True),
    Output("tag-rename-from", "options", allow_duplicate=True),
    Output("tags-message", "children", allow_duplicate=True),
    Input({"type": "tag-delete", "tag": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def delete_tag(_clicks):
    if not repo.writable() or not isinstance(ctx.triggered_id, dict) or not ctx.triggered[0]["value"]:
        raise PreventUpdate
    name = ctx.triggered_id["tag"]
    try:
        used = tags.delete(name)
    except (ValueError, PermissionError) as e:
        return no_update, no_update, message(str(e), ok=False)
    return (*tags_refreshed(),
            message(f"Deleted {name}" + (f" from {_plural(used, 'transaction')}." if used else ".")))


@callback(
    Output("tags-table", "children", allow_duplicate=True),
    Output("tag-rename-from", "options", allow_duplicate=True),
    Output("tags-message", "children", allow_duplicate=True),
    Output("tag-rename-from", "value"),
    Output("tag-rename-to", "value"),
    Input("tag-rename", "n_clicks"),
    State("tag-rename-from", "value"),
    State("tag-rename-to", "value"),
    prevent_initial_call=True,
)
def rename_tag(n_clicks, name, new_name):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if not name:
        return no_update, no_update, message("Choose the tag to rename.", ok=False), no_update, no_update
    before = set(tags.names())
    try:
        now = tags.rename(name, new_name or "")
    except (ValueError, PermissionError) as e:
        return no_update, no_update, message(str(e), ok=False), no_update, no_update
    merged = now in before and now.lower() != name.lower()
    text = f"Put {name} together with {now}." if merged else f"Renamed {name} to {now}."
    return (*tags_refreshed(), message(text), None, "")


# ---------- Merchant names (your own data only) ----------

def merchant_names_refreshed():
    try:
        merged = merging.merged()
    except ValueError as e:
        return merchant_names_body([], [], None, error=str(e))
    counts = merging.merchant_counts()
    return merchant_names_body(merging.suggestions(counts, merging.not_same_pairs()), merged, counts)


def _merged_message(changed, into):
    if not changed:
        return message(f"Merged into {into}.")
    return message(f"Merged into {into}. {_plural(changed, 'transaction')} now {'shows' if changed == 1 else 'show'} it.")


def _personal_click():
    """The pattern-matched button clicked, or None for a redraw (or in the demo)."""
    if settings.DEMO_MODE or not ctx.triggered_id or not ctx.triggered[0]["value"]:
        return None
    return ctx.triggered_id


@callback(
    Output("merchants-body", "children", allow_duplicate=True),
    Output("merchants-message", "children", allow_duplicate=True),
    Input({"type": "merge-suggested", "keep": ALL, "other": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def merge_suggested(_clicks):
    clicked = _personal_click()
    if clicked is None:
        raise PreventUpdate
    try:
        changed = merging.merge([clicked["other"]], clicked["keep"])
    except (ValueError, PermissionError) as e:
        return no_update, message(str(e), ok=False)
    return merchant_names_refreshed(), _merged_message(changed, clicked["keep"])


@callback(
    Output("merchants-body", "children", allow_duplicate=True),
    Output("merchants-message", "children", allow_duplicate=True),
    Input({"type": "not-same", "keep": ALL, "other": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def not_same(_clicks):
    clicked = _personal_click()
    if clicked is None:
        raise PreventUpdate
    merging.mark_not_same(clicked["keep"], clicked["other"])
    return merchant_names_refreshed(), message(f"Kept {clicked['keep']} and {clicked['other']} apart.")


@callback(
    Output("merge-into", "placeholder"),
    Input("merge-names", "value"),
    prevent_initial_call=True,
)
def suggest_name(names):
    """The name with the most transactions, as the one to merge into."""
    if not names:
        return "The name to use"
    counts = merging.merchant_counts()
    return max(names, key=lambda n: (counts.get(n, 0), -len(n)))


@callback(
    Output("merchants-body", "children", allow_duplicate=True),
    Output("merchants-message", "children", allow_duplicate=True),
    Input("merge-run", "n_clicks"),
    State("merge-names", "value"),
    State("merge-into", "value"),
    State("merge-into", "placeholder"),
    prevent_initial_call=True,
)
def merge_picked(n_clicks, names, into, suggested):
    if settings.DEMO_MODE or not n_clicks:
        raise PreventUpdate
    into = (into or "").strip() or (suggested if names and suggested in names else "")
    try:
        changed = merging.merge(names or [], into)
    except (ValueError, PermissionError) as e:
        return no_update, message(str(e), ok=False)
    return merchant_names_refreshed(), _merged_message(changed, " ".join(into.upper().split()))


@callback(
    Output("merchants-body", "children", allow_duplicate=True),
    Output("merchants-message", "children", allow_duplicate=True),
    Input({"type": "unmerge", "name": ALL, "variant": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def unmerge(_clicks):
    clicked = _personal_click()
    if clicked is None:
        raise PreventUpdate
    try:
        merging.unmerge(clicked["name"], clicked["variant"])
    except (ValueError, PermissionError) as e:
        return no_update, message(str(e), ok=False)
    return merchant_names_refreshed(), message(f"{clicked['variant']} has its own name again.")


# ---------- Copies (your own data only) ----------

def copies_refreshed():
    with db.connect() as conn:
        return copies_body(duplicates.find(conn), duplicates.left_alone(conn))


@callback(
    Output("copies-confirm", "displayed"),
    Output("copies-confirm", "message"),
    Input("copies-remove", "n_clicks"),
    prevent_initial_call=True,
)
def ask_remove_copies(n_clicks):
    if settings.DEMO_MODE or not n_clicks:
        raise PreventUpdate
    with db.connect() as conn:
        n = len(duplicates.find(conn))
    return True, (f"Remove {_plural(n, 'copy', 'copies')}? The transaction each is a copy of stays, and takes a "
                  "category or note you set on the copy. A backup is saved first.")


@callback(
    Output("copies-body", "children", allow_duplicate=True),
    Output("copies-message", "children", allow_duplicate=True),
    Input("copies-confirm", "submit_n_clicks"),
    prevent_initial_call=True,
)
def remove_copies(submitted):
    if settings.DEMO_MODE or not submitted:
        raise PreventUpdate
    with db.connect() as conn:
        ids = duplicates.find(conn)["id"].tolist()
    try:
        removed = duplicates.remove(ids)
    except PermissionError as e:
        return no_update, message(str(e), ok=False)
    return copies_refreshed(), message(f"Removed {_plural(removed, 'copy', 'copies')}.")


@callback(
    Output("copies-body", "children", allow_duplicate=True),
    Output("copies-message", "children", allow_duplicate=True),
    Input({"type": "copies-checked", "key": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def copies_checked(_clicks):
    clicked = _personal_click()
    if clicked is None:
        raise PreventUpdate
    date, cents, card = clicked["key"].split("|", 2)
    duplicates.mark_checked(date, int(cents) / 100, card)
    return copies_refreshed(), message("Marked as different purchases. They won't be listed again.")


def _set_of(key):
    """A set's key, 'date|cents|card' -> (date, amount in dollars, card)."""
    date, cents, card = key.split("|", 2)
    return date, int(cents) / 100, card


@callback(
    Output("copies-one-confirm", "displayed"),
    Output("copies-one-confirm", "message"),
    Output("copies-one-key", "data"),
    Input({"type": "copies-same", "key": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def ask_keep_one(_clicks):
    """Say which transaction stays and which go, before deleting anything."""
    clicked = _personal_click()
    if clicked is None:
        raise PreventUpdate
    date, amount, card = _set_of(clicked["key"])
    with db.connect() as conn:
        rows = duplicates.one_purchase(conn, date, amount, card)
    if len(rows) < 2:
        raise PreventUpdate
    kept, others = rows["name"].iloc[0], rows["name"].iloc[1:].tolist()
    gone = (f"the other {len(others)}" if len(others) > 2 else " and ".join(others))
    return True, (f"Keep {kept} ({date}, {fmt.money(amount)}, {card_label(card)}) and delete {gone}? The one kept "
                  "takes a category, note, tags or split you set on the others. A backup is saved first."), \
        clicked["key"]


@callback(
    Output("copies-body", "children", allow_duplicate=True),
    Output("copies-message", "children", allow_duplicate=True),
    Input("copies-one-confirm", "submit_n_clicks"),
    State("copies-one-key", "data"),
    prevent_initial_call=True,
)
def keep_one(submitted, key):
    if settings.DEMO_MODE or not submitted or not key:
        raise PreventUpdate
    try:
        deleted = duplicates.keep_one(*_set_of(key))
    except PermissionError as e:
        return no_update, message(str(e), ok=False)
    return copies_refreshed(), message(f"Kept one and deleted {_plural(deleted, 'transaction')}.")


# ---------- Rules ----------

def _cents(amount):
    return None if amount in (None, "") else repo.to_cents(amount)


@callback(
    Output("rule-apply", "label"),
    Input("rule-pattern", "value"),
    Input("rule-regex", "value"),
    Input("rule-card", "value"),
    Input("rule-min", "value"),
    Input("rule-max", "value"),
    prevent_initial_call=True,
)
def preview_rule(pattern, is_regex, card, min_amount, max_amount):
    """How many past transactions the rule being written would label."""
    default = "Also apply it to past transactions you haven't categorized yourself"
    rule = categorize.Rule.from_row({"id": 0, "pattern": pattern or "", "is_regex": bool(is_regex), "category": "",
                                     "card": card, "min_cents": _cents(min_amount), "max_cents": _cents(max_amount)})
    if not (pattern or "").strip() or rule is None:
        return default
    n = len(categorize.rule_matches(rule))
    if not n:
        return "Also apply it to past transactions (none you haven't categorized yourself match it yet)"
    return f"Also apply it to the {_plural(n, 'past transaction')} it matches that you haven't categorized yourself"


@callback(
    *refresh_outputs(),
    Output("rules-message", "children", allow_duplicate=True),
    Output("rule-pattern", "value"),
    Input("rule-add", "n_clicks"),
    State("rule-pattern", "value"),
    State("rule-regex", "value"),
    State("rule-category", "value"),
    State("rule-card", "value"),
    State("rule-min", "value"),
    State("rule-max", "value"),
    State("rule-apply", "value"),
    prevent_initial_call=True,
)
def add_rule(n_clicks, pattern, is_regex, category, card, min_amount, max_amount, apply):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if not category:
        return *unchanged(), message("Choose the category the rule sets.", ok=False), no_update
    try:
        rule_id = repo.add_rule(pattern or "", category, is_regex=bool(is_regex), card=card,
                                min_amount=min_amount, max_amount=max_amount)
        applied = categorize.apply_rule(rule_id) if apply else []
    except (ValueError, PermissionError) as e:
        return *unchanged(), message(str(e), ok=False), no_update
    text = "Added the rule."
    if apply:
        text += f" It set {_plural(len(applied), 'past transaction')} to {category}." if applied else \
            " No past transactions you haven't categorized yourself match it."
    return *refreshed(), message(text), ""


@callback(
    *refresh_outputs(),
    Output("rules-message", "children", allow_duplicate=True),
    Input({"type": "rule-delete", "rule": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def delete_rule(_clicks):
    if not repo.writable() or not ctx.triggered_id or not ctx.triggered[0]["value"]:
        raise PreventUpdate
    try:
        repo.delete_rule(ctx.triggered_id["rule"])
    except PermissionError as e:
        return *unchanged(), message(str(e), ok=False)
    return *refreshed(), message("Deleted the rule. Transactions it labeled keep their category.")


# ---------- The categorizer ----------

@callback(
    Output("categorizer-message", "children"),
    Output("backtest-result", "children", allow_duplicate=True),
    Input("auto-threshold", "value"),
    prevent_initial_call=True,
)
def set_threshold(value):
    if not repo.writable() or value is None:
        raise PreventUpdate
    try:
        repo.set_setting("auto_threshold", float(value))
    except PermissionError as e:
        return message(str(e), ok=False), no_update
    result = last_backtest()
    return (message(f"Saved. A guess less than {float(value):.0%} sure now waits for your review."),
            backtest_result(result, float(value)) if result else no_update)


@callback(
    Output("backtest-result", "children", allow_duplicate=True),
    Input("backtest-run", "n_clicks"),
    prevent_initial_call=True,
)
def show_backtest(n_clicks):
    if not n_clicks:
        raise PreventUpdate
    return backtest_result(run_backtest(), categorize.auto_threshold())


@callback(
    Output("score-message", "children"),
    Output("score-now", "children"),
    Input("score-save", "n_clicks"),
    State("score-target", "value"),
    prevent_initial_call=True,
)
def save_target(n_clicks, target):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if target not in (None, "") and (not isinstance(target, (int, float)) or target < 0):
        return message("The target has to be a positive amount, or empty.", ok=False), no_update
    repo.set_setting(TARGET_SETTING, float(target) if target else None)
    text = f"Target set to ${target:,.0f} a month." if target else "Using your typical month as the target."
    return message(text), score_now(repo.spending_score())


@callback(
    Output("score-sent", "children"),
    Input("score-send", "n_clicks"),
    prevent_initial_call=True,
)
def send_score(n_clicks):
    """Send the score to the gadget's broker now, changed or not."""
    if settings.DEMO_MODE or not n_clicks:
        raise PreventUpdate
    broker = score_mqtt.broker_from_env()
    try:
        score_mqtt.send(force=True, broker=broker)
    except score_mqtt.SendError:
        pass  # recorded in the status shown below
    return gadget_status(broker, score_mqtt.status())
