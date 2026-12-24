"""Help: how to use the app, on one page. What it says is in components.py."""
import dash
from dash import Input, Output, callback, html
import dash_bootstrap_components as dbc

from config import settings
from .components import check_keys, checks, lead, steps, tips

dash.register_page(__name__, path="/help", title="Help", order=10)


def layout(**kwargs):
    demo = settings.DEMO_MODE
    items = checks(demo)
    return html.Div([
        html.H1("How to use moneyTracker", className="mb-0"),
        html.P(lead(demo), className="text-secondary mb-3"),

        html.Section([
            html.H2("Once or twice a month", id="help-routine", className="mb-3"),
            html.Ol([
                html.Li([pic, html.Div([html.H3(f"{n}. {title}"), html.Ul([html.Li(point) for point in points])],
                                       className="mt-help-step")])
                for n, (title, pic, points) in enumerate(steps(demo), 1)
            ], className="mt-help-steps"),
            html.P("The drawings use made-up numbers.", className="mt-footnote text-secondary mb-4"),
        ], **{"aria-labelledby": "help-routine"}),

        html.Section([
            html.H2("Things to check", id="help-check-title"),
            html.P("The newer parts of the app, with what to look for in each. Tick them off as you go: this browser "
                   "remembers.", className="text-secondary small mb-0"),
            dbc.Checklist(
                id="help-checks", options=[{"label": html.Span(text), "value": key} for key, text in items], value=[],
                persistence=True, persistence_type="local", class_name="mt-help-checks",
                label_checked_class_name="mt-help-done",
            ),
            html.P(f"0 of {len(items)} checked", id="help-tally", className="small text-secondary mb-0",
                   **{"aria-live": "polite"}),
        ], className="mt-panel", **{"aria-labelledby": "help-check-title"}),

        html.Section([
            html.H2("Good to know", id="help-tips-title", className="mb-3"),
            html.Div([html.P([html.B(title, className="mt-help-tip"), *text]) for title, text in tips(demo)],
                     className="mt-help-tips"),
        ], className="mt-panel", **{"aria-labelledby": "help-tips-title"}),
    ])


@callback(Output("help-tally", "children"), Input("help-checks", "value"))
def tally(ticked):
    """How many are ticked, of the ones this version of the page has."""
    keys = check_keys(settings.DEMO_MODE)
    return f"{len(set(ticked or []) & set(keys))} of {len(keys)} checked"
