from dash import Input, Output, callback, html, no_update
import plotly.express as px

from components.period_filter import MANUAL, period_ids
from core import repo
from core.periods import filter_period, monthly_average
from core.plot_theme import BUDGET_COLORS, SURFACE, empty_figure

PERIOD = period_ids("budget")
TARGETS = {"Needs": 50, "Wants": 30, "Savings": 20}


# Populate Monthly Average for Needs/Wants
@callback(
    Output("needs-cc", "value"),
    Output("wants-cc", "value"),
    Output("needs-cc", "disabled"),
    Output("wants-cc", "disabled"),
    Input(PERIOD["preset"], "value"),
    Input(PERIOD["year"], "value"),
    Input(PERIOD["dates"], "start_date"),
    Input(PERIOD["dates"], "end_date"),
)
def populate_monthly_avg_needs_wants(preset, selected_year, start, end):
    """
    Average monthly credit card spending on needs and wants over the period.
    Months with no spending count as $0.
    """
    if preset == MANUAL:
        # The user types their own numbers, starting from the ones shown
        return no_update, no_update, False, False

    df = repo.load_transactions()
    if df.empty:
        return 0, 0, True, True

    rows, months = filter_period(df, preset, selected_year, start, end)
    averages = monthly_average(rows, months, by="Necessity")
    needs_avg = float(averages.get("Needs", 0.0))
    wants_avg = float(averages.get("Wants", 0.0))
    return round(needs_avg, 2), round(wants_avg, 2), True, True


def performance(label, percent):
    """How one part compares with its target, in words."""
    target = TARGETS[label]
    diff = percent - target

    if abs(diff) < 0.05:
        where, tone = f"On the {target}% target", ""
    else:
        where = f"{abs(diff):.1f} points {'above' if diff > 0 else 'below'} the {target}% target"
        if label == "Needs":
            tone = ""  # neither good nor bad on its own
        else:
            good = diff < 0 if label == "Wants" else diff > 0
            tone = "text-success" if good else "text-danger"

    return html.Div([
        html.Div(label, className="fw-semibold"),
        html.Div(f"{percent:.1f}% of the total", className="fs-4"),
        html.Div(where, className=f"small {tone}".strip()),
    ], className="text-center")


# Update Budget Pie Chart & Performance
@callback(
    Output("budget-pie-chart", "figure"),
    Output("needs-performance", "children"),
    Output("wants-performance", "children"),
    Output("savings-performance", "children"),
    Input("needs-cc", "value"),
    Input("needs-housing", "value"),
    Input("needs-other", "value"),
    Input("wants-cc", "value"),
    Input("wants-other", "value"),
    Input("savings-input", "value")
)
def update_budget_chart(needs_cc, needs_housing, needs_other, wants_cc, wants_other, savings_val):
    totals = {
        "Needs": sum(v or 0 for v in [needs_cc, needs_housing, needs_other]),
        "Wants": sum(v or 0 for v in [wants_cc, wants_other]),
        "Savings": savings_val or 0,
    }
    total = sum(totals.values())
    if total <= 0:
        return empty_figure("Enter your monthly amounts to see how they split."), "", "", ""

    # Parts with nothing in them are left out of the chart (the text below still covers them)
    shown = {label: amount for label, amount in totals.items() if amount > 0}
    fig = px.pie(
        names=list(shown),
        values=list(shown.values()),
        color=list(shown),
        color_discrete_map=BUDGET_COLORS,
        hole=0.4,
        title="Your month, split three ways"
    )
    fig.update_traces(
        sort=False,
        hovertemplate="%{label}: $%{value:,.2f} a month (%{percent})<extra></extra>",
        marker_line_color=SURFACE,
        marker_line_width=2,
    )

    actual = {label: amount / total * 100 for label, amount in totals.items()}
    return fig, *(performance(label, actual[label]) for label in TARGETS)
