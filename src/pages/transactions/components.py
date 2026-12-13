"""The pieces of the Transactions page: the review queue, the table, and the details dialog."""
from dash import dcc, html
import dash_bootstrap_components as dbc

from components.grid import MONEY, grid, how_label
from core import merchant
from core.parsers import card_label
from core.repo import UNCATEGORIZED

REVIEW_PAGE = 5  # review items shown before "Show all"
VIEWS = [
    {"label": "All transactions", "value": "all"},
    {"label": "To review", "value": "review"},
    {"label": "Uncategorized", "value": "uncategorized"},
]


def _plural(n, word, plural=None):
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def money(amount):
    return f"-${-amount:,.2f}" if amount < 0 else f"${amount:,.2f}"


# ---------- The table ----------

def grid_rows(df, review_ids):
    """Transactions as table rows. `review_ids` marks the ones to review."""
    review = set(review_ids)
    return [{
        "id": str(row.id),
        "Date": f"{row.Date:%Y-%m-%d}",
        "Description": row.Description,
        "Amount": row.Amount,
        "Card": card_label(row.Card),
        "Category": row.Category,
        "Necessity": row.Necessity,
        "How": how_label(row.Source, row.Confidence),
        "Why": row.Reason if isinstance(row.Reason, str) else "",
        "Notes": row.Notes if isinstance(row.Notes, str) else "",
        "review": row.id in review,
    } for row in df.itertuples()]


def in_view(df, view, review_ids):
    if view == "review":
        order = {transaction_id: i for i, transaction_id in enumerate(review_ids)}
        return df[df["id"].isin(order)].sort_values("id", key=lambda s: s.map(order))
    if view == "uncategorized":
        return df[df["Category"] == UNCATEGORIZED]
    return df


def transactions_grid(rows, category_names, editable):
    columns = [
        {"field": "Date", "width": 125, "filter": "agTextColumnFilter"},
        {"field": "Description", "flex": 2, "minWidth": 220, "tooltipField": "Description", "filter": False},
        {"field": "Amount", "type": "rightAligned", "valueFormatter": MONEY, "width": 120,
         "filter": "agNumberColumnFilter"},
        {"field": "Card", "width": 150},
        {"field": "Category", "flex": 1, "minWidth": 180, "editable": editable,
         "cellEditor": "agSelectCellEditor", "cellEditorParams": {"values": [*category_names, UNCATEGORIZED]},
         "cellClass": "mt-editable" if editable else None},
        {"field": "Necessity", "headerName": "Needs / wants", "width": 135},
        {"field": "How", "headerName": "From", "width": 135, "tooltipField": "Why"},
        {"field": "Notes", "flex": 1, "minWidth": 150, "editable": editable, "filter": False,
         "cellClass": "mt-editable" if editable else None},
    ]
    return grid(
        "tx-grid", rows, columns, height="68vh",
        rowClassRules={"mt-row-review": "params.data.review"},
        dashGridOptions={
            "rowSelection": {"mode": "multiRow", "checkboxes": True, "headerCheckbox": True,
                             "enableClickSelection": False},
            "singleClickEdit": True,
            "stopEditingWhenCellsLoseFocus": True,
            "pagination": False,
        },
    )


# ---------- The review queue ----------

def merchant_of(row):
    return merchant.key(row.Merchant if isinstance(row.Merchant, str) and row.Merchant else row.Description)


def similar_ids(by_id, review_ids, transaction_id):
    """Other transactions to review from the same merchant."""
    key = merchant_of(by_id[transaction_id])
    return [i for i in review_ids if i != transaction_id and merchant_of(by_id[i]) == key]


def review_item(row, prediction, similar, all_categories, editable):
    """One transaction to review, with a button per suggestion."""
    current = row.Category if row.Category != UNCATEGORIZED else None
    suggestions = ([current] if current else []) + [s for s in prediction.suggestions if s != current]
    name = row.Merchant if isinstance(row.Merchant, str) and row.Merchant else row.Description
    tid = str(row.id)

    buttons = [
        dbc.Button(
            category,
            id={"type": "review-pick", "txn": tid, "category": category},
            color="primary" if category == current else "secondary",
            outline=category != current,
            size="sm", className="me-1 mb-1", disabled=not editable,
            title="Keep this category" if category == current else f"Set to {category}",
        )
        for category in suggestions[:3]
    ]
    other = dcc.Dropdown(
        id={"type": "review-other", "txn": tid},
        options=[c for c in all_categories if c not in suggestions[:3]],
        placeholder="Another category",
        clearable=False, disabled=not editable,
        className="mt-review-other",
    )
    choices = [dbc.Checkbox(
        id={"type": "review-always", "txn": tid}, value=False, disabled=not editable,
        label=f"Always use it for {name}", className="small ms-3",
    )]
    if similar:
        choices.insert(0, dbc.Checkbox(
            id={"type": "review-similar", "txn": tid}, value=True, disabled=not editable,
            label=f"Also the {_plural(len(similar), 'other one')} from {name}", className="small ms-3",
        ))

    why = prediction.reason if not current else (row.Reason if isinstance(row.Reason, str) else prediction.reason)
    return html.Div([
        html.Div([
            html.Span(f"{row.Date:%b} {row.Date.day}, {row.Date.year}", className="text-secondary me-3 mt-nowrap"),
            html.Span(row.Description, className="fw-semibold me-3"),
            html.Span([card_label(row.Card), " · ", why or "No suggestion"], className="small text-secondary me-3"),
            html.Span(money(row.Amount), className="ms-auto mt-amount"),
        ], className="d-flex flex-wrap align-items-baseline mb-1"),
        html.Div([*buttons, other, *choices], className="d-flex flex-wrap align-items-center"),
    ], className="mt-review-item")


def review_panel(df, review_ids, predictions, all_categories, limit, editable):
    """
    The transactions to review: uncategorized ones and the categorizer's
    unsure guesses, newest first.

    Args:
        predictions (dict): transaction id -> Prediction.
    """
    if not review_ids:
        return html.Div([html.I(className="bi bi-check-circle me-1"), "Nothing to review."],
                        className="text-success mb-3")

    by_id = {row.id: row for row in df.itertuples()}
    guessed = [i for i in review_ids if by_id[i].Category != UNCATEGORIZED]
    header = html.Div([
        html.H4([f"To review · {len(review_ids)}"], className="mb-0 me-3"),
        html.Span("Pick a category, or keep the one suggested.", className="text-secondary small me-auto"),
        dbc.Button(f"Accept the {_plural(len(guessed), 'suggested category', 'suggested categories')}",
                   id="review-accept-all", color="primary", size="sm", disabled=not editable)
        if guessed else None,
    ], className="d-flex flex-wrap align-items-center gap-2 mb-2")

    shown = review_ids[:limit]
    items = [
        review_item(by_id[i], predictions[i], similar_ids(by_id, review_ids, i), all_categories, editable)
        for i in shown
    ]
    more = None
    if len(review_ids) > len(shown):
        more = dbc.Button(f"Show all {len(review_ids)}", id="review-more", color="link", size="sm")
    return html.Div([header, html.Div(items), more], className="mt-panel")


# ---------- Editing one transaction ----------

def details_dialog():
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Edit transaction")),
        dbc.ModalBody([
            html.Div(id="details-description", className="fw-semibold mb-3"),
            dbc.Label("Date", html_for="details-date", className="mt-label"),
            dbc.Input(id="details-date", type="date", className="mb-3"),
            dbc.Label("Amount (a refund is negative)", html_for="details-amount", className="mt-label"),
            dbc.Input(id="details-amount", type="number", step=0.01, className="mb-3"),
            dbc.Label("Notes", html_for="details-notes", className="mt-label"),
            dbc.Input(id="details-notes", type="text", maxLength=200),
            html.Div(id="details-error", className="text-danger small mt-2"),
        ]),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="details-cancel", color="secondary", outline=True),
            dbc.Button("Save", id="details-save", color="primary"),
        ]),
    ], id="details-dialog", is_open=False)
