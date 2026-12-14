"""The parts of the budget page."""
import dash_bootstrap_components as dbc
from dash import dcc, html

from components.period_filter import MANUAL, MANUAL_OPTION, period_filter, recent_preset
from core import fmt
from core.plot_theme import BUDGET_COLORS, GRAPH_CONFIG, paint

TARGETS = {"Needs": 50, "Wants": 30, "Savings": 20}

# Typed amounts the browser remembers between visits (card spending comes from your data)
REMEMBERED = ["budget-income", "needs-housing", "needs-other", "wants-other", "savings-input"]


def _amount(component_id, label, placeholder=None, disabled=False, help_text=None):
    return html.Div([
        dbc.Label(label, html_for=component_id, className="mt-label"),
        dbc.Input(id=component_id, type="number", min=0, step="any", placeholder=placeholder, disabled=disabled),
        html.Div(help_text, className="mt-subtle mt-1") if help_text else None,
    ], className="mb-2")


def budget_inputs(dates):
    """
    The monthly amounts. Card spending is your average month in the chosen
    period, unless you choose to enter your own numbers.
    """
    default = recent_preset(dates) if dates.notna().any() else MANUAL
    from_data = default != MANUAL

    columns = dbc.Row([
        dbc.Col([
            html.H2("Take-home pay", className="mt-panel-title"),
            _amount("budget-income", "Per month, after tax", "e.g. 5000"),
        ], md=6, lg=3),
        dbc.Col([
            html.H2("Needs", className="mt-panel-title"),
            _amount("needs-cc", "Card spending, average month", disabled=from_data),
            _amount("needs-housing", "Housing", "e.g. 1400", help_text="Rent or mortgage, utilities, insurance"),
            _amount("needs-other", "Other needs"),
        ], md=6, lg=3),
        dbc.Col([
            html.H2("Wants", className="mt-panel-title"),
            _amount("wants-cc", "Card spending, average month", disabled=from_data),
            _amount("wants-other", "Other wants"),
        ], md=6, lg=3),
        dbc.Col([
            html.H2("Savings", className="mt-panel-title"),
            _amount("savings-input", "Saved per month", "What's left of your pay",
                    help_text="Leave blank to count whatever is left of your pay."),
        ], md=6, lg=3),
    ], className="g-4")

    return html.Div([
        html.Div(period_filter("budget", dates, default=default, extra_options=[MANUAL_OPTION]),
                 className="mt-filter-row"),
        html.Div(columns, className="mt-panel"),
    ])


def _meter(name, amount, share, base_label):
    """One bucket: a bar for its share of the whole, with a tick at its target."""
    target = TARGETS[name]
    percent = share * 100
    diff = percent - target

    if amount < 0:
        where, tone = f"Spending is {fmt.money(-amount, cents=False)} more than your pay", "mt-bad"
    elif abs(diff) < 0.5:
        where, tone = f"On the {target}% target", ""
    else:
        where = f"{abs(diff):.0f} points {'over' if diff > 0 else 'under'} the {target}% target"
        tone = "" if name == "Needs" else ("mt-good" if (diff < 0) == (name == "Wants") else "mt-bad")

    fill = min(max(percent, 0), 100)
    return html.Div([
        html.Div(name, className="mt-meter-name"),
        html.Div([
            html.Div(className="mt-meter-fill", style={"width": f"{fill:.1f}%", "background": paint(BUDGET_COLORS[name])}),
            html.Div(className="mt-meter-target", style={"left": f"{target}%"}),
        ], className="mt-meter-track", role="img",
            **{"aria-label": f"{name}: {percent:.0f}% of {base_label}, target {target}%"}),
        html.Div([
            html.Span(fmt.money(amount, cents=False), className="mt-meter-value"),
            html.Span(f" · {percent:.0f}%", className="mt-subtle"),
        ], className="mt-meter-figure"),
        html.Div(where, className=f"mt-meter-note {tone}".strip()),
    ], className="mt-meter")


def split_result(split):
    """
    The three buckets against their targets.

    Args:
        split (dict): From callbacks.split: needs, wants, savings, base, of_pay (whether
            base is your take-home pay) and savings_left (whether savings is what's left
            of it); None with nothing to show.
    """
    if split is None:
        return html.P("Enter your take-home pay to see how it splits.", className="text-secondary mb-0")

    base = fmt.money(split["base"], cents=False)
    if split["of_pay"]:
        intro = f"Out of {base} a month in take-home pay"
        intro += ", savings is what's left after needs and wants." if split["savings_left"] else "."
        base_label = "take-home pay"
    else:
        intro = (f"Out of {base} a month in needs, wants and savings together. "
                 "Add your take-home pay to compare with that instead.")
        base_label = "the total"
    meters = [_meter(name, split[name.lower()], split[name.lower()] / split["base"], base_label)
              for name in TARGETS]
    return [
        html.P(intro, className="mt-subtle"),
        html.Div(meters, className="mt-meters"),
        html.P("The tick on each bar marks its target.", className="mt-subtle mb-0 mt-2"),
    ]


def trend_section():
    return html.Section([
        html.Div([
            html.H2("Month by month", className="mt-panel-title"),
            html.Span("Card spending plus the amounts you typed for housing and other costs",
                      className="mt-subtle"),
        ], className="mt-panel-head"),
        html.Div(id="budget-legend"),
        dcc.Graph(id="budget-trend", config=GRAPH_CONFIG),
    ], className="mt-panel")
