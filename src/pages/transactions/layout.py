import dash
from dash import dcc, html
import dash_bootstrap_components as dbc

from core import repo, tags
from .components import (
    REVIEW_PAGE, TAG_VIEW, details_dialog, split_dialog, tag_dialog, transactions_grid, view_options,
)
from .callbacks import merchant_link, review_section, view_rows
from . import callbacks  # noqa: F401 (registers this page's callbacks)

dash.register_page(__name__, path="/transactions", title="Transactions", order=1)

HIDDEN = {"display": "none"}


def layout(view=None, q=None, tag=None, **kwargs):
    """
    Built on every visit, so the page always shows the latest data.
    ?view=review opens the review list, ?tag=... the transactions with a
    tag, and ?q=... fills in the search box.
    """
    names = tags.names()
    by_lower = {name.lower(): name for name in names}
    if isinstance(tag, str) and tag.lower() in by_lower:
        view = TAG_VIEW + by_lower[tag.lower()]
    options = view_options(names)
    view = view if view in {v["value"] for v in options} else "all"
    search = q if isinstance(q, str) else ""
    editable = repo.writable()
    df = repo.load_transactions()

    return html.Div([
        dcc.Store(id="tx-undo-store"),             # how to undo the last change
        dcc.Store(id="review-limit", data=REVIEW_PAGE),
        dcc.Store(id="details-id"),                # the transaction in the edit dialog
        dcc.Store(id="tag-ids"),                   # the transactions in the tag dialog
        dcc.Store(id="split-id"),                  # the transaction in the split dialog
        dcc.Store(id="split-total"),               # its amount, in cents
        dcc.Store(id="split-count", data=2),       # how many part rows are showing
        dcc.Download(id="export-download"),

        html.Div([
            html.H1("Transactions", className="mb-0"),
            dbc.Button([html.I(className="bi bi-download me-1"), "Export CSV"], id="export-csv-btn",
                       color="secondary", outline=True, size="sm"),
        ], className="d-flex justify-content-between align-items-center mb-3"),

        html.Div(review_section(df, REVIEW_PAGE), id="review-panel"),

        html.Div([
            html.Span(id="tx-message", className="me-2"),
            dbc.Button("Undo", id="tx-undo", color="link", size="sm", className="p-0 align-baseline", style=HIDDEN),
        ], className="mt-status"),

        html.Div([
            html.Div(dbc.Input(id="tx-search", type="search", placeholder="Search", value=search,
                               debounce=True),
                     className="mt-search"),
            dcc.Dropdown(id="tx-view", options=options, value=view, clearable=False, className="mt-field-wide"),
            html.Div(className="flex-grow-1"),
            dcc.Dropdown(id="bulk-category", options=[*repo.category_names(), repo.UNCATEGORIZED],
                         placeholder="Category for the selected", className="mt-field-wide",
                         disabled=not editable),
            dbc.Button("Set category", id="bulk-apply", color="primary", outline=True, disabled=not editable),
            dbc.Button("Tag", id="tag-open", color="secondary", outline=True, disabled=not editable),
            dbc.Button("Split", id="split-open", color="secondary", outline=True, disabled=not editable),
            dbc.Button("Edit details", id="details-open", color="secondary", outline=True, disabled=not editable),
        ], className="mt-filter-row mt-toolbar"),
        html.Div(merchant_link(search, df), id="tx-merchant-link", className="mt-merchant-link"),

        transactions_grid(view_rows(df, view), repo.category_names(), editable, search),
        html.P("Click a category or a note to change it. Tick transactions to set a category for all of them, "
               "or to tag them. Tick one to split it across categories or edit its details.",
               className="small text-secondary mt-2") if editable else None,

        details_dialog(),
        tag_dialog(),
        split_dialog(repo.category_names()),
    ])
