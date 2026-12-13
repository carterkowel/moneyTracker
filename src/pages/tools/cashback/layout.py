import dash
from dash import html
import dash_bootstrap_components as dbc

from core import repo
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import credit_card_section, yearly_spending_section, results_display_section

dash.register_page(
    __name__,
    path="/tools/cashback",
    title="Cashback Calculator"
)


def layout(**kwargs):
    """Built on every visit, so the years and date range match the latest data."""
    dates = repo.load_transactions()["Date"]

    return html.Div([
        html.H1("Cashback calculator"),
        html.P("What a card would earn you in a year, based on your spending.", className="text-secondary mb-0"),
        html.Hr(),

        dbc.Row([
            dbc.Col(yearly_spending_section(dates), lg=5),
            dbc.Col(credit_card_section(), md=6, lg=4),
            dbc.Col(results_display_section(), md=6, lg=3),
        ], className="g-4"),
    ])
