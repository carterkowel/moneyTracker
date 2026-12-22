"""The parts of the What-if planner."""
import dash_bootstrap_components as dbc
from dash import dcc, html

from core import fmt
from core.plot_theme import paint

SUBSCRIPTIONS_COLOR = "#7B4F9D"  # the palette's purple, as on the Recreation/entertainment category
HIDDEN_ICON = {"aria-hidden": "true"}


def _range(component_id, top, value):
    return dcc.Input(id=component_id, type="range", min=0, max=top, step=1, value=min(value, top),
                     className="form-range")


def _change(title, control_id, control, value_id, *notes):
    return html.Div([
        html.Div([html.Label(title, htmlFor=control_id, className="mt-strong"),
                  html.Span(id=value_id, className="mt-whatif-value")], className="mt-whatif-head"),
        control,
        *(html.Div(note, className="mt-subtle") for note in notes),
    ], className="mt-whatif-change")


def changes_panel(b):
    """The controls: eat out less, swap rides for transit, cancel subscriptions."""
    items = []
    if b.eating is not None and b.eating.count >= 1:
        visits = round(b.eating.count)
        items.append(_change(
            "Eat out fewer times a month", "whatif-meals", _range("whatif-meals", visits, min(2, visits)),
            "whatif-meals-value",
            f"You eat out about {fmt.plural(visits, 'time')} a month, at {fmt.money(b.eating.each, cents=False)} a "
            "visit."))
    else:
        items.append(dcc.Input(id="whatif-meals", type="hidden", value=0))
        items.append(html.Span(id="whatif-meals-value", hidden=True))
    if b.rides is not None and b.rides.count >= 1:
        rides = round(b.rides.count)
        items.append(_change(
            "Take transit instead of a ride", "whatif-rides", _range("whatif-rides", rides, min(2, rides)),
            "whatif-rides-value",
            f"You take about {fmt.plural(rides, 'ride')} a month, at {fmt.money(b.rides.each, cents=False)} each. "
            f"A transit fare is {fmt.money(b.fare)}."))
    else:
        items.append(dcc.Input(id="whatif-rides", type="hidden", value=0))
        items.append(html.Span(id="whatif-rides-value", hidden=True))

    if b.subscriptions:
        options = [{"label": html.Span([s["name"], html.Span(f" {fmt.money(s['monthly'])} a month",
                                                              className="mt-subtle")]), "value": s["id"]}
                   for s in b.subscriptions]
        subs = html.Fieldset([
            html.Legend("Cancel subscriptions", className="mt-strong mt-legend-plain"),
            dcc.Checklist(id="whatif-subs", options=options, value=[], className="mt-whatif-subs",
                          inputClassName="form-check-input me-2", labelClassName="d-block"),
            html.Div([html.Span("From your recurring charges. "), html.Span(id="whatif-subs-value")],
                     className="mt-subtle"),
        ], className="mt-whatif-change")
    else:
        subs = html.Div([dcc.Checklist(id="whatif-subs", options=[], value=[]),
                         html.Span(id="whatif-subs-value", hidden=True),
                         html.P("No subscriptions still coming in your recurring charges.",
                                className="mt-subtle mb-0")], className="mt-whatif-change")
    items.append(subs)

    goal = html.Div([
        html.Div("Put it toward", className="mt-strong mb-1"),
        html.Div([
            html.Div([html.Label("Goal", htmlFor="whatif-goal-name", className="mt-label"),
                      dbc.Input(id="whatif-goal-name", type="text", placeholder="A trip", maxLength=60,
                                persistence=True, persistence_type="local")], className="mt-field-wide"),
            html.Div([html.Label("Cost ($)", htmlFor="whatif-goal", className="mt-label"),
                      dbc.Input(id="whatif-goal", type="number", min=0, step=50, placeholder="3000",
                                persistence=True, persistence_type="local")], className="mt-field"),
        ], className="mt-filter-row mb-0"),
    ], className="mt-whatif-change")
    items.append(goal)
    return html.Section([html.H2("Changes to try", className="mt-panel-title"), *items],
                        className="mt-panel mt-wide")


def _bar(parts):
    shown = [(name, amount, color) for name, amount, color in parts if amount > 0]
    if not shown:
        return html.Div(className="mt-whatif-bar mt-whatif-bar-empty", **HIDDEN_ICON)
    label = ", ".join(f"{name} {fmt.money(amount, cents=False)}" for name, amount, _ in shown)
    return html.Div([html.Span(style={"flexGrow": round(amount, 2), "background": paint(color)})
                     for _, amount, color in shown], className="mt-split mt-whatif-bar", role="img",
                    **{"aria-label": label})


def result_panel(p, b, colors, score_now, score_new, goal_name):
    """What the changes add up to."""
    parts = [("Eating out less", p.eating, colors.get(b.eating.category) if b.eating else None),
             ("Rides swapped for transit", p.rides, colors.get(b.rides.category) if b.rides else None),
             ("Subscriptions cancelled", p.subscriptions, SUBSCRIPTIONS_COLOR)]
    parts = [(name, amount, color or "#6E6E6E") for name, amount, color in parts]
    lines = [html.Li([html.Span(className="mt-swatch", style={"background": paint(color)}, **HIDDEN_ICON),
                      html.Span(name), html.Span(f"{fmt.money(amount, cents=False)} a year", className="mt-num")])
             for name, amount, color in parts]

    habits = []
    if score_now is not None and score_new is not None:
        habits.append(html.Li([html.Span("Eating-out score, typical month"),
                               html.Span(f"{score_now} → {score_new}", className="mt-num")]))
    if p.share_now is not None and p.share_new is not None:
        habits.append(html.Li([html.Span("Rides, as a share of getting around"),
                               html.Span(f"{fmt.percent(p.share_now)} → {fmt.percent(p.share_new)}",
                                         className="mt-num")]))

    name = (goal_name or "").strip() or "Your goal"
    if p.goal_months is None:
        goal = "Pick a change and a cost to see how long it would take." if p.total <= 0 else \
            "Add a cost to see how long it would take."
    else:
        goal = f"{name}: about {fmt.plural(p.goal_months, 'month')} of these savings."
    return [
        html.H2("What it adds up to", className="mt-panel-title"),
        html.Div([html.Span("You'd keep", className="mt-tile-label d-block"),
                  html.Span([fmt.money(p.total, cents=False), html.Span(" a year", className="mt-of")],
                            className="mt-tile-value d-block"),
                  html.Span(f"About {fmt.money(p.monthly, cents=False)} a month", className="mt-subtle")],
                 className="mb-3"),
        _bar(parts),
        html.Ul(lines, className="mt-whatif-lines"),
        html.Ul(habits, className="mt-whatif-lines") if habits else None,
        html.P(goal, className="mb-0 mt-2", role="status"),
    ]
