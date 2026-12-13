"""The pieces of the Settings page: categories, rules and the categorizer."""
import datetime as dt

from dash import dcc, html
import dash_bootstrap_components as dbc

from core import db
from core.categorize import AUTO_CHOICES, MIN_EXAMPLES, Rule
from core.parsers import card_label
from core.repo import NECESSITIES

# The palette's colors in order, then gray for anything past them
COLOR_NAMES = ("Green", "Pink", "Blue", "Red", "Teal", "Purple", "Ochre", "Wine")
COLORS = {**dict(zip(db.CATEGORY_PALETTE.values(), COLOR_NAMES, strict=True)), db.OTHER_CATEGORY_COLOR: "Gray"}


def _plural(n, word, plural=None):
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def swatch(color):
    return html.Span(className="mt-swatch", style={"backgroundColor": color})


def next_color(used):
    """The first palette color no category has yet, else gray."""
    used = {c.upper() for c in used}
    return next((c for c in COLORS if c.upper() not in used), db.OTHER_CATEGORY_COLOR)


def color_options(current=None):
    options = [{"label": html.Span([swatch(color), name]), "value": color} for color, name in COLORS.items()]
    if current and current.upper() not in {c.upper() for c in COLORS}:
        options.append({"label": html.Span([swatch(current), "Current"]), "value": current})
    return options


# ---------- Categories ----------

def categories_table(usage, editable):
    """One row per category, with how many transactions and rules use it."""
    rows = [
        html.Tr([
            html.Td([swatch(row.color), row.name]),
            html.Td(row.necessity),
            html.Td(f"{row.transactions:,}", className="text-end mt-amount"),
            html.Td(f"{row.rules:,}", className="text-end mt-amount"),
            html.Td(dbc.Button("Edit", id={"type": "category-edit", "name": row.name}, color="link", size="sm",
                               className="p-0", disabled=not editable), className="text-end"),
        ])
        for row in usage.itertuples()
    ]
    return dbc.Table([
        html.Thead(html.Tr([
            html.Th("Category"), html.Th("Needs / wants"), html.Th("Transactions", className="text-end"),
            html.Th("Rules", className="text-end"), html.Th(html.Span("Edit", className="visually-hidden")),
        ])),
        html.Tbody(rows),
    ], size="sm", className="mt-table")


def category_dialog():
    """Adding a category, or changing, merging or deleting one."""
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle(id="category-title")),
        dbc.ModalBody([
            dbc.Label("Name", html_for="category-name", className="mt-label"),
            dbc.Input(id="category-name", maxLength=40, className="mb-3"),
            dbc.Label("Needs or wants", className="mt-label"),
            dbc.RadioItems(id="category-necessity", options=list(NECESSITIES), inline=True, className="mb-3"),
            dbc.Label("Color in charts", className="mt-label"),
            dbc.RadioItems(id="category-color", options=color_options(), inline=True, className="mt-colors"),
            html.Div([
                html.Hr(),
                dbc.Label("Merge into another category", html_for="category-merge-into", className="mt-label"),
                html.Div([
                    dcc.Dropdown(id="category-merge-into", placeholder="Category", className="flex-grow-1"),
                    dbc.Button("Merge", id="category-merge", color="secondary", outline=True),
                ], className="d-flex gap-2"),
                html.Div(id="category-merge-help", className="small text-secondary mt-1"),
                dbc.Button("Delete this category", id="category-delete", color="danger", outline=True, size="sm",
                           className="mt-3"),
                html.Div(id="category-delete-help", className="small text-secondary mt-1"),
            ], id="category-existing"),
            html.Div(id="category-error", className="text-danger small mt-2"),
        ]),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="category-cancel", color="secondary", outline=True),
            dbc.Button("Save", id="category-save", color="primary"),
        ]),
    ], id="category-dialog", is_open=False)


# ---------- Rules ----------

def rules_table(rules_df, editable):
    if rules_df.empty:
        return html.P("No rules yet. Add one below, or tick “Always use it for …” when you review a "
                      "transaction.", className="text-secondary small")
    rows = []
    for _, row in rules_df.iterrows():
        rule = Rule.from_row(row)
        rows.append(html.Tr([
            html.Td(rule.describe() if rule else f"{row['pattern']} (can't be used)"),
            html.Td(row["category"]),
            html.Td(f"{dt.date.fromisoformat(row['created_at'][:10]):%b %d, %Y}", className="mt-nowrap"),
            html.Td(dbc.Button("Delete", id={"type": "rule-delete", "rule": int(row["id"])}, color="link",
                               size="sm", className="p-0 text-danger", disabled=not editable),
                    className="text-end"),
        ]))
    return dbc.Table([
        html.Thead(html.Tr([html.Th("When"), html.Th("Category"), html.Th("Added"),
                            html.Th(html.Span("Delete", className="visually-hidden"))])),
        html.Tbody(rows),
    ], size="sm", className="mt-table")


def rule_form(category_names, cards, editable):
    return html.Div([
        html.H3("Add a rule", className="h6 mt-3"),
        html.Div([
            html.Div([
                dbc.Label("When the description has", html_for="rule-pattern", className="mt-label"),
                dbc.Input(id="rule-pattern", placeholder="e.g. jj bean", debounce=True, disabled=not editable),
            ], className="mt-field-wide flex-grow-1"),
            html.Div([
                dbc.Label("Set the category to", html_for="rule-category", className="mt-label"),
                dcc.Dropdown(id="rule-category", options=category_names, placeholder="Category",
                             disabled=not editable),
            ], className="mt-field-wide"),
        ], className="mt-filter-row mb-2"),
        dbc.Checkbox(id="rule-regex", value=False, disabled=not editable,
                     label="Treat it as a regular expression instead of words"),
        html.Details([
            html.Summary("Only on one card, or for some amounts", className="small"),
            html.Div([
                html.Div([
                    dbc.Label("Card", html_for="rule-card", className="mt-label"),
                    dcc.Dropdown(id="rule-card", options=[{"label": card_label(c), "value": c} for c in cards],
                                 placeholder="Any card", disabled=not editable),
                ], className="mt-field-wide"),
                html.Div([
                    dbc.Label("Amount from", html_for="rule-min", className="mt-label"),
                    dbc.Input(id="rule-min", type="number", step=0.01, placeholder="Any", debounce=True,
                              disabled=not editable),
                ], className="mt-field"),
                html.Div([
                    dbc.Label("to", html_for="rule-max", className="mt-label"),
                    dbc.Input(id="rule-max", type="number", step=0.01, placeholder="Any", debounce=True,
                              disabled=not editable),
                ], className="mt-field"),
            ], className="mt-filter-row mt-2"),
        ], className="mb-2"),
        dbc.Checkbox(id="rule-apply", value=True, disabled=not editable,
                     label="Also apply it to past transactions you haven't categorized yourself"),
        dbc.Button("Add rule", id="rule-add", color="primary", className="mt-2", disabled=not editable),
    ])


# ---------- The categorizer ----------

def categorizer_status(summary, model_installed):
    learned = (f"Learned from {_plural(summary['transactions'], 'categorized transaction')} across "
               f"{_plural(summary['merchants'], 'merchant')}. It also uses {summary['keywords']} seed keywords"
               + (f" and your {_plural(summary['rules'], 'rule')}." if summary["rules"] else "."))
    if summary["model"]:
        model = f"The model is on, trained on {_plural(summary['model_examples'], 'transaction')}."
    elif not model_installed:
        model = ("The model is off because scikit-learn isn't installed. Your rules, past labels and keywords "
                 "still work.")
    else:
        model = f"The model starts once you have {MIN_EXAMPLES} categorized transactions."
    return [html.P(learned, className="mb-1"), html.P(model, className="text-secondary small")]


def threshold_control(value, editable):
    return html.Div([
        dbc.Label("Label a transaction without asking when the categorizer is at least", html_for="auto-threshold",
                  className="me-2 mb-0"),
        dcc.Dropdown(id="auto-threshold", options=[{"label": f"{t:.0%} sure", "value": t} for t in AUTO_CHOICES],
                     value=value, clearable=False, searchable=False, disabled=not editable,
                     className="mt-field"),
    ], className="d-flex flex-wrap align-items-center gap-2 mb-1")


def _month(month):
    return f"{dt.date.fromisoformat(month + '-01'):%b %Y}"


def backtest_result(result, threshold):
    """The last backtest, with the row for the current threshold marked."""
    if result is None:
        return html.P("Not enough history yet: the backtest needs at least two months of categorized "
                      "transactions.", className="text-secondary small mb-0")
    months = result["months"]
    rows = [
        html.Tr([
            html.Td(f"{row['threshold']:.0%}" + (" (yours)" if abs(row["threshold"] - threshold) < 1e-9 else "")),
            html.Td(f"{row['share']:.0%}", className="text-end mt-amount"),
            html.Td(f"{row['accuracy']:.1%}" if row["accuracy"] is not None else "–", className="text-end mt-amount"),
        ], className="table-active" if abs(row["threshold"] - threshold) < 1e-9 else None)
        for row in result["by_threshold"]
    ]
    ran_at = dt.datetime.fromisoformat(result["ran_at"])
    return html.Div([
        html.P([
            f"Replayed {_plural(len(months), 'month')} ({_month(months[0])} to {_month(months[-1])}), "
            f"{_plural(result['tested'], 'transaction')}. The first suggestion was right {result['top1']:.0%} "
            f"of the time, and the right category was among the first three {result['top3']:.0%} of the time."
        ], className="mb-2"),
        dbc.Table([
            html.Thead(html.Tr([html.Th("At least this sure"), html.Th("Labeled without asking", className="text-end"),
                                html.Th("Of those, right", className="text-end")])),
            html.Tbody(rows),
        ], size="sm", className="mt-table mt-table-narrow"),
        html.P(f"Run {ran_at:%b %d, %Y at %H:%M}. Your rules are left out, since they were written with hindsight.",
               className="text-secondary small mb-0"),
    ])


# ---------- Spending score ----------

def score_now(result):
    """Today's spending score, in words."""
    if result["score"] is None:
        reason = ("import some transactions" if result["as_of"] is None
                  else "set a monthly budget, or import a full month for an average")
        return html.P(f"No score yet: {reason}.", className="mb-0")
    as_of = dt.date.fromisoformat(result["as_of"])
    lines = [
        html.Div([html.Span(f"{result['score']}", className="mt-score-value"), html.Span(" out of 10, "),
                  html.Strong(result["label"])]),
        html.Div(f"${result['spent']:,.0f} spent in {as_of:%B} up to {as_of:%b} {as_of.day}, against "
                 f"${result['expected']:,.0f} expected by then from a ${result['budget']:,.0f} budget.",
                 className="text-secondary small"),
    ]
    if result["stale"]:
        lines.append(html.Div("Your newest transaction is over a week old, so the label asks for an import.",
                              className="text-secondary small"))
    return html.Div(lines)


def score_panel(result, budget, editable, api_key_set, demo):
    """The budget the score measures against, today's score, and how to serve it to a device."""
    average = result.get("average")
    hint = (f"Leave it empty to use your average month, ${average:,.0f}." if average
            else "Leave it empty to use your average month, once you have a full month of data.")
    parts = [
        html.P("A score from 1 to 10 for a small screen, such as a desk gadget: how this month's spending compares "
               "with where your budget says it should be by now. On pace is a 7; each 5% of the month's budget "
               "you're over pace costs a point, and each 5% under gains one.", className="text-secondary small"),
        html.Div([
            dbc.Label("Monthly budget", html_for="score-budget", className="mb-0 me-2"),
            dbc.InputGroup([dbc.InputGroupText("$"),
                            dbc.Input(id="score-budget", type="number", min=0, step=10, value=budget,
                                      placeholder=f"{average:,.0f}" if average else "", disabled=not editable)],
                           size="sm", className="mt-field"),
            dbc.Button("Save", id="score-save", color="primary", outline=True, size="sm", disabled=not editable),
        ], className="d-flex flex-wrap align-items-center gap-2 mb-1"),
        html.P(hint, className="text-secondary small"),
        html.Div(id="score-message", className="small mb-2"),
        html.Div(score_now(result), id="score-now", className="mb-3"),
    ]
    if not demo:
        status = ("Your key is set." if api_key_set else
                  "Set MONEYTRACKER_API_KEY in .env first, to a random string of at least 16 characters.")
        parts.append(html.P([
            "To show it on a device on your network, run ", html.Code("python src/api.py"),
            ". The device asks for ", html.Code("http://<this computer>:8051/api/spending-score"),
            " with the key in an ", html.Code("X-API-Key"), " header. ", status,
            " Tuning: ", html.Code("src/config/spending_score.json"), ".",
        ], className="text-secondary small mb-0"))
    return html.Div(parts)
