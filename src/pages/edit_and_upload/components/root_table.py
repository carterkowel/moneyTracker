from dash import dash_table
from dash.dash_table import FormatTemplate

from core import repo
from core.plot_theme import FONT

# Shown in this order. Each row also carries its id, which isn't shown but
# lets edits be saved to the right transaction.
COLUMNS = ["Date", "Amount", "Description", "Card", "Category", "Necessity", "Notes"]

STYLE = dict(
    style_as_list_view=True,
    style_table={"overflowX": "auto"},
    style_cell={
        "textAlign": "left",
        "padding": "6px 10px",
        "fontFamily": FONT,
        "fontSize": "0.875rem",
        "borderBottom": "1px solid #ECEAE4",
        "minWidth": "90px",
        "maxWidth": "320px",
        "whiteSpace": "normal",
        "height": "auto",
    },
    style_cell_conditional=[{"if": {"column_id": "Amount"}, "textAlign": "right"}],
    style_header={
        "backgroundColor": "#F3F1EC",
        "color": "#1F2328",
        "fontWeight": 600,
        "borderBottom": "1px solid #D9D6CE",
    },
    style_data_conditional=[
        {"if": {"filter_query": '{Category} = "Uncategorized"'}, "backgroundColor": "#FBF3E2"},
    ],
    css=[{"selector": ".dropdown", "rule": "position: static"}],
)


def category_options():
    """Every category, in display order, with Uncategorized last."""
    return repo.category_names() + [repo.UNCATEGORIZED]


def table_rows(df):
    """Transactions as table rows: uncategorized first, then newest first."""
    if df is None or df.empty:
        return []
    uncategorized_first = (df["Category"] != repo.UNCATEGORIZED).astype(int)
    df = df.assign(_order=uncategorized_first).sort_values("_order", kind="stable")
    df = df.assign(Date=df["Date"].dt.strftime("%Y-%m-%d"), Notes=df["Notes"].fillna(""))
    return df[["id", *COLUMNS]].to_dict("records")


def load_root_table(df, editable=False):
    columns = [
        {"name": "Date", "id": "Date", "type": "datetime"},
        {"name": "Amount", "id": "Amount", "type": "numeric", "format": FormatTemplate.money(2)},
        {"name": "Description", "id": "Description"},
        {"name": "Card", "id": "Card"},
        {"name": "Category", "id": "Category", **({"presentation": "dropdown"} if editable else {})},
        {"name": "Needs / wants", "id": "Necessity", "editable": False},  # follows the category
        {"name": "Notes", "id": "Notes"},
    ]
    dropdown = {}
    if editable:
        dropdown["Category"] = {
            "options": [{"label": name, "value": name} for name in category_options()],
            "clearable": False,
        }

    return dash_table.DataTable(
        id="root-data-table",
        columns=columns,
        data=table_rows(df),
        editable=editable,
        dropdown=dropdown,
        page_size=15,
        filter_action="native",
        sort_action="native",
        sort_mode="multi",
        **STYLE
    )
