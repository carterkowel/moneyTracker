"""
The Import page's statement check: a mark for each card's month saying
whether its statements are in, and what's missing (core/coverage.py).
"""
import datetime as dt

import dash_bootstrap_components as dbc
import pandas as pd
from dash import ALL, Input, Output, callback, ctx, html
from dash.exceptions import PreventUpdate

from core import coverage, fmt, repo
from core.parsers import card_label
from core.plot_theme import CARD_ORDER

NO_DATA = "No transactions yet. Upload a statement to get started."
UNUSED_ID = "coverage-unused"
STATES = {
    coverage.FULL: "Imported",
    coverage.PARTIAL: "Some days missing",
    coverage.NONE: "Nothing imported",
    coverage.OPEN: "Month not over",
}
HIDDEN_ICON = {"aria-hidden": "true"}


def _day(day):
    return f"{day:%b} {day.day}"


def _date(day, today):
    return _day(day) if day.year == today.year else f"{_day(day)}, {day.year}"


def _months(months):
    names = [fmt.month_name(m).split()[0] for m in months]
    if len(names) > 2:
        return f"from {names[0]} to {names[-1]}"
    return " and ".join(names)


def _mark(state, label=None):
    if state == coverage.BEFORE:
        return html.Span("–", className="mt-mark-before", title=label, role="img", **{"aria-label": label})
    if label is None:
        return html.Span(className=f"mt-mark mt-mark-{state}", **HIDDEN_ICON)
    return html.Span(className=f"mt-mark mt-mark-{state}", title=label, role="img", **{"aria-label": label})


def _cell_label(cell):
    name = fmt.month_name(cell.month)
    if cell.state == coverage.BEFORE:
        return f"{name}: before this card's first statement"
    text = f"{name}: {STATES[cell.state].lower()}"
    return text + f", {fmt.plural(cell.missing, 'day')}" if cell.state == coverage.PARTIAL else text


def _unused_button(gap, text, until_used=False):
    return dbc.Button(text, id={"type": UNUSED_ID, "card": gap.card, "start": gap.start.isoformat(),
                                "end": "" if until_used else gap.end.isoformat()},
                      color="secondary", outline=True, size="sm", className="mt-nowrap")


def _gap_item(gap, check, today, editable):
    label = card_label(gap.card)
    reach = coverage.csv_reach(gap.card)
    whole = gap.whole_months()
    button = None
    if gap.trailing:
        icon, title = "bi-clock", f"{label}: {_date(gap.start, today)} onward not imported yet"
        hint = "Its next statement or CSV brings it in."
        if reach and reach[1] <= 6:
            bank, months = reach
            deadline = (pd.Timestamp(gap.start) + pd.DateOffset(months=months)).date()
            hint = (f"{bank}'s CSV reaches back about {months} months, so download {_day(gap.start)} onward by "
                    f"{_date(deadline, today)}. After that, use the PDF statements.")
        if gap.days >= coverage.STOPPED_DAYS:
            button = _unused_button(gap, "Stopped using it", until_used=True)
    else:
        icon = "bi-exclamation-circle"
        if whole and whole[0].start_time.date() == gap.start and whole[-1].end_time.date() == gap.end:
            title = f"{label}: nothing in {_months(whole)}"
            hint = "Import its statement, or say you didn't use the card then."
        else:
            title = f"{label}: no transactions from {_date(gap.start, today)} to {_date(gap.end, today)}"
            span = fmt.plural(gap.days // 7, "week") if gap.days >= 14 else fmt.plural(gap.days, "day")
            hint = (f"{span[0].upper()}{span[1:]} with nothing on a card you use most weeks. A statement may have "
                    "been skipped." if check.weekly else "A statement may have been skipped, or you didn't use the card.")
        if reach:
            bank, months = reach
            if gap.start < (pd.Timestamp(today) - pd.DateOffset(months=months)).date():
                hint += f" That's further back than {bank}'s CSV reaches, so use the PDF statement."
        button = _unused_button(gap, "Didn't use it")
    return html.Li([
        html.I(className=f"bi {icon}", **HIDDEN_ICON),
        html.Div([html.Span(title, className="mt-strong d-block"), html.Span(hint, className="mt-subtle")],
                 className="mt-missing-text"),
        button if editable else None,
    ])


def _sorted(checks):
    rank = {card: i for i, card in enumerate(CARD_ORDER)}
    return sorted(checks, key=lambda c: (rank.get(c.card, len(rank)), c.card))


def panel(today=None):
    """The statement check, from your data as it is now."""
    rows = repo.load_transactions()
    if rows.empty:
        return html.P(NO_DATA, className="text-secondary mb-0")
    today = today or dt.date.today()
    checks = _sorted(coverage.check(rows, repo.imports(), repo.get_setting(coverage.UNUSED_SETTING, []), today))
    if not checks:
        return html.P("None of your cards has transactions in the past 12 months.", className="text-secondary mb-0")

    months = [cell.month for cell in checks[0].cells]
    head = html.Thead(html.Tr([html.Th("Card", scope="col")] + [
        html.Th(m.strftime("%b"), scope="col", title=fmt.month_name(m)) for m in months]))
    body = html.Tbody([
        html.Tr([html.Th([html.Span(card_label(c.card), className="d-block"),
                          html.Span(f"through {_date(c.through, today)}", className="mt-subtle")], scope="row")]
                + [html.Td(_mark(cell.state, _cell_label(cell))) for cell in c.cells])
        for c in checks
    ])
    # Days missing in this month are the next statement's to bring in; a finished month that isn't in is news
    this_month = today.replace(day=1)
    gaps = [(gap, c) for c in checks for gap in c.gaps if not gap.trailing or gap.start < this_month]
    gaps.sort(key=lambda pair: (pair[0].trailing, pair[0].start))
    editable = repo.writable()
    last = repo.last_import()
    when = f" Last import {_date(dt.date.fromisoformat(last['created_at'][:10]), today)}." if last else ""

    return html.Section([
        html.H2("Have you imported everything?", className="mt-panel-title"),
        html.P(f"Each mark is one card's month, from the statements you've imported.{when}",
               className="mt-subtle mb-2"),
        html.Div([html.Span([_mark(state), text]) for state, text in STATES.items()], className="mt-coverage-key"),
        html.Div(html.Table([head, body], className="mt-data-table mt-coverage"), className="mt-table-scroll"),
        html.H3("What's missing", className="mt-panel-title mt-3"),
        html.Ul([_gap_item(gap, c, today, editable) for gap, c in gaps], className="mt-missing") if gaps else
        html.P("Nothing: every card's statements are in, up to its latest import.", className="text-secondary mb-0"),
    ], className="mt-panel mb-0")


@callback(
    Output("import-card-status", "children", allow_duplicate=True),
    Input({"type": UNUSED_ID, "card": ALL, "start": ALL, "end": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def mark_unused(_clicks):
    """'Didn't use it': count the gap's days as covered from now on."""
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not ctx.triggered[0]["value"]:
        raise PreventUpdate  # the panel was redrawn, nothing was clicked
    unused = repo.get_setting(coverage.UNUSED_SETTING, [])
    try:
        repo.set_setting(coverage.UNUSED_SETTING,
                         coverage.add_unused(unused, trigger["card"], trigger["start"], trigger["end"] or None))
    except PermissionError:
        raise PreventUpdate from None
    return panel()
