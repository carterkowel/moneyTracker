"""
The date-range control shared by the Overview, the cashback calculator and the
budget tool: all data, the last 12 full months, one year, or a custom range.
The matching logic is core.periods.filter_period.

Each page's control has ids like {"type": "period-preset", "page": "overview"};
use period_ids(page) to refer to them in callbacks. One pattern-matching
callback below shows the year or date inputs for every page.
"""
import pandas as pd
from dash import MATCH, Input, Output, callback, dcc, html

PRESETS = [
    {"label": "All data", "value": "all"},
    {"label": "Last 12 months", "value": "last12"},
    {"label": "By year", "value": "by_year"},
    {"label": "Custom range", "value": "custom"},
]

# The tools also let you type your own numbers instead of using your data
MANUAL = "manual"
MANUAL_OPTION = {"label": "Enter my own numbers", "value": MANUAL}

HIDDEN = {"display": "none"}
SHOWN = {"display": "block"}


def recent_preset(dates):
    """The last 12 full months, unless the data stops before them; then all of it."""
    year_ago = (pd.Timestamp.today().to_period("M") - 12).start_time
    return "last12" if (dates >= year_ago).any() else "all"


def period_ids(page):
    """The ids of a page's period control."""
    return {
        "preset": {"type": "period-preset", "page": page},
        "year": {"type": "period-year", "page": page},
        "dates": {"type": "period-dates", "page": page},
        "year_box": {"type": "period-year-box", "page": page},
        "dates_box": {"type": "period-dates-box", "page": page},
    }


def period_filter(page, dates, default="all", extra_options=()):
    """
    The period control for one page.

    Args:
        page (str): A short name for the page, unique per page.
        dates (pd.Series): The transaction dates, to offer years and bound the date range.
        default (str): The preset selected at first.
        extra_options (list[dict]): More choices for the preset dropdown, such as
            entering your own numbers. Selecting one hides the year and date inputs.
    """
    ids = period_ids(page)
    dates = dates.dropna()
    years = sorted({int(y) for y in dates.dt.year}, reverse=True)
    first = dates.min().date() if len(dates) else None
    last = dates.max().date() if len(dates) else None

    return html.Div([
        html.Div([
            html.Div("Period", className="mt-label"),
            dcc.Dropdown(id=ids["preset"], options=PRESETS + list(extra_options), value=default, clearable=False),
        ], className="mt-field mt-field-wide"),

        html.Div([
            html.Div("Year", className="mt-label"),
            dcc.Dropdown(
                id=ids["year"],
                options=[{"label": str(y), "value": y} for y in years],
                value=years[0] if years else None,  # newest first
                clearable=False,
            ),
        ], id=ids["year_box"], className="mt-field", style=SHOWN if default == "by_year" else HIDDEN),

        html.Div([
            html.Div("From and to", className="mt-label"),
            dcc.DatePickerRange(
                id=ids["dates"],
                start_date=first,
                end_date=last,
                display_format="YYYY-MM-DD",
            ),
        ], id=ids["dates_box"], className="mt-field", style=SHOWN if default == "custom" else HIDDEN),
    ], className="mt-period-filter")


@callback(
    Output({"type": "period-year-box", "page": MATCH}, "style"),
    Output({"type": "period-dates-box", "page": MATCH}, "style"),
    Input({"type": "period-preset", "page": MATCH}, "value"),
)
def show_period_inputs(preset):
    return (SHOWN if preset == "by_year" else HIDDEN), (SHOWN if preset == "custom" else HIDDEN)
