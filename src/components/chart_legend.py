"""A chart's legend, drawn in the page above the chart so it wraps on narrow screens."""
from dash import html

from core.fmt import money
from core.plot_theme import paint

HIDDEN = {"aria-hidden": "true"}


def chart_legend(series, reference=None):
    """
    Args:
        series (list): (name, color) for each series, in the chart's order.
        reference (tuple): (label, amount) for the chart's dashed line, listed last.
    """
    items = [html.Li([html.Span(className="mt-key", style={"background": paint(color)}, **HIDDEN), name])
             for name, color in series]
    if reference is not None:
        label, amount = reference
        items.append(html.Li([html.Span(className="mt-key-line", **HIDDEN),
                              f"{label} {money(amount, cents=False)}"]))
    return html.Ul(items, className="mt-legend", **{"aria-label": "Legend"})
