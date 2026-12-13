"""
In demo mode, a strip above every page: the data is simulated and the visitor
has a copy of their own, with a way to start over. Also the Overview's
"try this" card, which a visitor can close.
"""
from dash import Input, Output, callback, clientside_callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate
import dash_bootstrap_components as dbc

from config import settings
from core import repo


def demo_banner():
    """The demo strip, or None outside demo mode."""
    if not settings.DEMO_MODE:
        return None
    if not repo.writable():
        return html.Div(
            html.Span([html.Strong("Demo with simulated data. "),
                       "To import statements and make changes, allow cookies for this site and reload."]),
            className="mt-demo-banner", role="note",
        )
    return html.Div([
        dcc.Store(id="demo-reset-done"),
        html.Span([html.Strong("Demo with simulated data. "),
                   "This copy is yours: import, edit and change settings, nobody else sees it. "
                   "It's cleared a day after you started."]),
        dcc.ConfirmDialogProvider(
            dbc.Button("Start over", color="secondary", outline=True, size="sm", id="demo-reset-button"),
            id="demo-reset",
            message="Start the demo over? Your imports and changes go, and the demo data comes back as it was.",
        ),
    ], className="mt-demo-banner", role="note")


@callback(
    Output("demo-reset-done", "data"),
    Input("demo-reset", "submit_n_clicks"),
    prevent_initial_call=True,
)
def start_over(n_clicks):
    from core.demo import sandbox
    if not settings.DEMO_MODE or not n_clicks or not sandbox.reset():
        raise PreventUpdate
    return n_clicks


# Load the Overview afresh once the data is back as it was
clientside_callback(
    "function(done) { if (done) { window.location.assign('/'); return true; } return false; }",
    Output("demo-reset-button", "disabled"),
    Input("demo-reset-done", "data"),
    prevent_initial_call=True,
)


def demo_tips():
    """On the Overview in demo mode: what to try first. Closing it is remembered in the browser."""
    if not settings.DEMO_MODE or not repo.writable():
        return None
    steps = [
        [dcc.Link("Import", href="/import"), ": get a statement from Demo Bank, the demo's made-up bank, and import "
         "it. The preview shows the category it picks for each transaction, and why."],
        [dcc.Link("Transactions", href="/transactions?view=review"), ": check the ones it wasn't sure about. "
         "Every category you set teaches it."],
        ["Back here, the latest month has filled in. Then try the ",
         dcc.Link("card comparison", href="/tools/cards"), " or the ", dcc.Link("budget", href="/tools/50_30_20"), "."],
    ]
    return html.Div([
        dcc.Store(id="demo-tips-closed", storage_type="local"),
        dbc.Alert([
            html.H2("Try this", className="h6 mb-2"),
            html.Ol([html.Li(step) for step in steps], className="mb-0 ps-3"),
        ], id="demo-tips", dismissable=True, is_open=False, color="light", className="mt-demo-tips"),
    ])


@callback(
    Output("demo-tips", "is_open"),
    Output("demo-tips-closed", "data"),
    Input("demo-tips-closed", "data"),
    Input("demo-tips", "is_open"),
)
def show_tips(closed, is_open):
    if ctx.triggered_id == "demo-tips":
        if is_open:
            raise PreventUpdate
        return False, True
    return not closed, no_update
