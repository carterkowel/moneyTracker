"""
The Overview page's callbacks: every figure, the chart and both tables
follow one row of filters; clicking a month or a name lists its transactions.

Spending on trips' days in everyday categories counts as travel throughout
(core/trips.py).
"""
import pandas as pd
from dash import ALL, Input, Output, State, callback, ctx, dcc, html
from dash.exceptions import PreventUpdate

from components.chart_legend import chart_legend
from components.links import merchant_href
from components.period_filter import period_ids
from core import categorize, eating_out, fmt, merchant, repo, trips
from core.budgets import budgets, current_month
from core.overview import NEEDS, WANTS, habits, headline, load_habits, merchant_names, narrow, stack_order
from core.overview import group_table as group_rows
from core.overview import top_merchants, unfinished
from core.parsers import card_label
from core.periods import filter_period, monthly_totals
from core.plot_theme import empty_figure, is_dark, monthly_columns, series_colors
from .components import (
    budgets_panel, budgets_prompt, detail_body, eating_out_panel, group_table, habits_panel, headline_tiles, merchants_table,
    series_name,
)

PERIOD = period_ids("overview")
FILTERS = [
    (PERIOD["preset"], "value"),
    (PERIOD["year"], "value"),
    (PERIOD["dates"], "start_date"),
    (PERIOD["dates"], "end_date"),
    ("ov-card", "value"),
    ("ov-category", "value"),
]


def selection(preset, year, start, end, card, category, categories):
    """
    The transactions the filters pick, every month in the period, the date
    your data runs to, the period's transactions on the cards picked in
    every category (for the panels that compare categories), and all your
    transactions. Trips are applied to each.
    """
    df = trips.apply(repo.load_transactions(spending=True), repo.trips(), categories)
    rows, months = filter_period(df, preset, year, start, end)
    return narrow(rows, card, category), months, df["Date"].max(), narrow(rows, card), df


def chart_note(open_months, data_end):
    """What the faded columns mean, if there are any."""
    note = "Click a month to list its transactions."
    if not open_months:
        return note
    this_month = pd.Timestamp.today().to_period("M")
    if open_months == [this_month]:
        return f"{note} The faded column is {fmt.month_name(this_month)}, which isn't over yet."
    runs_to = f"{data_end:%b} {data_end.day}, {data_end.year}"
    faded = "The faded column is a month" if len(open_months) == 1 else "Faded columns are months"
    return f"{note} {faded} your data doesn't cover in full yet: it runs to {runs_to}."


def short_span(months):
    first, last = fmt.month_name(months[0], short=True), fmt.month_name(months[-1], short=True)
    return first if first == last else f"{first} – {last}"


def unjudged(group, categories):
    """Series whose changes aren't colored good or bad: needs, since more on transit or groceries isn't a bad sign."""
    if group == "Category":
        return set(categories.loc[categories["necessity"] != WANTS, "name"]) | {repo.UNCATEGORIZED}
    if group == "Necessity":
        return {NEEDS, repo.UNKNOWN_NECESSITY}
    return set()


@callback(
    Output("ov-subtitle", "children"),
    Output("ov-tiles", "children"),
    Output("ov-habits", "children"),
    Output("ov-habits", "hidden"),
    Output("ov-eating", "children"),
    Output("ov-eating", "hidden"),
    Output("ov-budgets", "children"),
    Output("ov-budgets", "hidden"),
    Output("ov-chart", "figure"),
    Output("ov-legend", "children"),
    Output("ov-chart-note", "children"),
    Output("ov-groups", "children"),
    Output("ov-merchants", "children"),
    *(Input(component_id, prop) for component_id, prop in FILTERS),
    Input("ov-group", "value"),
    Input("mt-theme", "data"),
)
def update_overview(preset, year, start, end, card, category, group, theme):
    dark = is_dark(theme)
    categories = repo.categories()
    rows, months, data_end, on_cards, everything = selection(preset, year, start, end, card, category, categories)
    if rows.empty:
        message = "No transactions match these filters."
        return message, [], [], True, [], True, [], True, empty_figure(message, dark=dark), [], "", [], []

    config = load_habits()
    h = headline(rows, months, data_end=data_end, set_aside=config["set_aside"])
    open_months = unfinished(months, data_end=data_end)
    totals = monthly_totals(rows, months, by=group)
    order = stack_order(group, totals[group].unique(), categories)
    category_colors = repo.category_colors()
    colors = series_colors(group, order, category_colors)
    names = {value: series_name(group, value) for value in order}
    pairs = habits(on_cards, months, h.month, h.average_months, config["pairs"], categories["name"])
    meals = eating_out.summary(on_cards, everything, h.month, h.average_months, categories["name"])
    limits = budgets(on_cards, months, h.month, h.average_months, data_end, categories)
    if not h.month_over:  # a month still filling up says little about habits
        pairs, meals, limits = [], None, []
    eating_panel = eating_out_panel(meals)
    if limits:
        budget_panel = budgets_panel(limits, h.month, current_month(months, h.month, data_end)[0], data_end)
    elif h.month_over and categories["budget"].isna().all():
        budget_panel = budgets_prompt()
    else:
        budget_panel = []

    reference = ("Typical month", h.typical)
    figure = monthly_columns(totals, group, order, colors, names, reference=reference, unfinished=open_months,
                             dark=dark)
    legend = chart_legend([(names[value], colors[value]) for value in order], reference)
    note = chart_note(open_months, data_end)

    subtitle = " · ".join([
        fmt.month_range(months),
        fmt.plural(rows["Card"].nunique(), "card"),
        fmt.plural(rows["id"].nunique(), "transaction"),  # a split one has a row per part
    ])
    review_count = len(repo.needs_review(categorize.auto_threshold()))
    table = group_rows(rows, months, group, h.month, h.average_months, order)
    return (
        subtitle,
        headline_tiles(h, review_count, data_end),
        habits_panel(pairs, h.month, category_colors),
        not pairs,
        eating_panel,
        not eating_panel,
        budget_panel,
        not budget_panel,
        figure,
        legend,
        note,
        group_table(table, group, h.month, colors, h, unjudged(group, categories)),
        merchants_table(top_merchants(rows), short_span(months)),
    )


@callback(
    Output("ov-detail", "is_open"),
    Output("ov-detail-title", "children"),
    Output("ov-detail-body", "children"),
    Input("ov-chart", "clickData"),
    Input({"type": "ov-drill", "kind": ALL, "value": ALL}, "n_clicks"),
    *(State(component_id, prop) for component_id, prop in FILTERS),
    State("ov-group", "value"),
    prevent_initial_call=True,
)
def open_detail(click, _clicks, preset, year, start, end, card, category, group):
    """List the transactions behind a month in the chart, or a name in a table."""
    trigger = ctx.triggered_id
    rows, months, _, _, _ = selection(preset, year, start, end, card, category, repo.categories())

    if trigger == "ov-chart":
        if not click or not click.get("points"):
            raise PreventUpdate
        month = pd.Timestamp(click["points"][0]["x"]).to_period("M")
        picked = rows[rows["Date"].dt.to_period("M") == month]
        return True, fmt.month_name(month), detail_body(picked, str(month))

    if not isinstance(trigger, dict) or not ctx.triggered[0]["value"]:
        raise PreventUpdate  # a table was redrawn, nothing was clicked
    value = trigger["value"]
    if trigger["kind"] == "merchant":
        picked = rows[merchant_names(rows) == value]
        title = merchant.display(value)
        body = detail_body(picked, value)
        body.append(html.P(dcc.Link(f"More about {title} →", href=merchant_href(value)), className="mt-1 mb-0"))
        return True, f"{title} · {short_span(months)}", body
    picked = rows[rows[group] == value]
    title = series_name(group, value)
    search = card_label(value) if group == "Card" else value
    return True, f"{title} · {short_span(months)}", detail_body(picked, search)
