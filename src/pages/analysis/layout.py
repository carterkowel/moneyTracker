import dash
from dash import html, dcc

from components.period_filter import period_filter
from core import repo
from core.plot_theme import GRAPH_CONFIG
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import grouping_dropdown


dash.register_page(
    __name__,
    path="/analysis",
    title="Analysis"
)


def layout(**kwargs):
    """Built on every visit, so the years and date range match the latest data."""
    dates = repo.load_transactions()["Date"]

    return html.Div([
        html.H1("Spending analysis"),
        html.Hr(),

        html.Div([
            period_filter("analysis", dates),
            grouping_dropdown(),
        ], className="mt-filter-row"),

        dcc.Graph(id="monthly-spending-chart", config=GRAPH_CONFIG),

        dcc.Graph(id="average-monthly-spending-bar-chart", config=GRAPH_CONFIG),
    ])
