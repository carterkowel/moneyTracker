import dash
from dash import html, dcc

from core import repo
from core.plot_theme import GRAPH_CONFIG
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import budget_inputs, performance_markers

dash.register_page(
    __name__,
    path="/tools/50_30_20",
    title="50-30-20 Budgeting"
)


def layout(**kwargs):
    """Built on every visit, so the years and date range match the latest data."""
    dates = repo.load_transactions()["Date"]

    return html.Div([
        html.H1("50/30/20 budget"),
        html.P(
            "How your month compares with 50% on needs, 30% on wants and 20% saved.",
            className="text-secondary mb-0"
        ),
        html.Hr(),

        budget_inputs(dates),

        dcc.Graph(id="budget-pie-chart", config=GRAPH_CONFIG, className="mt-4"),

        performance_markers(),
    ])
