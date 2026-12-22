import dash
from dash import dcc, html

from components.demo_banner import demo_tips
from components.page_tabs import OVERVIEW, page_tabs
from components.period_filter import period_filter, recent_preset
from core import repo
from core.overview import stack_order
from core.plot_theme import GRAPH_CONFIG
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import detail_dialog, filter_controls

dash.register_page(__name__, path="/", title="Overview", order=0, redirect_from=["/analysis"])


def layout(**kwargs):
    """Built on every visit, so the filters offer the latest years, cards and categories."""
    df = repo.load_transactions()
    if df.empty:
        return html.Div([
            html.H1("Overview"),
            html.P(["No transactions yet. ", dcc.Link("Import a statement", href="/import"), " to get started."],
                    id="ov-empty", className="text-secondary"),
        ])

    preset = recent_preset(df["Date"])
    cards = stack_order("Card", df["Card"].dropna().unique(), repo.categories())

    return html.Div([
        page_tabs(OVERVIEW, "/", "Overview"),
        html.Div([
            html.H1("Overview", className="mb-0"),
            html.P(id="ov-subtitle", className="text-secondary mb-0"),
        ], className="mb-3"),
        demo_tips(),

        html.Div([
            period_filter("overview", df["Date"], default=preset),
            *filter_controls(cards, [*repo.category_names(), repo.UNCATEGORIZED]),
        ], className="mt-filter-row"),

        html.Section(id="ov-tiles", className="mt-tiles", **{"aria-label": "Summary"}),
        html.Section(id="ov-habits", className="mt-panel mt-habits", hidden=True),
        html.Div([
            html.Section(id="ov-eating", className="mt-panel mt-narrow", hidden=True),
            html.Section(id="ov-budgets", className="mt-panel mt-wide", hidden=True),
        ], className="mt-columns"),

        html.Section([
            html.Div([
                html.H2("Monthly spending", className="mt-panel-title"),
                html.Span(id="ov-chart-note", className="mt-subtle"),
            ], className="mt-panel-head"),
            html.Div(id="ov-legend"),
            dcc.Graph(id="ov-chart", config=GRAPH_CONFIG),
        ], className="mt-panel"),

        html.Div([
            html.Section(id="ov-groups", className="mt-panel mt-wide"),
            html.Section(id="ov-merchants", className="mt-panel mt-narrow"),
        ], className="mt-columns"),

        detail_dialog(),
    ])
