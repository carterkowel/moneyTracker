import dash
from dash import dcc, html

from core import repo
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import budget_inputs, trend_section

dash.register_page(
    __name__,
    path="/tools/50_30_20",
    title="Budget"
)


def layout(**kwargs):
    """Built on every visit, so the years and date range match the latest data."""
    dates = repo.load_transactions()["Date"]

    return html.Div([
        dcc.Store(id="budget-saved", storage_type="local"),  # what you typed, kept in this browser
        html.H1("Budget"),
        html.P("How your take-home pay splits against 50% on needs, 30% on wants and 20% saved.",
               className="text-secondary"),

        budget_inputs(dates),

        html.Section([
            html.H2("Your split", className="mt-panel-title"),
            html.Div(id="budget-result"),
        ], className="mt-panel"),

        trend_section(),
    ])
