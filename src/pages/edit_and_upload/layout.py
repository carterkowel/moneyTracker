import dash
from dash import html, dcc
import dash_bootstrap_components as dbc

from config.settings import DEMO_MODE
from core import repo
from .components import (
    load_card_currentness,
    load_root_table,
    upload_statements,
    editor_toggle,
    get_demo_banner
)
from . import callbacks  # noqa: F401 (registers this page's callbacks)

# Register page
dash.register_page(
    __name__,
    path="/",
    title="Edit & Upload"
)


def layout(**kwargs):
    """Built on every visit, so the page always shows the latest data."""
    df = repo.load_transactions()

    return html.Div([
        dcc.Store(id='data-updated-flag', storage_type='memory'),
        dcc.Store(id="temp-df-store", storage_type='memory'),
        dcc.Store(id="last-import-store", storage_type='memory'),
        dcc.Download(id="export-download"),

        get_demo_banner(),

        html.Div([
            html.H1("Edit & Upload", className="mb-0"),
            dbc.Button(
                [html.I(className="bi bi-download me-1"), "Export CSV"],
                id="export-csv-btn",
                color="secondary",
                outline=True,
                size="sm"
            ),
        ], className="d-flex justify-content-between align-items-center"),
        html.Hr(),

        html.Div(
            load_card_currentness(df),
            id="transaction-summary",
            className="mb-4"
        ),

        upload_statements(disabled=DEMO_MODE),

        html.Div([
            # Enabled once there is something to import
            dbc.Button(
                "Import transactions",
                id="run-updater-btn",
                color="primary",
                disabled=True
            ),
            dbc.Button(
                "Undo this import",
                id="undo-import-btn",
                color="secondary",
                outline=True,
                className="ms-2",
                style={"display": "none"}
            ),
        ]),
        html.Div(id="run-updater-output", className="mt-report"),

        html.Hr(),
        html.H4("Transactions"),

        editor_toggle(disabled=DEMO_MODE),
        html.Div(id="save-status", className="mt-2"),

        html.Div(
            load_root_table(df),
            id="root-table-container",
            className="mt-2"
        ),
    ])
