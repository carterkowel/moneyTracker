"""The pieces of the Transactions page: the review queue, the table, and the dialogs for details, tags and splits."""
from dash import dcc, html
import dash_bootstrap_components as dbc

from components.grid import MONEY, grid, how_label
from core import merchant, splits
from core.fmt import money
from core.parsers import card_label
from core.repo import UNCATEGORIZED

REVIEW_PAGE = 5  # review items shown before "Show all"
VIEWS = [
    {"label": "All transactions", "value": "all"},
    {"label": "To review", "value": "review"},
    {"label": "Uncategorized", "value": "uncategorized"},
    {"label": "Split", "value": "split"},
]
TAG_VIEW = "tag:"  # then the tag's name
HIDDEN = {"display": "none"}


def view_options(tag_names):
    """The views: VIEWS, then one per tag."""
    return VIEWS + [{"label": f"Tagged {name}", "value": TAG_VIEW + name} for name in tag_names]


def _plural(n, word, plural=None):
    return f"{n} {word if n == 1 else (plural or word + 's')}"


# ---------- The table ----------

def grid_rows(df, review_ids, parts):
    """
    Transactions as table rows. `review_ids` marks the ones to review;
    `parts` (splits.all_parts()) shows a split one's categories.
    """
    review = set(review_ids)
    rows = []
    for row in df.itertuples():
        split = parts.get(row.id)
        rows.append({
            "id": str(row.id),
            "Date": f"{row.Date:%Y-%m-%d}",
            "Description": row.Description,
            "Amount": row.Amount,
            "Card": card_label(row.Card),
            "Category": " + ".join(dict.fromkeys(c or splits.PAID_BACK for c, _ in split)) if split else row.Category,
            "Necessity": row.Necessity,
            "How": "Split" if split else how_label(row.Source, row.Confidence),
            "Why": splits.describe(split) if split else (row.Reason if isinstance(row.Reason, str) else ""),
            "Tags": row.Tags,
            "Notes": row.Notes if isinstance(row.Notes, str) else "",
            "review": row.id in review,
            "split": bool(split),
        })
    return rows


def _has_tag(tags_text, name):
    return name.lower() in (t.lower() for t in tags_text.split(", ")) if tags_text else False


def in_view(df, view, review_ids):
    if view == "review":
        order = {transaction_id: i for i, transaction_id in enumerate(review_ids)}
        return df[df["id"].isin(order)].sort_values("id", key=lambda s: s.map(order))
    if view == "uncategorized":
        return df[df["Category"] == UNCATEGORIZED]
    if view == "split":
        return df[df["Parts"] > 0]
    if isinstance(view, str) and view.startswith(TAG_VIEW):
        return df[df["Tags"].map(lambda text: _has_tag(text, view[len(TAG_VIEW):]))]
    return df


def transactions_grid(rows, category_names, editable, search=""):
    columns = [
        {"field": "Date", "width": 125, "filter": "agTextColumnFilter"},
        {"field": "Description", "flex": 2, "minWidth": 220, "tooltipField": "Description", "filter": False},
        {"field": "Amount", "type": "rightAligned", "valueFormatter": MONEY, "width": 120,
         "filter": "agNumberColumnFilter"},
        {"field": "Card", "width": 150},
        # A split one's categories are changed in the Split dialog
        {"field": "Category", "flex": 1, "minWidth": 180,
         "editable": {"function": "!params.data.split"} if editable else False,
         "cellEditor": "agSelectCellEditor", "cellEditorParams": {"values": [*category_names, UNCATEGORIZED]},
         "cellClassRules": {"mt-editable": "!params.data.split"} if editable else None},
        {"field": "Necessity", "headerName": "Needs / wants", "width": 135},
        {"field": "How", "headerName": "From", "width": 135, "tooltipField": "Why"},
        {"field": "Tags", "width": 150, "tooltipField": "Tags"},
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
            "quickFilterText": search,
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


# ---------- Tags ----------

def tag_dialog():
    """Tags for the ticked transactions: add one, or take one off."""
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle(id="tag-title")),
        dbc.ModalBody([
            dbc.Label("Add a tag", html_for="tag-name", className="mt-label"),
            dbc.InputGroup([
                dbc.Input(id="tag-name", placeholder="e.g. wedding", maxLength=30, list="tag-options"),
                dbc.Button("Add", id="tag-add", color="primary"),
            ]),
            html.Datalist(id="tag-options"),
            html.Div(id="tag-error", className="text-danger small mt-2"),
            html.Div(id="tag-current", className="mt-3"),
        ]),
        dbc.ModalFooter(dbc.Button("Done", id="tag-close", color="secondary", outline=True)),
    ], id="tag-dialog", is_open=False)


def tags_on(counts, ticked):
    """
    The tags on the ticked transactions, each with a button to take it off.

    Args:
        counts (list[tuple]): (tag, how many of the ticked ones have it).
        ticked (int): How many transactions are ticked.
    """
    if not counts:
        return html.P("No tags on these yet." if ticked > 1 else "No tags on it yet.",
                      className="text-secondary small mb-0")
    return html.Div([
        html.Div("On these" if ticked > 1 else "On it", className="mt-label"),
        html.Ul([
            html.Li([
                html.Span(name, className="me-2"),
                html.Span(f"{count} of {ticked}", className="mt-subtle me-2") if ticked > 1 else None,
                dbc.Button("Remove", id={"type": "tag-remove", "tag": name}, color="link", size="sm",
                           className="p-0 text-danger"),
            ], className="mb-1")
            for name, count in counts
        ], className="list-unstyled mb-0"),
    ])


# ---------- Splitting one ----------

def split_dialog(category_names):
    """Parts for one transaction: every row is there from the start, and "Add a part" shows the next."""
    options = [*category_names, splits.PAID_BACK]
    rows = [
        html.Div([
            html.Div(dcc.Dropdown(id={"type": "split-category", "i": i}, options=options, placeholder="Category"),
                     className="mt-split-category"),
            dbc.Input(id={"type": "split-amount", "i": i}, type="number", step=0.01, placeholder="Amount",
                      className="mt-split-amount"),
        ], id={"type": "split-row", "i": i}, className="mt-split-row", style=None if i < 2 else HIDDEN)
        for i in range(splits.MAX_PARTS)
    ]
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Split a transaction")),
        dbc.ModalBody([
            html.Div(id="split-summary", className="fw-semibold mb-1"),
            html.P(["Give each part a category, or ", html.Em(splits.PAID_BACK),
                    " for a part someone paid you back for, which isn't your spending. Leave one amount empty "
                    "and it gets what's left."], className="small text-secondary"),
            html.Div(rows),
            dbc.Button("Add a part", id="split-more", color="link", size="sm", className="p-0"),
            html.Div(id="split-left", className="small text-secondary mt-2"),
            html.Div(id="split-error", className="text-danger small mt-2"),
        ]),
        dbc.ModalFooter([
            dbc.Button("Put back in one piece", id="split-remove", color="link", className="me-auto text-danger",
                       style=HIDDEN),
            dbc.Button("Cancel", id="split-cancel", color="secondary", outline=True),
            dbc.Button("Save", id="split-save", color="primary"),
        ]),
    ], id="split-dialog", is_open=False)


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
