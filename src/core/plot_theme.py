"""
The chart look: a Plotly template registered as the default, and fixed colors
for categories, needs/wants and cards, so a series keeps its color however
the data is filtered.
"""
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from core.db import CATEGORY_PALETTE

FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
TEXT = "#1F2328"
MUTED = "#5F6670"
GRID = "#ECEAE4"
AXIS = "#D9D6CE"
SURFACE = "#FFFFFF"
NEUTRAL = "#9A9A9A"  # Uncategorized, kept outside the palette
MAX_BAR_PX = 24  # columns stay thin however few months are shown
TYPICAL_PLOT_PX = 1000  # about how wide a full-width chart's plot area is

# The palette in its fixed order. Neighbours were checked for colour-blind contrast,
# so series take consecutive slots and are never cycled.
PALETTE = list(CATEGORY_PALETTE.values())

# Needs and wants are two steps of the navy accent, so they never look like a
# category (blue is Transit, red Restaurants). Checked as a light-to-dark
# ramp; the dark gray for "not sorted" stays distinct from the light step.
NEEDS_COLOR = "#1F3A5F"
WANTS_COLOR = "#7F9CC2"
NOT_SORTED_COLOR = "#6E6E6E"
NECESSITY_COLORS = {"Needs": NEEDS_COLOR, "Wants": WANTS_COLOR, "Unknown": NOT_SORTED_COLOR}
NECESSITY_ORDER = ["Needs", "Wants", "Unknown"]
BUDGET_COLORS = {"Needs": NEEDS_COLOR, "Wants": WANTS_COLOR, "Savings": CATEGORY_PALETTE["Travel"]}

# Reference lines (averages, take-home pay) and good or bad changes
REFERENCE = MUTED
GOOD = "#2D6A35"
BAD = "#A1362A"
CARD_ORDER = ["bmo_cashback", "scotia_momentum", "scotia_scene", "demo_everyday", "demo_grocery"]

GRAPH_CONFIG = {"displaylogo": False, "displayModeBar": False}  # for dcc.Graph(config=...)


def register():
    """Register the 'ledger' template and make it the default for every chart."""
    template = go.layout.Template(pio.templates["plotly_white"])
    template.layout.update(
        font=dict(family=FONT, size=12, color=TEXT),
        title=dict(font=dict(size=15, color=TEXT), x=0, xanchor="left", xref="paper"),
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        colorway=PALETTE,
        margin=dict(l=64, r=24, t=56, b=48),
        xaxis=dict(
            showgrid=False, showline=True, linecolor=AXIS, ticks="outside", tickcolor=AXIS, ticklen=4,
            zeroline=False, tickfont=dict(color=MUTED), title=dict(font=dict(color=MUTED)),
            showspikes=True, spikemode="across", spikethickness=1, spikecolor=AXIS, spikedash="solid",
        ),
        yaxis=dict(
            showgrid=True, gridcolor=GRID, showline=False, zeroline=True, zerolinecolor=AXIS,
            tickfont=dict(color=MUTED), title=dict(font=dict(color=MUTED)),
        ),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT), title=dict(font=dict(color=MUTED))),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=AXIS, font=dict(family=FONT, color=TEXT, size=12)),
        bargap=0.3,
    )
    template.data.scatter = [go.Scatter(line=dict(width=2), marker=dict(size=8))]
    template.data.bar = [go.Bar(marker=dict(line=dict(width=0)))]
    pio.templates["ledger"] = template
    pio.templates.default = "ledger"


def bar_gap(slots):
    """The gap between columns that keeps them about MAX_BAR_PX wide, but never under 30% of a slot."""
    return max(0.3, 1 - MAX_BAR_PX * slots / TYPICAL_PLOT_PX)


def monthly_columns(totals, by, order, colors, names=None, reference=None, unfinished=(), height=340):
    """
    Spending per month as stacked columns, one series per value of `by`,
    with a dashed reference line if given (an average, or take-home pay).

    Hovering a month lists every series in it, its total and the reference.
    A month with nothing in a series draws nothing there and isn't listed.
    The legend is left to the page (components.chart_legend), so it can wrap
    on a narrow screen without squeezing the chart.

    Args:
        totals (pd.DataFrame): From periods.monthly_totals(..., by=by): Month, `by` and Amount.
        by (str): The column the series come from.
        order (list): The series, bottom of the stack first.
        colors (dict): Series -> color.
        names (dict): Series -> the name to show, where it differs.
        reference (tuple): (label, amount) for the dashed line.
        unfinished: Months that aren't complete (pd.Period or timestamps), drawn lighter.
        height (int): In pixels.
    """
    names = names or {}
    months = sorted(totals["Month"].unique())
    lighter = {pd.Period(month, freq="M") for month in unfinished}
    opacity = [0.45 if pd.Period(month, freq="M") in lighter else 1.0 for month in months]

    fig = go.Figure()
    for value in order:
        series = totals[totals[by] == value].groupby("Month")["Amount"].sum().reindex(months, fill_value=0.0)
        fig.add_bar(
            x=months,
            y=[amount if amount != 0 else None for amount in series],
            name=names.get(value, value),
            customdata=[value] * len(months),
            marker=dict(color=colors[value], opacity=opacity, line=dict(color=SURFACE, width=2)),
            hovertemplate="<b>%{y:$,.0f}</b>  %{fullData.name}<extra></extra>",
        )

    # The month's total, for the hover list only
    total = totals.groupby("Month")["Amount"].sum().reindex(months, fill_value=0.0)
    fig.add_scatter(
        x=months, y=total, name="Total", mode="markers", showlegend=False,
        marker=dict(size=1, color="rgba(0,0,0,0)"),
        hovertemplate="<b>%{y:$,.0f}</b>  Total<extra></extra>",
    )

    if reference is not None:
        label, amount = reference
        fig.add_hline(y=amount, layer="above", line=dict(color=REFERENCE, width=1.5, dash="6px,4px"))
        fig.add_scatter(
            x=months, y=[amount] * len(months), name=label, mode="markers", showlegend=False,
            marker=dict(size=1, color="rgba(0,0,0,0)"),
            hovertemplate="<b>%{y:$,.0f}</b>  %{fullData.name}<extra></extra>",
        )

    fig.update_layout(
        height=height,
        barmode="relative",  # refunds larger than the month's spending go below zero
        barcornerradius=4,
        bargap=bar_gap(len(months)),
        hovermode="x unified",
        margin=dict(l=56, r=16, t=16, b=40),
        showlegend=False,
        xaxis=dict(showspikes=False, hoverformat="%B %Y", dtick="M1" if len(months) <= 18 else None),
        yaxis=dict(tickprefix="$", tickformat=",.0f", rangemode="tozero"),
    )
    return fig


def empty_figure(message, height=320):
    """A chart with no data that shows a short message instead."""
    fig = go.Figure()
    fig.update_layout(
        height=height,
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        annotations=[dict(
            text=message, x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font=dict(color=MUTED, size=14),
        )],
    )
    return fig


def series_order(by, values, category_names):
    """
    The order to stack and list series in: categories in their configured
    order, then needs before wants, cards in a fixed order. Anything unknown
    goes after, alphabetically; Uncategorized and Unknown go last.
    """
    if by == "Category":
        preferred = list(category_names) + ["Uncategorized"]
    elif by == "Necessity":
        preferred = NECESSITY_ORDER
    else:
        preferred = CARD_ORDER
    values = list(dict.fromkeys(values))
    known = [v for v in preferred if v in values]
    others = sorted(v for v in values if v not in preferred)
    last = [v for v in ("Uncategorized", "Unknown") if v in known]
    return [v for v in known if v not in last] + others + last


def series_colors(by, values, category_colors):
    """
    A color for each series. Categories use their own color, needs/wants and
    cards take fixed palette slots, so a color always means the same thing.

    Args:
        by (str): 'Category', 'Necessity' or 'Card'.
        values: The series names in the chart.
        category_colors (dict): Category name -> color, from repo.category_colors().
    """
    if by == "Category":
        colors = dict(category_colors, Uncategorized=NEUTRAL)
    elif by == "Necessity":
        colors = dict(NECESSITY_COLORS)
    else:
        cards = CARD_ORDER + sorted(v for v in set(values) if v not in CARD_ORDER)
        slots = PALETTE[2:]  # consecutive slots from blue on; an extra card beyond them is gray
        colors = {card: slots[i] for i, card in enumerate(cards) if i < len(slots)}
    return {v: colors.get(v, NEUTRAL) for v in values}
