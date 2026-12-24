"""Month in review: saving the note you leave for next month."""
import pandas as pd
from dash import Input, Output, State, callback
from dash.exceptions import PreventUpdate

from core import repo, review


@callback(
    Output("review-note-status", "children"),
    Input("review-note-save", "n_clicks"),
    State("review-note", "value"),
    State("review-note-month", "data"),
    prevent_initial_call=True,
)
def save_note(n_clicks, text, month):
    if not n_clicks:
        raise PreventUpdate
    try:
        month = pd.Period(month, freq="M")
    except (TypeError, ValueError):
        raise PreventUpdate from None
    if month is pd.NaT:
        raise PreventUpdate
    text = (text or "").strip()[:review.NOTE_MAX]
    try:
        repo.set_setting(review.note_key(month), text or None)
    except PermissionError as e:
        return str(e)
    return "Saved." if text else "Note cleared."
