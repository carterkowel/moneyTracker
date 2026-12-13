import plotly.express as px
from dash import Input, Output, callback

from components.period_filter import period_ids
from core import repo
from core.parsers import card_label
from core.periods import filter_period, monthly_totals
from core.plot_theme import empty_figure, series_colors, series_order
from .components import GROUPINGS

PERIOD = period_ids("analysis")
GROUP_LABELS = {option["value"]: option["label"] for option in GROUPINGS}


@callback(
    Output("monthly-spending-chart", "figure"),
    Output("average-monthly-spending-bar-chart", "figure"),
    Input(PERIOD["preset"], "value"),
    Input(PERIOD["year"], "value"),
    Input(PERIOD["dates"], "start_date"),
    Input(PERIOD["dates"], "end_date"),
    Input("grouping-dropdown", "value"),
)
def update_spending_charts(preset, year, start, end, grouping):
    df = repo.load_transactions()
    if df.empty:
        empty = empty_figure("No transactions yet. Upload a statement on the Edit & Upload page.")
        return empty, empty

    rows, months = filter_period(df, preset, year, start, end)
    if rows.empty:
        empty = empty_figure("No transactions in this period.")
        return empty, empty

    # Monthly totals, with $0 for months a group had no spending
    totals = monthly_totals(rows, months, by=grouping)

    # Every series keeps its color and place however the data is filtered
    order = series_order(grouping, totals[grouping], repo.category_names())
    colors = series_colors(grouping, order, repo.category_colors())
    if grouping == "Card":
        names = {card: card_label(card) for card in order}
        totals[grouping] = totals[grouping].map(names)
        order = [names[card] for card in order]
        colors = {names[card]: color for card, color in colors.items()}

    label = GROUP_LABELS.get(grouping, grouping)

    # Line chart
    line_fig = px.line(
        totals,
        x="Month",
        y="Amount",
        color=grouping,
        markers=True,
        category_orders={grouping: order},
        color_discrete_map=colors,
        labels={grouping: label},
        title=f"Monthly spending by {label.lower()}"
    )
    line_fig.update_traces(hovertemplate="%{fullData.name}: $%{y:,.2f}<extra></extra>")
    line_fig.update_layout(
        hovermode="x unified",
        xaxis_title=None,
        xaxis_hoverformat="%B %Y",
        yaxis_title=None,
        yaxis_tickprefix="$",
        yaxis_tickformat=",.0f",
    )

    # Average per month: every month in the range counts, including $0 months
    averages = totals.groupby(grouping)["Amount"].mean().reset_index().sort_values("Amount", ascending=False)
    bar_fig = px.bar(
        averages,
        x=grouping,
        y="Amount",
        color=grouping,
        category_orders={grouping: averages[grouping].tolist()},
        color_discrete_map=colors,
        labels={grouping: label},
        title=f"Average per month by {label.lower()}"
    )
    bar_fig.update_traces(hovertemplate="%{x}: $%{y:,.2f} a month<extra></extra>")
    bar_fig.update_layout(
        showlegend=False,  # the bars are labeled on the axis
        hovermode="closest",
        xaxis_title=None,
        xaxis_showspikes=False,
        yaxis_title=None,
        yaxis_tickprefix="$",
        yaxis_tickformat=",.0f",
    )

    return line_fig, bar_fig
