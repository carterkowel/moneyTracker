import dash_bootstrap_components as dbc
from dash import html

from components.period_filter import MANUAL, MANUAL_OPTION, period_filter

def budget_inputs(dates):
    """
    The monthly amounts to compare. Credit card spending is your average month
    in the chosen period, unless you enter your own numbers.
    """
    # With no data yet, start with typing your own numbers
    default = "all" if dates.notna().any() else MANUAL
    from_data = default != MANUAL

    inputs_row = dbc.Row([
        dbc.Col([
            html.H4("Needs"),
            html.Div("Credit card (average month)", className="mt-label"),
            dbc.Input(id="needs-cc", type="number", disabled=from_data, className="mb-2"),

            html.Div("Housing", className="mt-label"),
            dbc.Input(id="needs-housing", type="number", placeholder="e.g. 1400 (rent, utilities, insurance)", className="mb-2"),

            html.Div("Other", className="mt-label"),
            dbc.Input(id="needs-other", type="number", className="mb-2"),
        ], md=4),

        dbc.Col([
            html.H4("Wants"),
            html.Div("Credit card (average month)", className="mt-label"),
            dbc.Input(id="wants-cc", type="number", disabled=from_data, className="mb-2"),

            html.Div("Other", className="mt-label"),
            dbc.Input(id="wants-other", type="number", className="mb-2"),
        ], md=4),

        dbc.Col([
            html.H4("Savings"),
            html.Div("Saved each month", className="mt-label"),
            dbc.Input(id="savings-input", type="number", placeholder="e.g. 1000", className="mb-2"),
        ], md=4)
    ], className="g-4")

    return html.Div([
        period_filter("budget", dates, default=default, extra_options=[MANUAL_OPTION]),
        inputs_row,
    ])
