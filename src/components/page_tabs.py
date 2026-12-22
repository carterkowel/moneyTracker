"""
Links that read as tabs, for two views of one page: the Overview's dashboard
and its month in review, and the card comparison and the cards you use.
Each view is its own page; the one you're on is marked, and isn't a link.
"""
from dash import dcc, html

OVERVIEW = [("Dashboard", "/"), ("Month in review", "/review")]
CARDS = [("Compare cards", "/tools/cards"), ("Your cards in use", "/tools/cards/yours")]


def page_tabs(tabs, current, label):
    """
    Args:
        tabs (list): (text, path) for each view.
        current (str): The path of the view shown.
        label (str): What the tabs are, for screen readers.
    """
    items = [
        html.Span(text, className="mt-page-tab active", **{"aria-current": "page"}) if path == current
        else dcc.Link(text, href=path, className="mt-page-tab")
        for text, path in tabs
    ]
    return html.Nav(items, className="mt-page-tabs", **{"aria-label": label})
