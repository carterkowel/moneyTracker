"""
The chart look: a Plotly template registered as the default, and fixed colors
for categories, needs/wants and cards, so a series keeps its color however
the data is filtered.
"""
import plotly.graph_objects as go
import plotly.io as pio

from core.db import CATEGORY_PALETTE

FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
TEXT = "#1F2328"
MUTED = "#5F6670"
GRID = "#ECEAE4"
AXIS = "#D9D6CE"
SURFACE = "#FFFFFF"
NEUTRAL = "#9A9A9A"  # Uncategorized and Unknown, kept outside the palette

# The palette in its fixed order. Neighbours were checked for colour-blind contrast,
# so series take consecutive slots and are never cycled.
PALETTE = list(CATEGORY_PALETTE.values())

NECESSITY_COLORS = {"Needs": PALETTE[2], "Wants": PALETTE[3], "Unknown": NEUTRAL}
NECESSITY_ORDER = ["Needs", "Wants", "Unknown"]
BUDGET_COLORS = {"Needs": PALETTE[2], "Wants": PALETTE[3], "Savings": PALETTE[4]}  # three neighbouring slots
CARD_ORDER = ["bmo_cashback", "scotia_momentum", "scotia_scene", "demo_card"]

GRAPH_CONFIG = {"displaylogo": False}  # for dcc.Graph(config=...)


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
