"""
The Settings page: categories, rules, and the categorizer's threshold and
backtest.

Every callback that changes data checks on the server that changes can be
saved (in the demo, that the visitor has a sandbox), since a request can be
made without the page. The backtest only reads; its result is kept per
version of the data, so running it again is free.
"""
import threading

from dash import ALL, Input, Output, State, callback, ctx, html, no_update
from dash.exceptions import PreventUpdate

from core import categorize, repo
from core.categorize import backtest
from core.parsers import CARD_NAMES, card_label
from core.parsers.common import DEMO_CARDS
from core.score import BUDGET_SETTING
from .components import (
    backtest_result, categories_table, categorizer_status, color_options, next_color, rules_table, score_now,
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
        return (True, None, "Add a category", "", None, color_options(), next_color(usage["color"]), HIDDEN,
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
    return (True, row["name"], f"Edit {row['name']}", row["name"], row["necessity"], color_options(row["color"]),
            row["color"], {}, others, None, f"Moves {moves} to the category you choose, then removes "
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
    prevent_initial_call=True,
)
def save_category(n_clicks, editing, name, necessity, color):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    try:
        if editing is None:
            saved = repo.add_category(name, necessity, color)
            text = f"Added {saved}."
        else:
            saved = repo.update_category(editing, name, necessity, color)
            text = f"Saved {saved}." if saved == editing else f"Renamed {editing} to {saved}."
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
    State("score-budget", "value"),
    prevent_initial_call=True,
)
def save_budget(n_clicks, budget):
    if not repo.writable() or not n_clicks:
        raise PreventUpdate
    if budget not in (None, "") and (not isinstance(budget, (int, float)) or budget < 0):
        return message("The budget has to be a positive amount, or empty.", ok=False), no_update
    repo.set_setting(BUDGET_SETTING, float(budget) if budget else None)
    text = f"Budget set to ${budget:,.0f} a month." if budget else "Using your average month as the budget."
    return message(text), score_now(repo.spending_score())
