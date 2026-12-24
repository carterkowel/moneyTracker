"""The pieces of the Import page: the drop zone, a summary per file, and the preview."""
from dash import dcc, html
import dash_bootstrap_components as dbc
import pandas as pd

from components.grid import MONEY, grid, how_label
from config import settings
from core.importer import MAX_UPLOAD_BYTES, REFUND_HINT, describe_import
from core.parsers import card_label


def drop_zone(disabled):
    accepts = ("Demo Bank statements" if settings.DEMO_MODE else
               "BMO or Scotia CSV exports, or BMO PDF statements")
    return dcc.Upload(
        id="import-upload",
        children=html.Div([
            html.Div(["Drop statements here or ",
                      html.Span("choose files", className="link-primary text-decoration-underline")]),
            html.Div(f"{accepts}, up to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB each", className="small mt-1"),
        ]),
        className="mt-dropzone",
        style_active={"borderColor": "var(--mt-accent)", "borderStyle": "solid", "backgroundColor": "var(--mt-accent-soft)"},
        accept=".csv,.pdf",
        max_size=MAX_UPLOAD_BYTES,
        multiple=True,
        disabled=disabled,
    )


def _period(f):
    if not f["period_start"]:
        return "no dates"
    start, end = pd.Timestamp(f["period_start"]), pd.Timestamp(f["period_end"])
    return f"{start:%b} {start.day}, {start.year} to {end:%b} {end.day}, {end.year}"


def _plural(n, word, plural=None):
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def file_summary(index, f, rows):
    """
    One file: card, dates, how many transactions are new, and what was checked.

    Args:
        index (int): The file's position in the upload.
        f (dict): Its entry in the store's files, plus importer.summarize()'s fields.
        rows (list[dict]): Its transactions from the prepared store.
    """
    new = [r for r in rows if not r.get("Duplicate")]
    purchases = sum(r["Amount"] for r in new if r["Amount"] > 0)
    lines = [html.Div([
        html.Span(f["name"], className="fw-semibold me-2"),
        html.Span(f["format"], className="text-secondary small"),
    ])]

    details = f"{_period(f)} · {_plural(len(new), 'new transaction')} · ${purchases:,.2f} in purchases"
    lines.append(html.Div(details))

    if f.get("card_choices"):
        hint = {"file name": "from the file name", "last time": "the card you chose last time",
                "you": None}.get(f.get("card_from"))
        lines.append(html.Div([
            html.Span("Card", className="mt-label me-2"),
            dcc.Dropdown(
                id={"type": "import-card", "file": index},
                options=[{"label": card_label(c), "value": c} for c in f["card_choices"]],
                value=f.get("card"),
                placeholder="Which card is this statement from?",
                clearable=False,
                className="mt-field-wide d-inline-block align-middle",
            ),
            html.Span(f"({hint})", className="small text-secondary ms-2") if hint else None,
        ], className="my-2"))
    else:
        lines.append(html.Div(card_label(f["card"]), className="text-secondary"))

    checks = []
    if f.get("matches_subtotal") is True:
        checks.append(html.Div([html.I(className="bi bi-check-circle me-1"),
                                "Adds up to the statement's subtotal"], className="text-success"))
    elif f.get("matches_subtotal") is False:
        checks.append(html.Div([html.I(className="bi bi-exclamation-triangle me-1"),
                                "Doesn't add up to the statement's subtotal: check for missing lines"],
                               className="text-danger"))
    duplicates = len(rows) - len(new)
    if duplicates:
        checks.append(html.Div(f"{_plural(duplicates, 'transaction')} already in your data, skipped"))
    if f.get("imported_before"):
        checks.append(html.Div(f"You imported this exact file on {f['imported_before']}"))
    if f.get("refunds"):
        refunds = ", ".join(f"{r['description']} -${-r['amount']:,.2f}" for r in f["refunds"][:3])
        more = f" and {len(f['refunds']) - 3} more" if len(f["refunds"]) > 3 else ""
        checks.append(html.Div(f"Kept {_plural(len(f['refunds']), 'refund')}, which lower your spending: {refunds}{more}"))
        if not settings.DEMO_MODE:  # the demo's visitors can't edit the app's files
            checks.append(html.Div(REFUND_HINT, className="text-secondary"))
    if f.get("skipped"):
        checks.append(html.Div(f"Left out {_plural(f['skipped'], 'payment')} and reward credits "
                               f"(${f['skipped_total']:,.2f})"))
    if checks:
        lines.append(html.Div(checks, className="small mt-1"))

    return dbc.Card(dbc.CardBody(lines), className="mb-2")


def counts(rows, threshold):
    """How the new transactions came out: labeled, to check, or left for you."""
    new = [r for r in rows if not r.get("Duplicate")]
    sure = sum(1 for r in new if r["Category"] and (r["Confidence"] >= threshold or r["Source"] == "rule"))
    unsure = sum(1 for r in new if r["Category"]) - sure
    unknown = len(new) - sure - unsure
    return sure, unsure, unknown


def preview(rows, threshold):
    """The new transactions with their suggested category and why, ones to check first."""
    new = [r for r in rows if not r.get("Duplicate")]
    if not new:
        return html.P("Nothing new to import: every transaction is already in your data.", className="text-secondary")

    sure, unsure, unknown = counts(rows, threshold)
    summary = [f"{_plural(len(new), 'new transaction')}: {sure} labeled automatically"]
    if unsure:
        summary.append(f"{unsure} labeled for you to check")
    if unknown:
        summary.append(f"{unknown} left for you to categorize")

    def needs_review(r):
        return not r["Category"] or (r["Source"] != "rule" and r["Confidence"] < threshold)

    table = [{
        "id": str(i),
        "Date": r["Date"],
        "Description": r["Description"],
        "Amount": r["Amount"],
        "Category": r["Category"] or "Uncategorized",
        "How": how_label(r["Source"], r["Confidence"]) if r["Category"] else "",
        "Why": r["Reason"] or "",
        "review": needs_review(r),
    } for i, r in enumerate(new)]
    table.sort(key=lambda r: not r["review"])  # ones to check first

    columns = [
        {"field": "Date", "width": 120},
        {"field": "Description", "flex": 2, "minWidth": 220, "tooltipField": "Description"},
        {"field": "Amount", "type": "rightAligned", "valueFormatter": MONEY, "width": 120},
        {"field": "Category", "flex": 1, "minWidth": 160},
        {"field": "How", "headerName": "From", "width": 140},
        {"field": "Why", "flex": 2, "minWidth": 240, "tooltipField": "Why"},
    ]
    return html.Div([
        html.H4("Preview", className="mt-4"),
        html.P(", ".join(summary) + ".", className="mb-2"),
        _demo_check(new, needs_review),
        grid("import-preview-grid", table, columns, height="420px" if len(table) > 12 else None,
             rowClassRules={"mt-row-review": "params.data.review"}),
    ])


def _demo_check(new, needs_review):
    """
    For a Demo Bank statement, how many categories came out right: the demo
    knows the category it made each transaction with.
    """
    known = [r for r in new if r.get("Truth")]
    if not known:
        return None
    auto = [r for r in known if not needs_review(r)]
    asked = [r for r in known if needs_review(r) and r["Category"]]
    parts = [f"{sum(r['Category'] == r['Truth'] for r in auto)} of the {len(auto)} labeled automatically are right"]
    if asked:
        parts.append(f"{sum(r['Category'] == r['Truth'] for r in asked)} of the {len(asked)} it asks you to check")
    return html.P(f"How it did, against the categories the demo made this data with: {' and '.join(parts)}.",
                  className="mt-demo-check small mb-2")


def import_result(result, review_count):
    """What an import did, with a way to the transactions to check."""
    lines = [html.Div(line) for line in describe_import(result).splitlines()]
    if result["added"] and review_count:
        lines.append(html.Div([
            f"{_plural(review_count, 'transaction')} to check. ",
            dcc.Link("Review them", href="/transactions?view=review"),
        ]))
    color = "success" if result["added"] else "secondary"
    return dbc.Alert(lines, color=color, className="mb-2")
