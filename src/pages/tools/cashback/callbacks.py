from dash import Input, Output, State, callback, html, no_update

from components.period_filter import MANUAL, period_ids
from core import repo
from core.periods import filter_period, monthly_average
from utils import load_credit_cards

CREDIT_CARDS = load_credit_cards()
PERIOD = period_ids("cashback")


def money(amount):
    return f"-${-amount:,.2f}" if amount < 0 else f"${amount:,.2f}"


def annual_spending(preset, year=None, start=None, end=None):
    """
    Yearly grocery and non-grocery spending: the average month in the
    period, times 12. Months with no spending count as $0.

    Returns:
        tuple: (groceries per year, everything else per year)
    """
    df = repo.load_transactions()
    if df.empty:
        return 0.0, 0.0

    rows, months = filter_period(df, preset, year, start, end)
    is_grocery = rows["Category"] == "Groceries"
    groceries = monthly_average(rows[is_grocery], months) * 12
    other = monthly_average(rows[~is_grocery], months) * 12
    return groceries, other

@callback(
    Output("yearly-groceries", "value"),
    Output("yearly-other", "value"),
    Output("yearly-groceries", "disabled"),
    Output("yearly-other", "disabled"),
    Output("net-value", "children"),
    Output("net-value-subtext", "children"),
    Input(PERIOD["preset"], "value"),
    Input(PERIOD["year"], "value"),
    Input(PERIOD["dates"], "start_date"),
    Input(PERIOD["dates"], "end_date"),
    Input("grocery-rate", "value"),
    Input("other-rate", "value"),
    Input("annual-cost", "value"),
    Input("yearly-groceries", "value"),
    Input("yearly-other", "value"),
)
def update_yearly_spending_and_cashback(
    preset, selected_year, start, end, grocery_rate, other_rate, annual_cost,
    current_groceries, current_other
):
    if preset == MANUAL:
        # The user types their own yearly numbers; leave what they typed alone
        groceries_annual, other_annual = current_groceries or 0, current_other or 0
        spending = (no_update, no_update)
        inputs_disabled = False
    else:
        groceries_annual, other_annual = annual_spending(preset, selected_year, start, end)
        spending = (round(groceries_annual, 2), round(other_annual, 2))
        inputs_disabled = True

    # Cashback calculation
    grocery_rate = grocery_rate or 0
    other_rate = other_rate or 0
    annual_cost = annual_cost or 0

    cashback_grocery = groceries_annual * grocery_rate / 100
    cashback_other = other_annual * other_rate / 100
    net_value = cashback_grocery + cashback_other - annual_cost

    net_value_div = html.Span(money(net_value), className="text-danger" if net_value < 0 else None)
    subtext_div = [
        html.Div(f"Cashback on groceries: {money(cashback_grocery)}"),
        html.Div(f"Cashback on everything else: {money(cashback_other)}"),
        html.Div(f"Annual fee: {money(annual_cost)}"),
    ]

    return *spending, inputs_disabled, inputs_disabled, net_value_div, subtext_div



@callback(
    Output("grocery-rate", "value"),
    Output("other-rate", "value"),
    Output("annual-cost", "value"),
    Output("grocery-rate", "disabled"),
    Output("other-rate", "disabled"),
    Output("annual-cost", "disabled"),
    Input("credit-card-dropdown", "value"),
    State("grocery-rate", "value"),
    State("other-rate", "value"),
    State("annual-cost", "value"),
)
def autofill_card_parameters(selected_card, grocery_rate, other_rate, annual_cost):
    card = next((c for c in CREDIT_CARDS if c["name"] == selected_card), None)

    if not card or card["name"] == "Custom":
        # Enable editing for custom card
        return grocery_rate, other_rate, annual_cost, False, False, False

    # Disable editing for preset cards
    return card["grocery_rate"], card["other_rate"], card["annual_cost"], True, True, True
