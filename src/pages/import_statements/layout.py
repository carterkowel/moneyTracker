import dash
from dash import dcc, html
import dash_bootstrap_components as dbc

from components.card_status import card_status
from components.demo_banner import demo_banner
from config import settings
from core import repo
from .components import drop_zone
from . import callbacks  # noqa: F401 (registers this page's callbacks)

dash.register_page(__name__, path="/import", title="Import", order=1)

HIDDEN = {"display": "none"}


def layout(**kwargs):
    """Built on every visit, so the card tiles show the latest data."""
    return html.Div([
        dcc.Store(id="import-store"),   # the files read, until they're imported or cancelled
        dcc.Store(id="import-batch"),   # the last import, for undo

        demo_banner("Importing is switched off."),
        html.H1("Import"),
        html.P("Add transactions from your statements. Anything already in your data is skipped.",
               className="text-secondary"),

        html.Div(card_status(repo.load_transactions()), id="import-card-status", className="mb-4"),

        drop_zone(disabled=settings.DEMO_MODE),
        html.Div(id="import-problems", className="mt-2"),
        html.Div(id="import-files", className="mt-3"),
        html.Div(id="import-preview"),

        html.Div([
            dbc.Button("Import", id="import-button", color="primary", disabled=True),
            dbc.Button("Cancel", id="import-cancel", color="secondary", outline=True, className="ms-2"),
        ], id="import-actions", className="mt-3", style=HIDDEN),

        html.Div([
            html.Div(id="import-result"),
            dbc.Button("Undo this import", id="import-undo", color="secondary", outline=True, size="sm",
                       style=HIDDEN),
        ], className="mt-3"),
    ])
