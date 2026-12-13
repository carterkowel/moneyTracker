from dash import dcc, html

GROUPINGS = [
    {"label": "Category", "value": "Category"},
    {"label": "Card", "value": "Card"},
    {"label": "Needs / wants", "value": "Necessity"},
]

def grouping_dropdown():
    return html.Div([
        html.Div("Group by", className="mt-label"),
        dcc.Dropdown(
            id="grouping-dropdown",
            options=GROUPINGS,
            value="Category",
            clearable=False,
        ),
    ], className="mt-field")
