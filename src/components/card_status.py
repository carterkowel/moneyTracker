from dash import html
import dash_bootstrap_components as dbc
import pandas as pd

from core.parsers import card_label
from core.plot_theme import CARD_ORDER

UP_TO_DATE_DAYS = 7


def card_status(df):
    """One small tile per credit card in your data: how long since its latest transaction."""
    if df is None or df.empty:
        return html.P("No transactions yet. Upload a statement to get started.", className="text-secondary mb-0")

    latest = df.groupby("Card")["Date"].max()
    cards = [c for c in CARD_ORDER if c in latest.index] + sorted(c for c in latest.index if c not in CARD_ORDER)
    today = pd.Timestamp.today().normalize()

    tiles = []
    for card in cards:
        days = (today - latest[card]).days
        if days <= UP_TO_DATE_DAYS:
            status = html.Div([html.I(className="bi bi-check-circle me-1"), "Up to date"], className="text-success")
        else:
            status = html.Div([html.I(className="bi bi-clock-history me-1"), f"{days} days since the last one"],
                              className="text-danger")

        tiles.append(dbc.Card(
            dbc.CardBody([
                html.Div(card_label(card), className="fw-semibold"),
                status,
                html.Div(f"Latest transaction {latest[card]:%b %d, %Y}", className="small text-secondary"),
            ]),
            className="mt-card-status"
        ))

    return html.Div(tiles, className="mt-card-row")
