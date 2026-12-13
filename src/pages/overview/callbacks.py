"""
The Overview page's callbacks: every figure, the chart and both tables
follow one row of filters; clicking a month or a name lists its transactions.
"""
import pandas as pd
from dash import ALL, Input, Output, State, callback, ctx
from dash.exceptions import PreventUpdate

from components.chart_legend import chart_legend
from components.period_filter import period_ids
from core import categorize, fmt, merchant, repo
from core.overview import group_table as group_rows
from core.overview import headline, merchant_names, narrow, stack_order, top_merchants, unfinished
from core.parsers import card_label
from core.periods import filter_period, monthly_totals
from core.plot_theme import empty_figure, monthly_columns, series_colors
from .components import detail_body, group_table, headline_tiles, merchants_table, series_name

PERIOD = period_ids("overview")
FILTERS = [
    (PERIOD["preset"], "value"),
    (PERIOD["year"], "value"),
    (PERIOD["dates"], "start_date"),
    (PERIOD["dates"], "end_date"),
    ("ov-card", "value"),
    ("ov-category", "value"),
]


def selection(preset, year, start, end, card, category):
    """The transactions the filters pick, every month in the period, and the date your data runs to."""
    df = repo.load_transactions()
    rows, months = filter_period(df, preset, year, start, end)
    return narrow(rows, card, category), months, df["Date"].max()


def chart_note(open_months, data_end):
    """What the lighter columns mean, if there are any."""
    note = "Click a month to list its transactions."
    if not open_months:
        return note
    this_month = pd.Timestamp.today().to_period("M")
    if open_months == [this_month]:
        return f"{note} The lighter column is {fmt.month_name(this_month)}, which isn't over yet."
    runs_to = f"{data_end:%b} {data_end.day}, {data_end.year}"
    lighter = "The lighter column is a month" if len(open_months) == 1 else "Lighter columns are months"
    return f"{note} {lighter} your data doesn't cover in full yet: it runs to {runs_to}."


def short_span(months):
    first, last = fmt.month_name(months[0], short=True), fmt.month_name(months[-1], short=True)
    return first if first == last else f"{first} – {last}"


@callback(
    Output("ov-subtitle", "children"),
    Output("ov-tiles", "children"),
    Output("ov-chart", "figure"),
    Output("ov-legend", "children"),
    Output("ov-chart-note", "children"),
    Output("ov-groups", "children"),
    Output("ov-merchants", "children"),
    *(Input(component_id, prop) for component_id, prop in FILTERS),
    Input("ov-group", "value"),
)
def update_overview(preset, year, start, end, card, category, group):
    rows, months, data_end = selection(preset, year, start, end, card, category)
    if rows.empty:
        message = "No transactions match these filters."
        return message, [], empty_figure(message), [], "", [], []

    h = headline(rows, months, data_end=data_end)
    open_months = unfinished(months, data_end=data_end)
    totals = monthly_totals(rows, months, by=group)
    order = stack_order(group, totals[group].unique(), repo.categories())
    colors = series_colors(group, order, repo.category_colors())
    names = {value: series_name(group, value) for value in order}

    reference = ("Average", h.average)
    figure = monthly_columns(totals, group, order, colors, names, reference=reference, unfinished=open_months)
    legend = chart_legend([(names[value], colors[value]) for value in order], reference)
    note = chart_note(open_months, data_end)

    subtitle = " · ".join([
        fmt.month_range(months),
        fmt.plural(rows["Card"].nunique(), "card"),
        fmt.plural(len(rows), "transaction"),
    ])
    review_count = len(repo.needs_review(categorize.auto_threshold()))
    table = group_rows(rows, months, group, h.month, h.average_months, order)
    return (
        subtitle,
        headline_tiles(h, review_count, data_end),
        figure,
        legend,
        note,
        group_table(table, group, h.month, colors, h),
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
    rows, months, _ = selection(preset, year, start, end, card, category)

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
        title, search = merchant.display(value), value
    else:
        picked = rows[rows[group] == value]
        title = series_name(group, value)
        search = card_label(value) if group == "Card" else value
    return True, f"{title} · {short_span(months)}", detail_body(picked, search)
