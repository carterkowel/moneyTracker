import dash
from dash import dcc, html

from components.page_tabs import CARDS, page_tabs
from components.period_filter import period_filter, recent_preset
from core import repo
from core.cards import catalog as card_catalog
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import custom_panel, earn_panel, footnote, ranking_panel, spending_panel

dash.register_page(
    __name__,
    path="/tools/cards",
    title="Card comparison",
    redirect_from=["/tools/cashback"],
)


def layout(**kwargs):
    """Built on every visit, so the period offers the latest years."""
    dates = repo.load_transactions()["Date"]
    catalog = card_catalog.load()
    has_data = dates.notna().any()

    return html.Div([
        dcc.Store(id="cards-actual"),  # your spending for the period, month by month
        dcc.Store(id="cards-custom", storage_type="local"),  # cards you added, kept in this browser
        page_tabs(CARDS, "/tools/cards", "Card comparison"),
        html.Div([
            html.H1("Card comparison", className="mb-0"),
            html.P("What each card would earn on your spending, after its fee. Change an amount to try a what-if.",
                   className="text-secondary mb-0"),
        ], className="mb-3"),

        # Without data there's no period to pick; you type amounts instead
        html.Div(period_filter("cards", dates, default=recent_preset(dates) if has_data else "all"),
                 className="mt-filter-row", style=None if has_data else {"display": "none"}),

        html.Div([spending_panel(catalog), ranking_panel()], className="mt-columns"),
        earn_panel(),
        custom_panel(catalog),
        footnote(catalog),
    ])
