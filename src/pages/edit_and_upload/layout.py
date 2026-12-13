import dash
from dash import html, dcc
import dash_bootstrap_components as dbc

from config.settings import DEMO_MODE
from utils import read_root_csv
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
    df = read_root_csv()

    return html.Div([
        dcc.Store(id='csv-updated-flag', storage_type='memory'),

        get_demo_banner(),

        html.H1("Edit & Upload"),
        html.Hr(),

        upload_statements(disabled=DEMO_MODE),

        html.Div(
            load_card_currentness(df),
            id="transaction-summary",
            style={"marginTop": "1rem"}
        ),

        html.Hr(),
        html.H4("Edit Transactions"),

        dbc.Button(
            "Upload & Auto-Categorize Processed Transactions",
            id="run-updater-btn",
            color="success",
            className="mt-3",
            disabled=DEMO_MODE
        ),
        html.Div(
            id="run-updater-output",
            style={"whiteSpace": "pre-wrap", "marginTop": "1rem"}
        ),

        editor_toggle(disabled=DEMO_MODE),

        html.Div(
            load_root_table(df),
            id="root-table-container",
            style={"marginTop": "1rem"}
        ),

        dcc.Store(id="temp-df-store", storage_type='memory'),
    ])
