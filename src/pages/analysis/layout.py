
import dash
import pandas as pd
from dash import html, dcc


from utils import read_root_csv
from . import callbacks  # noqa: F401 (registers this page's callbacks)
from .components import date_filter_section, grouping_dropdown_row


dash.register_page(
    __name__,
    path="/analysis",
    title="Analysis"
)


def layout(**kwargs):
    """Built on every visit, so the year list and date range match the latest data."""
    df = read_root_csv()
    year_options, min_date, max_date = [], None, None

    if "Date" in df.columns:
        dates = pd.to_datetime(df["Date"], errors="coerce").dropna()
        if not dates.empty:
            year_options = sorted((int(y) for y in dates.dt.year.unique()), reverse=True)
            min_date, max_date = dates.min(), dates.max()

    return html.Div([
        html.H1("Spending Analysis"),
        html.Hr(),

        date_filter_section(year_options=year_options, min_date=min_date, max_date=max_date),

        grouping_dropdown_row(),

        # Line Chart
        dcc.Graph(id="monthly-spending-chart"),

        # Bar Chart
        dcc.Graph(id="average-monthly-spending-bar-chart")
    ])
