"""The parts of the Overview page."""
from urllib.parse import urlencode

import dash_bootstrap_components as dbc
from dash import dcc, html

from core import fmt, merchant
from core.overview import ALL, NEEDS, WANTS
from core.parsers import card_label
from core.plot_theme import NECESSITY_COLORS

GROUPS = [
    {"label": "Category", "value": "Category"},
    {"label": "Need or want", "value": "Necessity"},
    {"label": "Card", "value": "Card"},
]
GROUP_COLUMN = {"Category": "Category", "Necessity": "Need or want", "Card": "Card"}
GROUP_TITLE = {"Category": "By category", "Necessity": "Needs and wants", "Card": "By card"}
NOT_SORTED = "Not sorted"  # how the Unknown need/want reads
DETAIL_LIMIT = 200
REVIEW_LINK = "/transactions?view=review"
HIDDEN_ICON = {"aria-hidden": "true"}


def series_name(group, value):
    """A series' name for people: a card's name, not its id."""
    if group == "Card":
        return card_label(value)
    if group == "Necessity" and value not in (NEEDS, WANTS):
        return NOT_SORTED
    return value


def transactions_link(search):
    """The Transactions page with its search box filled in."""
    return "/transactions?" + urlencode({"q": search})


# ---------- Filters ----------

def _field(label, control, wide=False):
    return html.Div([html.Div(label, className="mt-label"), control],
                    className="mt-field-wide" if wide else "mt-field")


def filter_controls(cards, category_names):
    """The card, category and group-by dropdowns, next to the period control."""
    card_options = [{"label": "All cards", "value": ALL}] + [{"label": card_label(c), "value": c} for c in cards]
    category_options = (
        [{"label": "All categories", "value": ALL}, {"label": "Needs only", "value": NEEDS},
         {"label": "Wants only", "value": WANTS}]
        + [{"label": name, "value": name} for name in category_names]
    )
    return [
        _field("Cards", dcc.Dropdown(id="ov-card", options=card_options, value=ALL, clearable=False)),
        _field("Categories", dcc.Dropdown(id="ov-category", options=category_options, value=ALL,
                                          clearable=False), wide=True),
        _field("Group by", dcc.Dropdown(id="ov-group", options=GROUPS, value="Category", clearable=False)),
    ]


# ---------- The figures across the top ----------

def _tile(label, value, *notes):
    return html.Div([
        html.Div(label, className="mt-tile-label"),
        html.Div(value, className="mt-tile-value"),
        *notes,
    ], className="mt-tile")


def _note(*children, tone=""):
    return html.Div(list(children), className=f"mt-tile-note {tone}".strip())


def change_note(change):
    """'16% below your monthly average', with an arrow; spending less reads as good."""
    if change is None:
        return _note("Nothing to compare with yet")
    points = round(change * 100)
    if points == 0:
        return _note("About the same as your monthly average")
    up = points > 0
    return _note(
        html.I(className=f"bi bi-arrow-{'up' if up else 'down'} me-1", **HIDDEN_ICON),
        f"{abs(points)}% {'above' if up else 'below'} your monthly average",
        tone="mt-bad" if up else "mt-good",
    )


def split_bar(needs, wants):
    """A thin bar in two parts: needs, then wants. A part with nothing in it draws nothing."""
    whole = needs + wants
    parts = [(name, amount) for name, amount in [(NEEDS, needs), (WANTS, wants)] if amount > 0]
    label = ", ".join(f"{name} {fmt.percent(amount / whole)}" for name, amount in parts)
    return html.Div(
        [html.Span(style={"flexGrow": amount, "background": NECESSITY_COLORS[name]}) for name, amount in parts],
        className="mt-split", role="img", **{"aria-label": label},
    )


def headline_tiles(h, review_count, data_end):
    """
    Args:
        h (core.overview.Headline): The figures.
        review_count (int): Transactions waiting for review, across all your data.
        data_end (pd.Timestamp): The date of your latest transaction.
    """
    month = fmt.month_name(h.month)
    if h.month_over:
        spent = _tile(f"Spent in {month}", fmt.money(h.month_total, cents=False), change_note(h.change))
    else:
        spent = _tile(f"Spent so far in {month}", fmt.money(h.month_total, cents=False),
                      _note(f"Your data runs to {data_end:%b} {data_end.day}"))

    first, last = h.average_months[0], h.average_months[-1]
    span = fmt.month_name(first, short=True) if first == last else \
        f"{fmt.month_name(first, short=True)} – {fmt.month_name(last, short=True)}"
    average = _tile("Monthly average", fmt.money(h.average, cents=False),
                    _note(f"{span}, {fmt.plural(len(h.average_months), 'month')}"))

    sorted_total = h.needs + h.wants
    if sorted_total > 0:
        notes = [split_bar(h.needs, h.wants),
                 _note(f"Needs {fmt.money(h.needs, cents=False)} · Wants {fmt.money(h.wants, cents=False)}")]
        if round(h.unsorted) > 0:
            notes.append(_note(f"Plus {fmt.money(h.unsorted, cents=False)} not sorted yet"))
        split = _tile("Needs and wants",
                      f"{fmt.percent(h.needs / sorted_total)} · {fmt.percent(h.wants / sorted_total)}", *notes)
    else:
        split = _tile("Needs and wants", "None yet", _note("Nothing here is sorted into needs or wants"))

    if review_count:
        action = dcc.Link(["Review them", html.I(className="bi bi-arrow-right ms-1", **HIDDEN_ICON)],
                          href=REVIEW_LINK, className="mt-tile-link")
    else:
        action = _note("Nothing waiting")
    review = _tile("To review", f"{review_count:,}", action)

    return [spent, average, split, review]


# ---------- Tables ----------

def _drill(kind, value, children, keyed=False):
    """A name you can click to list its transactions. keyed: it starts with a color swatch."""
    return html.Button(children, id={"type": "ov-drill", "kind": kind, "value": value},
                       className="mt-link-button mt-keyed" if keyed else "mt-link-button", type="button")


def _swatch(color):
    return html.Span(className="mt-swatch", style={"background": color}, **HIDDEN_ICON)


def _change_cell(change, in_month):
    if change is None:
        return html.Td("new", className="mt-num text-secondary")
    if in_month == 0:
        return html.Td("none", className="mt-num text-secondary")
    points = round(change * 100)
    tone = "mt-bad" if points > 0 else "mt-good" if points < 0 else ""
    return html.Td(fmt.percent(change, signed=True), className=f"mt-num {tone}".strip())


def group_table(table, group, month, colors, total):
    """
    The table under the chart, and its text version: per series, the
    average month, the latest month and the change.

    Args:
        table (pd.DataFrame): From core.overview.group_table.
        group (str): What the series are.
        month (pd.Period): The latest month that's over.
        colors (dict): Series -> color, as in the chart.
        total (core.overview.Headline): For the total row.
    """
    month_label = fmt.month_name(month, short=True)
    head = html.Thead(html.Tr([
        html.Th(GROUP_COLUMN[group], scope="col"),
        html.Th("Avg / month", scope="col", className="mt-num"),
        html.Th(month_label, scope="col", className="mt-num"),
        html.Th("vs average", scope="col", className="mt-num"),
    ]))
    body = html.Tbody([
        html.Tr([
            html.Th(_drill("group", row.name, [_swatch(colors[row.name]), series_name(group, row.name)],
                           keyed=True), scope="row"),
            html.Td(fmt.money(row.average, cents=False), className="mt-num"),
            html.Td(fmt.money(row.month, cents=False), className="mt-num"),
            _change_cell(row.change, row.month),
        ])
        for row in table.itertuples(index=False)
    ])
    foot = html.Tfoot(html.Tr([
        html.Th("Total", scope="row"),
        html.Td(fmt.money(total.average, cents=False), className="mt-num"),
        html.Td(fmt.money(total.month_total, cents=False), className="mt-num"),
        _change_cell(total.change, total.month_total),
    ]))
    return [
        html.H2(GROUP_TITLE[group], className="mt-panel-title"),
        html.Div(html.Table([head, body, foot], className="mt-data-table"), className="mt-table-scroll"),
    ]


def merchants_table(top, span):
    """Where the most money went in the period."""
    if top.empty:
        rows = [html.Tr(html.Td("No purchases in this period.", colSpan=3, className="text-secondary"))]
    else:
        rows = [
            html.Tr([
                html.Th(_drill("merchant", row.merchant, [
                    html.Span(merchant.display(row.merchant), className="d-block"),
                    html.Span(row.category, className="mt-subtle d-block"),
                ]), scope="row"),
                html.Td(f"{row.purchases:,}", className="mt-num"),
                html.Td(fmt.money(row.total, cents=False), className="mt-num"),
            ])
            for row in top.itertuples(index=False)
        ]
    return [
        html.H2(f"Top merchants, {span}", className="mt-panel-title"),
        html.Div(html.Table([
            html.Thead(html.Tr([
                html.Th("Merchant", scope="col"),
                html.Th("Purchases", scope="col", className="mt-num"),
                html.Th("Total", scope="col", className="mt-num"),
            ])),
            html.Tbody(rows),
        ], className="mt-data-table"), className="mt-table-scroll"),
    ]


# ---------- The list that opens on a click ----------

def detail_dialog():
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle(id="ov-detail-title")),
        dbc.ModalBody(id="ov-detail-body"),
    ], id="ov-detail", size="lg", scrollable=True, is_open=False)


def detail_body(rows, search):
    """
    The transactions behind a number, newest first.

    Args:
        rows (pd.DataFrame): The transactions.
        search (str): What to search the Transactions page for, to change them there.
    """
    shown = rows.sort_values(["Date", "id"], ascending=False).head(DETAIL_LIMIT)
    table = html.Table([
        html.Thead(html.Tr([
            html.Th("Date", scope="col"), html.Th("Merchant", scope="col"), html.Th("Card", scope="col"),
            html.Th("Category", scope="col"), html.Th("Amount", scope="col", className="mt-num"),
        ])),
        html.Tbody([
            html.Tr([
                html.Td(f"{row.Date:%b %d, %Y}", className="mt-nowrap"),
                html.Td(merchant.display(row.Merchant) if isinstance(row.Merchant, str) and row.Merchant
                        else row.Description, title=row.Description),
                html.Td(card_label(row.Card), className="mt-nowrap"),
                html.Td(row.Category),
                html.Td(fmt.money(row.Amount), className="mt-num"),
            ])
            for row in shown.itertuples(index=False)
        ]),
    ], className="mt-data-table")

    summary = f"{fmt.plural(len(rows), 'transaction')} · {fmt.money(rows['Amount'].sum())}"
    if len(rows) > DETAIL_LIMIT:
        summary += f". Showing the latest {DETAIL_LIMIT}."
    return [
        html.P(summary, className="text-secondary"),
        html.Div(table, className="mt-table-scroll"),
        html.P(dcc.Link(f"Search Transactions for “{search}”", href=transactions_link(search)),
               className="mt-2 mb-0"),
    ]
