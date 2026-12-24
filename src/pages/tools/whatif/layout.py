"""
What-if planner: small changes to a typical month, priced from your own
spending (core/whatif.py). Nothing here changes your data.
"""
import dash
from dash import Input, Output, State, callback, dcc, html
from dash.exceptions import PreventUpdate

from core import fmt, repo, score, trips, whatif
from .components import changes_panel, result_panel

dash.register_page(__name__, path="/tools/whatif", title="What-if planner")


def _number(value):
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def layout(**kwargs):
    """Built on every visit, from the latest data."""
    raw = repo.load_transactions()
    head = [html.H1("What if", className="mb-0"),
            html.P("Small changes to a typical month, priced from your past year. Travel and trips are set aside.",
                   className="text-secondary mb-3")]
    if raw.empty:
        return html.Div([*head, html.P(["No transactions yet. ", dcc.Link("Import a statement", href="/import"),
                                        " to get started."], className="text-secondary")])
    categories = repo.categories()
    spend = trips.apply(repo.load_transactions(spending=True), repo.trips(), categories)
    b = whatif.basis(spend, raw, categories)
    if b is None:
        return html.Div([*head, html.P("Your first month isn't over yet. The planner works from complete months.",
                                       className="text-secondary")])
    return html.Div([
        *head,
        dcc.Store(id="whatif-basis", data=b.to_dict()),
        html.Div([changes_panel(b), html.Section(id="whatif-result", className="mt-panel mt-narrow")],
                 className="mt-columns"),
        html.P(f"Visits, ride costs and subscriptions come from your typical month: the middle of your complete "
               f"months, {fmt.month_name(b.months[0], short=True)} to {fmt.month_name(b.months[-1], short=True)}, "
               "with trips left out. Nothing here changes your data.", className="mt-footnote"),
    ])


@callback(
    Output("whatif-result", "children"),
    Output("whatif-meals-value", "children"),
    Output("whatif-rides-value", "children"),
    Output("whatif-subs-value", "children"),
    Input("whatif-meals", "value"),
    Input("whatif-rides", "value"),
    Input("whatif-subs", "value"),
    Input("whatif-goal", "value"),
    Input("whatif-goal-name", "value"),
    State("whatif-basis", "data"),
)
def update(meals, rides, cancelled, goal, goal_name, data):
    if not data:
        raise PreventUpdate
    b = whatif.Basis.from_dict(data)
    meals, rides = int(_number(meals)), int(_number(rides))
    p = whatif.plan(b, meals, rides, cancelled or [], _number(goal))

    score_now = score_new = None
    if b.eating is not None:
        config = score.load_config()
        target = repo.get_setting(score.TARGET_SETTING) or b.eating.total
        if target and target > 0:
            score_now = score.score(p.eating_now, target, config)
            score_new = score.score(p.eating_new, target, config)

    def label(n, word, saved):
        return "No change" if n == 0 else f"{n} {word} · {fmt.money(saved, cents=False)} a year"

    return (
        result_panel(p, b, repo.category_colors(), score_now, score_new, goal_name),
        label(meals, "fewer", p.eating),
        label(rides, "a month", p.rides),
        f"{fmt.money(p.subscriptions, cents=False)} a year.",
    )
