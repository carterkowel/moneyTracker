import dash
from dash import dcc, html
import dash_bootstrap_components as dbc

from components.demo_banner import demo_banner
from config import settings
from core import repo
from .components import REVIEW_PAGE, VIEWS, details_dialog, transactions_grid
from .callbacks import review_section, view_rows
from . import callbacks  # noqa: F401 (registers this page's callbacks)

dash.register_page(__name__, path="/transactions", title="Transactions", order=1)

HIDDEN = {"display": "none"}


def layout(view=None, q=None, **kwargs):
    """
    Built on every visit, so the page always shows the latest data.
    ?view=review opens the review list; ?q=... fills in the search box.
    """
    view = view if view in {v["value"] for v in VIEWS} else "all"
    search = q if isinstance(q, str) else ""
    editable = not settings.DEMO_MODE
    df = repo.load_transactions()

    return html.Div([
        dcc.Store(id="tx-undo-store"),             # how to undo the last change
        dcc.Store(id="review-limit", data=REVIEW_PAGE),
        dcc.Store(id="details-id"),                # the transaction in the edit dialog
        dcc.Download(id="export-download"),

        demo_banner("Editing is switched off."),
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
            dcc.Dropdown(id="tx-view", options=VIEWS, value=view, clearable=False, className="mt-field-wide"),
            html.Div(className="flex-grow-1"),
            dcc.Dropdown(id="bulk-category", options=[*repo.category_names(), repo.UNCATEGORIZED],
                         placeholder="Category for the selected", className="mt-field-wide",
                         disabled=not editable),
            dbc.Button("Set category", id="bulk-apply", color="primary", outline=True, disabled=not editable),
            dbc.Button("Edit details", id="details-open", color="secondary", outline=True, disabled=not editable),
        ], className="mt-filter-row mt-toolbar"),

        transactions_grid(view_rows(df, view), repo.category_names(), editable, search),
        html.P("Click a category or a note to change it. Tick transactions to set a category for all of them.",
               className="small text-secondary mt-2") if editable else None,

        details_dialog(),
    ])
