"""
The budget page: card spending from your data, the split of your take-home
pay against 50/30/20, the month-by-month trend, and remembering what you
typed in this browser.
"""
import pandas as pd
from dash import Input, Output, callback, ctx, no_update

from components.chart_legend import chart_legend
from components.period_filter import MANUAL, period_ids
from core import repo
from core.overview import unfinished
from core.periods import filter_period, monthly_average, monthly_totals
from core.plot_theme import BUDGET_COLORS, empty_figure, is_dark, monthly_columns
from .components import REMEMBERED, split_result

PERIOD = period_ids("budget")
PERIOD_INPUTS = [
    Input(PERIOD["preset"], "value"),
    Input(PERIOD["year"], "value"),
    Input(PERIOD["dates"], "start_date"),
    Input(PERIOD["dates"], "end_date"),
]


def _number(value):
    return float(value) if value not in (None, "") else 0.0


def split(income, needs, wants, savings):
    """
    How the month splits. Savings is what's left of your pay unless you
    entered it. Without your pay, the parts are compared with their own total.

    Returns:
        dict: needs, wants, savings, base (what the shares are of), of_pay
        (whether base is your pay) and savings_left; None when there's nothing to compare.
    """
    income = _number(income) if income not in (None, "") else None
    needs, wants = _number(needs), _number(wants)
    saved = None if savings in (None, "") else _number(savings)

    if income:
        left = saved is None
        savings = income - needs - wants if left else saved
        return {"needs": needs, "wants": wants, "savings": savings, "base": income,
                "of_pay": True, "savings_left": left}
    total = needs + wants + (saved or 0.0)
    if saved is None or total <= 0:
        return None
    return {"needs": needs, "wants": wants, "savings": saved, "base": total,
            "of_pay": False, "savings_left": False}


@callback(
    Output("needs-cc", "value"),
    Output("wants-cc", "value"),
    Output("needs-cc", "disabled"),
    Output("wants-cc", "disabled"),
    *PERIOD_INPUTS,
)
def card_spending(preset, year, start, end):
    """Average monthly card spending on needs and wants. Months with no spending count as $0."""
    if preset == MANUAL:
        # The user types their own numbers, starting from the ones shown
        return no_update, no_update, False, False

    df = repo.load_transactions(spending=True)
    if df.empty:
        return 0, 0, True, True

    rows, months = filter_period(df, preset, year, start, end)
    averages = monthly_average(rows, months, by="Necessity")
    return (round(float(averages.get("Needs", 0.0)), 2), round(float(averages.get("Wants", 0.0)), 2),
            True, True)


@callback(
    *(Output(component_id, "value") for component_id in REMEMBERED),
    Output("budget-saved", "data"),
    Input("budget-saved", "data"),
    *(Input(component_id, "value") for component_id in REMEMBERED),
)
def remember(saved, *values):
    """Fill in what you typed last time; save what you type now. Kept in this browser only."""
    if ctx.triggered_id in (None, "budget-saved"):
        saved = saved if isinstance(saved, dict) else {}
        return (*(saved.get(component_id) for component_id in REMEMBERED), no_update)
    return (*(no_update for _ in REMEMBERED), dict(zip(REMEMBERED, values)))


@callback(
    Output("budget-result", "children"),
    Input("budget-income", "value"),
    Input("needs-cc", "value"),
    Input("needs-housing", "value"),
    Input("needs-other", "value"),
    Input("wants-cc", "value"),
    Input("wants-other", "value"),
    Input("savings-input", "value"),
)
def show_split(income, needs_cc, housing, needs_other, wants_cc, wants_other, savings):
    needs = _number(needs_cc) + _number(housing) + _number(needs_other)
    wants = _number(wants_cc) + _number(wants_other)
    return split_result(split(income, needs, wants, savings))


@callback(
    Output("budget-trend", "figure"),
    Output("budget-legend", "children"),
    *PERIOD_INPUTS,
    Input("budget-income", "value"),
    Input("needs-housing", "value"),
    Input("needs-other", "value"),
    Input("wants-other", "value"),
    Input("mt-theme", "data"),
)
def show_trend(preset, year, start, end, income, housing, needs_other, wants_other, theme):
    """Needs and wants per month, stacked, against your take-home pay."""
    dark = is_dark(theme)
    if preset == MANUAL:
        return empty_figure("The month-by-month view uses your card data. Pick a period to see it.", dark=dark), []
    df = repo.load_transactions(spending=True)
    if df.empty:
        return empty_figure("No transactions yet. Add a statement on the Import page.", dark=dark), []
    rows, months = filter_period(df, preset, year, start, end)
    if len(months) == 0:
        return empty_figure("No transactions in this period.", dark=dark), []

    fixed = {"Needs": _number(housing) + _number(needs_other), "Wants": _number(wants_other)}
    parts = []
    for part, extra in fixed.items():
        spent = monthly_totals(rows[rows["Necessity"] == part], months)
        parts.append(spent.assign(Part=part, Amount=spent["Amount"] + extra))
    totals = pd.concat(parts, ignore_index=True)

    reference = ("Take-home pay", _number(income)) if _number(income) > 0 else None
    figure = monthly_columns(totals, "Part", list(fixed), BUDGET_COLORS, reference=reference,
                             unfinished=unfinished(months, data_end=df["Date"].max()), height=320, dark=dark)
    return figure, chart_legend([(part, BUDGET_COLORS[part]) for part in fixed], reference)
