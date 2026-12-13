import dash_bootstrap_components as dbc
from dash import html, dcc

from utils import load_credit_cards

CREDIT_CARDS = load_credit_cards()

# Start with a real card, so the page shows a result straight away
DEFAULT_CARD = next((card["name"] for card in CREDIT_CARDS if card["name"] != "Custom"), "Custom")

def credit_card_section():
    return html.Div([
        html.H4("Credit card"),

        # Card selection dropdown
        html.Div("Card", className="mt-label"),
        dcc.Dropdown(
            id="credit-card-dropdown",
            options=[{"label": card["name"], "value": card["name"]} for card in CREDIT_CARDS],
            value=DEFAULT_CARD,
            clearable=False,
            className="mb-3"
        ),

        # Grocery cashback rate
        html.Div("Cashback on groceries (%)", className="mt-label"),
        dbc.Input(id="grocery-rate", type="number", placeholder="e.g. 1.5", className="mb-2"),

        # Other cashback rate
        html.Div("Cashback on everything else (%)", className="mt-label"),
        dbc.Input(id="other-rate", type="number", placeholder="e.g. 0.5", className="mb-2"),

        # Annual card cost
        html.Div("Annual fee ($)", className="mt-label"),
        dbc.Input(id="annual-cost", type="number", placeholder="e.g. 120", className="mb-2"),
    ])
