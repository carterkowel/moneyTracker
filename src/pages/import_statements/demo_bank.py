"""
Demo Bank on the Import page, in demo mode: pick a card and a statement,
then download it to drop on the page, or send it straight to the preview.
"""
import base64
import datetime as dt

from dash import Input, Output, State, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate
import dash_bootstrap_components as dbc
import pandas as pd

from config import settings
from core import importer, merchant, repo
from core.demo import bank, generator


def _today():
    return dt.date.today()


def _date(day):
    return f"{day:%b} {day.day}"


def period_label(period):
    label = f"{_date(period.start)} to {_date(period.end)}, {period.end.year}"
    return f"{label} (open, to {_date(period.through)})" if period.is_open else label


def _rows(card, period):
    """The statement's purchases and refunds: what an import would add."""
    return [t for t in bank.statement_rows(card, period) if t.kind != "payment"]


def panel():
    """The Demo Bank panel, or None outside the demo (or without a sandbox to import into)."""
    if not settings.DEMO_MODE or not repo.writable():
        return None
    periods = bank.statement_periods(_today())
    # The oldest statement the demo data doesn't have yet, so they can be imported in order
    waiting = [p for p in periods if p.through > bank.starting_data_end(_today())]
    default = waiting[-1] if waiting else periods[0]
    return html.Section([
        html.Div([
            html.H2("Demo Bank", className="mt-panel-title"),
            html.Span("a made-up bank, for trying the import", className="mt-subtle"),
        ], className="mt-panel-head"),
        html.P("No statement handy? Download one and drop it below, or send it straight to the preview.",
               className="text-secondary small mb-2"),
        html.Div([
            html.Div([
                html.Label("Card", htmlFor="demo-bank-card", className="form-label small mb-1"),
                dcc.Dropdown(id="demo-bank-card", clearable=False, value=generator.EVERYDAY,
                             options=[{"label": name, "value": card} for card, name in generator.CARDS.items()]),
            ], className="mt-field mt-field-wide"),
            html.Div([
                html.Label("Statement", htmlFor="demo-bank-period", className="form-label small mb-1"),
                dcc.Dropdown(id="demo-bank-period", clearable=False, value=default.key,
                             options=[{"label": period_label(p), "value": p.key} for p in periods]),
            ], className="mt-field mt-field-wide mt-demo-period"),
        ], className="mt-filter-row"),
        html.P(id="demo-bank-summary", className="small mb-2"),
        html.Div([
            dbc.Button("Download CSV", id="demo-bank-download-button", color="primary", outline=True, size="sm"),
            dbc.Button("Send to the preview", id="demo-bank-import", color="primary", size="sm"),
        ], className="mt-actions"),
        dcc.Download(id="demo-bank-download"),
    ], className="mt-panel mt-demo-bank", **{"aria-label": "Demo Bank"})


def _chosen(card, key):
    period = bank.find_period(key, _today())
    if card not in generator.CARDS or period is None:
        raise PreventUpdate
    return card, period


@callback(
    Output("demo-bank-summary", "children"),
    Input("demo-bank-card", "value"),
    Input("demo-bank-period", "value"),
    Input("import-card-status", "children"),  # changes after an import or undo
)
def summarize(card, key, _):
    if not settings.DEMO_MODE:
        raise PreventUpdate
    card, period = _chosen(card, key)
    rows = _rows(card, period)
    if not rows:
        return "No transactions on this statement yet."

    df = repo.load_transactions()
    known = set(df["Merchant"].dropna())
    on_card = df[(df["Card"] == card) & df["Date"].between(pd.Timestamp(period.start), pd.Timestamp(period.through))]
    new_places = len({merchant.name(t.description) for t in rows} - known)
    purchases = sum(t.amount for t in rows if t.amount > 0)

    if on_card.empty:
        status = "Not imported yet."
    elif len(on_card) >= len(rows):
        status = "Already in your data: importing it again skips every transaction."
    else:
        status = "Partly in your data: the transactions already there are skipped."
    places = f", {new_places} place{'s' if new_places != 1 else ''} you haven't been before" if new_places else ""
    return [f"{len(rows)} transactions, ${purchases:,.2f} in purchases{places}. ", html.Strong(status)]


@callback(
    Output("demo-bank-download", "data"),
    Input("demo-bank-download-button", "n_clicks"),
    State("demo-bank-card", "value"),
    State("demo-bank-period", "value"),
    prevent_initial_call=True,
)
def download(n_clicks, card, key):
    if not settings.DEMO_MODE or not n_clicks:
        raise PreventUpdate
    card, period = _chosen(card, key)
    return dcc.send_bytes(bank.statement_csv(card, period), bank.file_name(card, period), type="text/csv")


@callback(
    Output("import-store", "data", allow_duplicate=True),
    Output("import-problems", "children", allow_duplicate=True),
    Input("demo-bank-import", "n_clicks"),
    State("demo-bank-card", "value"),
    State("demo-bank-period", "value"),
    prevent_initial_call=True,
)
def send_to_preview(n_clicks, card, key):
    """The same as downloading the statement and dropping it on the page."""
    if not settings.DEMO_MODE or not repo.writable() or not n_clicks:
        raise PreventUpdate
    card, period = _chosen(card, key)
    content = "data:text/csv;base64," + base64.b64encode(bank.statement_csv(card, period)).decode("ascii")
    uploads, problems = importer.read_uploads([content], [bank.file_name(card, period)])
    if problems or not uploads:
        return no_update, dbc.Alert(problems or ["Couldn't read the statement."], color="warning", className="py-2")
    return importer.prepare(importer.to_store(uploads)), None
