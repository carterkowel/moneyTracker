"""The parts of the Recurring charges page."""
from urllib.parse import urlencode

from dash import dcc, html

from core import fmt, merchant
from core.parsers import card_label
from core.recurring import recent_rise

HIDDEN_ICON = {"aria-hidden": "true"}


def _day(day):
    return f"{day:%b} {day.day}, {day.year}"


def _tile(label, value, note=None):
    return html.Div([html.Div(label, className="mt-tile-label"), html.Div(value, className="mt-tile-value"),
                     html.Div(note, className="mt-tile-note") if note else None], className="mt-tile")


def tiles(active, data_end):
    yearly = sum(r.yearly for r in active)
    rises = [r for r in active if recent_rise(r, data_end)]
    return [
        _tile("A month", fmt.money(yearly / 12, cents=False), "Active recurring charges, on average"),
        _tile("A year", fmt.money(yearly, cents=False), f"{fmt.plural(len(active), 'charge')} still coming"),
        _tile("Price went up", f"{len(rises):,}", "In the last 12 months" if rises else "None in the last 12 months"),
    ]


# A phone leaves out the columns marked WIDE; a line under the name says what they did
WIDE = "d-none d-sm-table-cell"


def _name_cell(item, phone=None):
    search = "/transactions?" + urlencode({"q": item.merchant})
    detail = f"{item.category} · {card_label(item.card)}"
    if item.others:
        detail += " · other charges there aren't counted"
    return html.Th([dcc.Link(merchant.display(item.merchant), href=search, className="d-block"),
                    html.Span(detail, className="mt-subtle d-block"),
                    html.Span(phone, className="mt-subtle d-block d-sm-none") if phone else None], scope="row")


def _price_cell(item, data_end):
    parts = [html.Span(fmt.money(item.amount), className="d-block")]
    if item.varies:
        parts.append(html.Span("varies; the middle of the latest", className="mt-subtle d-block"))
    elif item.rise and recent_rise(item, data_end):
        old, new, since = item.rise
        parts.append(html.Span([html.I(className="bi bi-arrow-up me-1", **HIDDEN_ICON),
                                f"from {fmt.money(old)} on {since:%b} {since.day}"],
                               className="mt-up d-block small"))
    return html.Td(parts, className="mt-num")


def active_table(items, data_end):
    if not items:
        return html.P("None found. It takes three charges from one merchant at a steady price, on a steady "
                      "rhythm, such as monthly.", className="text-secondary mb-0")
    return html.Div(html.Table([
        html.Thead(html.Tr([
            html.Th("Merchant", scope="col"), html.Th("Every", scope="col", className=WIDE),
            html.Th("Price", scope="col", className="mt-num"), html.Th("A year", scope="col", className=f"mt-num {WIDE}"),
            html.Th("Last", scope="col", className=WIDE), html.Th("Next", scope="col", className=WIDE),
        ])),
        html.Tbody([
            html.Tr([
                _name_cell(item, f"{item.cadence.lower()} · next {item.next_due:%b} {item.next_due.day}"),
                html.Td(item.cadence.lower(), className=f"mt-nowrap {WIDE}"),
                _price_cell(item, data_end),
                html.Td(fmt.money(item.yearly, cents=False), className=f"mt-num {WIDE}"),
                html.Td(_day(item.last), className=f"mt-nowrap {WIDE}"),
                html.Td(_day(item.next_due), className=f"mt-nowrap {WIDE}"),
            ])
            for item in items
        ]),
    ], className="mt-data-table"), className="mt-table-scroll")


def stopped_table(items):
    return html.Div(html.Table([
        html.Thead(html.Tr([
            html.Th("Merchant", scope="col"), html.Th("Was", scope="col", className=WIDE),
            html.Th("Price", scope="col", className="mt-num"), html.Th("Last", scope="col"),
            html.Th("Charges", scope="col", className=f"mt-num {WIDE}"),
        ])),
        html.Tbody([
            html.Tr([
                _name_cell(item, f"was {item.cadence.lower()} · {fmt.plural(len(item.charges), 'charge')}"),
                html.Td(item.cadence.lower(), className=f"mt-nowrap {WIDE}"),
                html.Td(fmt.money(item.amount), className="mt-num"),
                html.Td(_day(item.last), className="mt-nowrap"),
                html.Td(f"{len(item.charges):,}", className=f"mt-num {WIDE}"),
            ])
            for item in items
        ]),
    ], className="mt-data-table"), className="mt-table-scroll")
