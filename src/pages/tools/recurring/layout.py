import dash
from dash import dcc, html

from config import settings
from core import recurring, repo
from .components import active_table, stopped_table, tiles

dash.register_page(__name__, path="/tools/recurring", title="Recurring charges")


def layout(**kwargs):
    """Built on every visit, from the latest data."""
    df = repo.load_transactions()
    if df.empty:
        return html.Div([
            html.H1("Recurring charges"),
            html.P(["No transactions yet. ", dcc.Link("Import a statement", href="/import"), " to get started."],
                   className="text-secondary"),
        ])

    data_end = df["Date"].max()
    found = recurring.find(df, data_end)
    active = [r for r in found if r.active]
    stopped = [r for r in found if not r.active]
    return html.Div([
        html.H1("Recurring charges"),
        html.P(f"Subscriptions and bills that come back on a schedule, found in your transactions, which run to "
               f"{data_end:%b} {data_end.day}, {data_end.year}.", className="text-secondary"),
        html.Section(tiles(active, data_end), className="mt-tiles", **{"aria-label": "Summary"}),
        html.Section([
            html.H2("Still coming", className="mt-panel-title"),
            active_table(active, data_end),
        ], className="mt-panel"),
        html.Section([
            html.H2("Stopped", className="mt-panel-title"),
            html.P("No charge since the last one was due, in the past year.", className="mt-subtle"),
            stopped_table(stopped),
        ], className="mt-panel") if stopped else None,
        html.P(["Found from the dates and amounts: three or more charges from one merchant, on a steady rhythm, "
                "at a steady price apart from a price change or two."]
               + ([] if settings.DEMO_MODE else [" If one merchant shows up under two names, merge them in ",
                                                 dcc.Link("Settings", href="/settings"), "."]),
               className="mt-footnote"),
    ])
