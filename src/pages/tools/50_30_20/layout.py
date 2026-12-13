import dash
from dash import html, dcc
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import budget_inputs, performance_markers

dash.register_page(
    __name__,
    path="/tools/50_30_20",
    title="50-30-20 Budgeting"
)


def layout(**kwargs):
    """Built on every visit, so the year list matches the latest data."""
    return html.Div([
        html.H2("50-30-20 Budgeting Tool", className="my-4 text-center"),

        budget_inputs(),

        dcc.Graph(id="budget-pie-chart"),

        html.Hr(),

        performance_markers(),
    ])
