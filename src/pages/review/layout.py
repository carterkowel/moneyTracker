import dash
import pandas as pd
from dash import dcc, html

from components.page_tabs import OVERVIEW, page_tabs
from core import repo, review, trips
from core.overview import habits, load_habits
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import (compare_panel, everyday_tile, header, look_panel, note_panel, score_tile, streak_tile,
                         subtitle)

dash.register_page(__name__, path="/review", title="Month in review")


def _empty(message):
    return html.Div([page_tabs(OVERVIEW, "/review", "Overview"), html.H1("Month in review"),
                     html.P(message, id="review-empty", className="text-secondary")])


def layout(month=None, **kwargs):
    """
    Built on every visit. ?month=YYYY-MM picks the month; without one, or for
    a month that isn't over, it's the latest month that is.
    """
    raw = repo.load_transactions()
    if raw.empty:
        return _empty(["No transactions yet. ", dcc.Link("Import a statement", href="/import"), " to get started."])
    available = review.months(raw["Date"])
    if not len(available):
        return _empty("Your first month isn't over yet. Its review shows here once your data reaches its last week.")

    m = review.pick(month, available)
    categories = repo.categories()
    config = load_habits()
    spend = trips.apply(repo.load_transactions(spending=True), repo.trips(), categories)
    before = review.basis(m, available[0])  # the months the typical month comes from
    months = pd.period_range(m - len(before), m, freq="M")  # those and the month itself
    window = spend[spend["Date"].dt.to_period("M").isin(months)]
    daily = review.everyday(window, config["set_aside"])
    lines, total = review.compare(daily, m, before, categories, config["pairs"])
    aside = window.drop(daily.index)
    aside_month = float(aside.loc[aside["Date"].dt.to_period("M") == m, "Amount"].sum())
    set_aside = sorted(set(aside["Category"]))
    pairs = habits(window, months, m, before, config["pairs"], categories["name"])
    score = repo.month_score(m.start_time.date())
    look = review.worth_a_look(raw, m, note=repo.get_setting(review.note_key(m), ""), set_aside=config["set_aside"])

    return html.Div([
        page_tabs(OVERVIEW, "/review", "Overview"),
        header(m, available, subtitle(m, review.card_reach(raw, m), set_aside)),
        html.Section([
            score_tile(score),
            everyday_tile(total, aside_month, set_aside, review.trips_in(repo.trips(), m)),
            streak_tile(score, m),
        ], className="mt-tiles", **{"aria-label": "Summary"}),
        html.Div([
            html.Section(compare_panel(lines, total, m, repo.category_colors(), pairs), className="mt-panel mt-wide"),
            html.Section(look_panel(look), className="mt-panel mt-narrow"),
        ], className="mt-columns"),
        note_panel(m + 1, repo.get_setting(review.note_key(m + 1), ""), repo.writable()),
    ])
