import dash_bootstrap_components as dbc
from dash import html

from components.period_filter import MANUAL, MANUAL_OPTION, period_filter

def yearly_spending_section(dates):
    """
    The spending to calculate with: your average month in a period, times 12,
    or numbers you type in.
    """
    # With no data yet, start with typing your own numbers
    default = "all" if dates.notna().any() else MANUAL
    from_data = default != MANUAL

    return html.Div([
        html.H4("Yearly spending"),
        html.P("Your average month in the period, times 12.", className="small text-secondary"),

        period_filter("cashback", dates, default=default, extra_options=[MANUAL_OPTION]),

        html.Div("Groceries ($ a year)", className="mt-label"),
        dbc.Input(id="yearly-groceries", type="number", disabled=from_data, className="mb-2"),

        html.Div("Everything else ($ a year)", className="mt-label"),
        dbc.Input(id="yearly-other", type="number", disabled=from_data, className="mb-2"),
    ])
