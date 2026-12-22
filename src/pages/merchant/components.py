"""The parts of a merchant's page."""
import dash_bootstrap_components as dbc
from dash import dcc, html

from components.grid import SOURCE_LABELS
from components.links import transactions_href
from core import fmt, merchant
from core.merchant_stats import WEEKDAYS
from core.parsers import card_label
from core.plot_theme import GRAPH_CONFIG, paint

HIDDEN_ICON = {"aria-hidden": "true"}


def _tile(label, value, *notes):
    return html.Div([html.Div(label, className="mt-tile-label"), html.Div(value, className="mt-tile-value"),
                     *notes], className="mt-tile")


def _note(*children, tone=""):
    return html.Div(list(children), className=f"mt-tile-note {tone}".strip())


def _arrow(up):
    return html.I(className=f"bi bi-arrow-{'up' if up else 'down'} me-1", **HIDDEN_ICON)


def header(s, merged_count):
    parts = [s.category, f"{fmt.plural(s.all_count, 'transaction')} since {s.first:%b} {s.first.year}"]
    if merged_count:
        parts.append(f"{fmt.plural(merged_count + 1, 'name')} merged into one")
    return html.Div([
        html.H1(merchant.display(s.name), className="mb-0"),
        html.P(" · ".join(parts), className="text-secondary mb-0"),
    ], className="mb-3")


def actions(s, category_names, other_names, editable, can_merge):
    """Change its category, merge another name into it, and its category's budget."""
    if not editable:
        return None
    items = [
        html.Div([
            html.Label("Category", htmlFor="merchant-category", className="mt-label"),
            html.Div([
                dcc.Dropdown(id="merchant-category", options=list(category_names), value=s.category,
                             clearable=False, className="mt-field-wide"),
                dbc.Button("Change category", id="merchant-category-apply", color="primary", outline=True),
            ], className="mt-inline-controls"),
        ], className="mt-field-group"),
    ]
    if can_merge:
        items.append(html.Div([
            html.Label("Merge another name into this one", htmlFor="merchant-merge", className="mt-label"),
            html.Div([
                dcc.Dropdown(id="merchant-merge", options=[{"label": merchant.display(n), "value": n}
                                                           for n in other_names],
                             placeholder="Pick a name", className="mt-field-wide"),
                dbc.Button("Merge", id="merchant-merge-apply", color="secondary", outline=True),
            ], className="mt-inline-controls"),
        ], className="mt-field-group"))
    items.append(html.A(f"Budget for {s.category} →", href="/settings#categories", className="mt-budget-link"))
    return html.Section([
        html.Div(items, className="mt-filter-row mb-0"),
        html.Div(id="merchant-message", className="mt-status", role="status"),
    ], className="mb-2")


def tiles(s):
    category = s.category.lower()
    year = _tile("Past 12 months", fmt.money(s.total, cents=False),
                 _note(fmt.plural(s.count, "purchase") +
                       (f" · {fmt.percent(s.category_share)} of your {category}" if s.category_share is not None
                        else "")))
    if s.average is None:
        average = _tile("Average purchase", "—", _note("No purchases in the past 12 months"))
    else:
        notes = []
        if s.average_before is None:
            notes.append(_note("Nothing the year before to compare with"))
        elif round(s.average) == round(s.average_before):
            notes.append(_note(f"About the same as the year before ({fmt.money(s.average_before)})"))
        else:
            up = s.average > s.average_before
            notes.append(_note(_arrow(up), f"{'Up' if up else 'Down'} from {fmt.money(s.average_before)} "
                               "the year before"))
        average = _tile("Average purchase", fmt.money(s.average), *notes)

    busiest = s.busiest
    days = (_tile("Busiest days", " and ".join(busiest[0]), _note(f"{fmt.percent(busiest[1])} of purchases"))
            if busiest else _tile("Busiest days", "—", _note("Too few purchases to say")))

    month = s.month
    spent = float(s.totals.iloc[-1]) if len(s.totals) else 0.0
    if month is None:
        last = _tile("Latest month", "—")
    else:
        lowest = len(s.totals) > 2 and spent <= s.totals.min() and spent < s.typical
        highest = len(s.totals) > 2 and spent >= s.totals.max() and spent > s.typical
        if lowest:
            note = _note(_arrow(False), "Your lowest month of the past year", tone="mt-good")
        elif highest:
            note = _note(_arrow(True), "Your highest month of the past year", tone="mt-bad")
        elif s.typical > 0:
            change = (spent - s.typical) / s.typical
            points = round(change * 100)
            note = _note(f"About your typical month ({fmt.money(s.typical, cents=False)})") if points == 0 else \
                _note(_arrow(points > 0), f"{abs(points)}% {'above' if points > 0 else 'below'} your typical month "
                      f"({fmt.money(s.typical, cents=False)})")
        else:
            note = _note("Your typical month has none")
        last = _tile(fmt.month_name(month), fmt.money(spent, cents=False), note)
    return html.Section([year, average, days, last], className="mt-tiles", **{"aria-label": "Summary"})


def charts(s, color):
    top = max(s.weekdays) if s.weekdays else 0
    bars = html.Div([
        html.Div([
            html.Span(str(n) if n else "", className="mt-day-count"),
            html.Span(className="mt-day-bar", style={"height": f"{(n / top * 100) if top else 0:.1f}%",
                                                     "background": paint(color)}),
            html.Span(day, className="mt-day-name"),
        ], className="mt-day")
        for day, n in zip(WEEKDAYS, s.weekdays)
    ], className="mt-days", **HIDDEN_ICON)
    text = "Purchases in the past 12 months: " + ", ".join(f"{d} {n}" for d, n in zip(WEEKDAYS, s.weekdays)) + "."
    return html.Div([
        html.Section([
            html.Div([html.H2("Each month", className="mt-panel-title"),
                      html.Span(f"Dashed line: your typical month, {fmt.money(s.typical, cents=False)}",
                                className="mt-subtle")], className="mt-panel-head"),
            dcc.Graph(id="merchant-chart", config=GRAPH_CONFIG),
        ], className="mt-panel mt-wide"),
        html.Section([
            html.H2("By day of the week", className="mt-panel-title"),
            bars,
            html.P(text, className="mt-subtle mb-0 mt-2"),
        ], className="mt-panel mt-narrow"),
    ], className="mt-columns")


def latest_table(s):
    rows = [html.Tr([
        html.Td(f"{r.Date:%b} {r.Date.day}, {r.Date.year}", className="mt-nowrap"),
        html.Td(r.Description),
        html.Td(card_label(r.Card), className="mt-nowrap"),
        html.Td(fmt.money(r.Amount), className="mt-num"),
    ]) for r in s.latest.itertuples(index=False)]
    return html.Section([
        html.H2("Latest purchases", className="mt-panel-title"),
        html.Div(html.Table([
            html.Thead(html.Tr([html.Th("Date", scope="col"), html.Th("As printed on the statement", scope="col"),
                                html.Th("Card", scope="col"), html.Th("Amount", scope="col", className="mt-num")])),
            html.Tbody(rows),
        ], className="mt-data-table"), className="mt-table-scroll"),
        html.P(dcc.Link(f"All {s.all_count:,} in Transactions →", href=transactions_href(s.name)),
               className="mt-2 mb-0"),
    ], className="mt-panel mt-wide")


def labels_panel(s, merged, not_same, best_card):
    """How it's labeled: its category and who set it, its spellings, merged names and the best card."""
    sources = [f"{SOURCE_LABELS.get(src, src or 'not set')} ({n})" for src, n in s.sources.items()]
    rows = [("Category", f"{s.category}. Set by: {', '.join(sources)}.")]
    rows.append(("Printed as", "; ".join(f"{text} ({n})" for text, n in s.spellings)))
    if merged:
        rows.append(("Names merged here", " · ".join(merged)))
    if not_same:
        rows.append(("Not the same as", " · ".join(merchant.display(n) for n in not_same)))
    if best_card:
        rows.append(("Best card for it", [best_card, " ", dcc.Link("Which card to use →", href="/tools/cards/yours")]))
    return html.Section([
        html.H2("How it's labeled", className="mt-panel-title"),
        html.Table(html.Tbody([html.Tr([html.Th(label, scope="row"), html.Td(value)]) for label, value in rows]),
                   className="mt-data-table mt-facts"),
    ], className="mt-panel mt-narrow")
