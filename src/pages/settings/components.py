"""The pieces of the Settings page: categories, trips, tags, rules, merchant names and the categorizer."""
import datetime as dt
from urllib.parse import urlencode

import pandas as pd

from dash import dcc, html
import dash_bootstrap_components as dbc

from core import db, fmt, merchant
from core.categorize import AUTO_CHOICES, MIN_EXAMPLES, Rule
from core.parsers import card_label
from core.plot_theme import paint
from core.duplicates import set_key
from core.repo import NECESSITIES

# The palette's colors in order, then gray for anything past them
COLOR_NAMES = ("Green", "Pink", "Blue", "Light blue", "Red", "Teal", "Purple", "Ochre", "Wine")
COLORS = {**dict(zip(db.CATEGORY_PALETTE.values(), COLOR_NAMES, strict=True)), db.OTHER_CATEGORY_COLOR: "Gray"}


def _plural(n, word, plural=None):
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def swatch(color):
    return html.Span(className="mt-swatch", style={"backgroundColor": paint(color)})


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

# A phone leaves out the columns marked WIDE, so the budget and Edit stay in view
WIDE = "d-none d-sm-table-cell"


def categories_table(usage, editable):
    """One row per category, with its budget and how many transactions and rules use it."""
    rows = [
        html.Tr([
            html.Td([swatch(row.color), row.name], className="mt-nowrap"),
            html.Td(row.necessity),
            html.Td(fmt.money(row.budget, cents=False) if pd.notna(row.budget) else "–",
                    className="text-end mt-amount"),
            html.Td(f"{row.transactions:,}", className=f"text-end mt-amount {WIDE}"),
            html.Td(f"{row.rules:,}", className=f"text-end mt-amount {WIDE}"),
            html.Td(dbc.Button("Edit", id={"type": "category-edit", "name": row.name}, color="link", size="sm",
                               className="p-0", disabled=not editable), className="text-end"),
        ])
        for row in usage.itertuples()
    ]
    return dbc.Table([
        html.Thead(html.Tr([
            html.Th("Category"), html.Th("Needs / wants"), html.Th("Budget / month", className="text-end"),
            html.Th("Transactions", className=f"text-end {WIDE}"),
            html.Th("Rules", className=f"text-end {WIDE}"), html.Th(html.Span("Edit", className="visually-hidden")),
        ])),
        html.Tbody(rows),
    ], size="sm", className="mt-table", responsive=True)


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
            dbc.RadioItems(id="category-color", options=color_options(), inline=True, className="mt-colors mb-3"),
            dbc.Label("Monthly budget", html_for="category-budget", className="mt-label"),
            dbc.InputGroup([dbc.InputGroupText("$"),
                            dbc.Input(id="category-budget", type="number", min=0, step=10, placeholder="None")],
                           style={"maxWidth": "12rem"}),
            html.Div("Optional. The Overview shows each month against it, and how the next is pacing.",
                     className="small text-secondary mt-1"),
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


# ---------- Trips ----------

def _days(first, last):
    first, last = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    if first == last:
        return f"{first:%b} {first.day}, {first.year}"
    if first.year != last.year:
        return f"{first:%b} {first.day}, {first.year} – {last:%b} {last.day}, {last.year}"
    if first.month != last.month:
        return f"{first:%b} {first.day} – {last:%b} {last.day}, {last.year}"
    return f"{first:%b} {first.day}–{last.day}, {last.year}"


def trips_table(trips, moved, editable):
    """
    Args:
        trips (pd.DataFrame): From repo.trips().
        moved (dict): Trip id -> (transactions, dollars) that count as travel.
    """
    if trips.empty:
        return html.P("No trips yet.", className="text-secondary small")
    rows = []
    for trip in trips.itertuples(index=False):
        count, total = moved.get(trip.id, (0, 0.0))
        rows.append(html.Tr([
            html.Td(trip.name),
            html.Td(_days(trip.first_day, trip.last_day), className="mt-nowrap"),
            html.Td(f"{_plural(count, 'transaction')} · {fmt.money(total, cents=False)}" if count else "none",
                    className="text-end mt-amount mt-nowrap"),
            html.Td(dbc.Button("Delete", id={"type": "trip-delete", "trip": int(trip.id)}, color="link", size="sm",
                               className="p-0 text-danger", disabled=not editable), className="text-end"),
        ]))
    return dbc.Table([
        html.Thead(html.Tr([html.Th("Trip"), html.Th("Days"), html.Th("Counted as travel", className="text-end"),
                            html.Th(html.Span("Delete", className="visually-hidden"))])),
        html.Tbody(rows),
    ], size="sm", className="mt-table", responsive=True)


def trip_form(editable):
    return html.Div([
        html.Div([
            dbc.Label("Where", html_for="trip-name", className="mt-label"),
            dbc.Input(id="trip-name", placeholder="e.g. Seattle", maxLength=40, disabled=not editable),
        ], className="mt-field-wide"),
        html.Div([
            html.Div("Days, first and last", className="mt-label"),
            dcc.DatePickerRange(id="trip-dates", display_format="MMM D, YYYY", minimum_nights=0,
                                start_date_placeholder_text="First day", end_date_placeholder_text="Last day",
                                disabled=not editable),
        ], className="mt-field-wide"),
        html.Div(dbc.Button("Add trip", id="trip-add", color="primary", disabled=not editable),
                 className="align-self-end"),
    ], className="mt-filter-row")


# ---------- Tags ----------

def tags_table(found, editable):
    """
    Args:
        found (pd.DataFrame): From core.tags.tags().
    """
    if found.empty:
        return html.P("No tags yet. On the Transactions page, tick some transactions and choose Tag.",
                      className="text-secondary small")
    rows = []
    for tag in found.itertuples(index=False):
        rows.append(html.Tr([
            html.Td(dcc.Link(tag.name, href="/transactions?" + urlencode({"tag": tag.name}))),
            html.Td(f"{tag.transactions:,}", className="text-end mt-amount"),
            html.Td(fmt.money(tag.total, cents=False), className="text-end mt-amount"),
            html.Td(_days(tag.first, tag.last) if tag.first else "–", className=f"mt-nowrap {WIDE}"),
            html.Td(dbc.Switch(id={"type": "tag-left-out", "tag": tag.name}, value=bool(tag.left_out),
                               label=html.Span(f"Leave {tag.name} out of your spending", className="visually-hidden"),
                               disabled=not editable, className="mb-0")),
            html.Td(dbc.Button("Delete", id={"type": "tag-delete", "tag": tag.name}, color="link", size="sm",
                               className="p-0 text-danger", disabled=not editable), className="text-end"),
        ]))
    return dbc.Table([
        html.Thead(html.Tr([
            html.Th("Tag"), html.Th("Transactions", className="text-end"), html.Th("Total", className="text-end"),
            html.Th("Dates", className=WIDE), html.Th("Not my spending"),
            html.Th(html.Span("Delete", className="visually-hidden")),
        ])),
        html.Tbody(rows),
    ], size="sm", className="mt-table", responsive=True)


def tag_rename_form(names, editable):
    return html.Div([
        html.Div([
            dbc.Label("Rename", html_for="tag-rename-from", className="mt-label"),
            dcc.Dropdown(id="tag-rename-from", options=names, placeholder="Tag", disabled=not editable),
        ], className="mt-field-wide"),
        html.Div([
            dbc.Label("To", html_for="tag-rename-to", className="mt-label"),
            dbc.Input(id="tag-rename-to", placeholder="New name", maxLength=30, disabled=not editable),
        ], className="mt-field-wide"),
        html.Div(dbc.Button("Rename", id="tag-rename", color="primary", outline=True, disabled=not editable),
                 className="align-self-end"),
    ], className="mt-filter-row")


# ---------- Merchant names ----------

def _name(name):
    return merchant.display(name)


def merchant_names_body(suggested, merged, counts, error=None):
    """
    Names that look like one merchant, a way to merge any names, and the
    names you've merged.

    Args:
        suggested (list): From core.merging.suggestions().
        merged (list): From core.merging.merged().
        counts (pd.Series): Transactions per merchant name.
        error (str): Why your merged names can't be read, if they can't.
    """
    if error:
        return html.P(error, className="text-danger small")
    parts = []
    if suggested:
        parts += [
            html.H3("These look like one merchant", className="h6"),
            html.Ul([
                html.Li([
                    html.Span([html.Strong(_name(keep)), html.Span(" and ", className="text-secondary"),
                               _name(other)], className="me-2"),
                    html.Span(_plural(n, "transaction"), className="text-secondary small me-2"),
                    dbc.Button(f"Merge into {_name(keep)}", id={"type": "merge-suggested", "keep": keep, "other": other},
                               color="link", size="sm", className="p-0 me-3"),
                    dbc.Button("Not the same", id={"type": "not-same", "keep": keep, "other": other}, color="link",
                               size="sm", className="p-0 text-secondary"),
                ], className="mt-suggestion")
                for keep, other, n in suggested
            ], className="list-unstyled mb-3"),
        ]
    options = [{"label": f"{_name(name)} ({n:,})", "value": name} for name, n in counts.items()]
    parts += [
        html.H3("Merge names", className="h6"),
        html.Div([
            html.Div([
                dbc.Label("Names", html_for="merge-names", className="mt-label"),
                dcc.Dropdown(id="merge-names", options=options, multi=True, placeholder="Type to find a name"),
            ], className="mt-field-wide flex-grow-1"),
            html.Div([
                dbc.Label("Into", html_for="merge-into", className="mt-label"),
                dbc.Input(id="merge-into", placeholder="The name to use", maxLength=60),
            ], className="mt-field-wide"),
            html.Div(dbc.Button("Merge", id="merge-run", color="primary"), className="align-self-end"),
        ], className="mt-filter-row mb-3"),
    ]
    if merged:
        rows = [
            html.Tr([
                html.Td(_name(shown)),
                html.Td(variant),
                html.Td(dbc.Button("Unmerge", id={"type": "unmerge", "name": name, "variant": variant}, color="link",
                                   size="sm", className="p-0"), className="text-end"),
            ])
            for name, variants, shown in merged for variant in variants
        ]
        parts.append(html.Details([
            html.Summary(f"Names you've merged ({len(rows):,})", className="small"),
            dbc.Table([
                html.Thead(html.Tr([html.Th("Shown as"), html.Th("Also printed as"),
                                    html.Th(html.Span("Unmerge", className="visually-hidden"))])),
                html.Tbody(rows),
            ], size="sm", className="mt-table mt-2", responsive=True),
        ]))
    return parts


# ---------- Copies ----------

def copies_body(copies, others):
    """
    Transactions in your data twice, and the sets left alone to check by hand.

    Args:
        copies (pd.DataFrame): From core.duplicates.find().
        others (list): From core.duplicates.left_alone().
    """
    parts = []
    if len(copies):
        parts += [
            html.P(f"{_plural(len(copies), 'transaction')} ({fmt.money(copies['amount'].sum())}) are in your data "
                   "twice, from statements that overlap.", className="mb-2"),
            dbc.Table([
                html.Thead(html.Tr([html.Th("Date"), html.Th("Card"), html.Th("Copy"), html.Th("Same as"),
                                    html.Th("Amount", className="text-end")])),
                html.Tbody([
                    html.Tr([html.Td(row.date, className="mt-nowrap"), html.Td(card_label(row.card)),
                             html.Td(row.name), html.Td(row.same_as if row.same_as != row.name else "the same name"),
                             html.Td(fmt.money(row.amount), className="text-end mt-amount")])
                    for row in copies.itertuples(index=False)
                ]),
            ], size="sm", className="mt-table", responsive=True),
            dbc.Button(f"Remove {_plural(len(copies), 'copy', 'copies')}", id="copies-remove", color="primary",
                       outline=True, size="sm"),
        ]
    else:
        parts.append(html.P("Nothing is in your data twice.", className="mb-2"))
    if others:
        parts += [
            html.H3("Check these by hand", className="h6 mt-3"),
            html.P("Same day, amount and card, but the names look like different purchases, so they were left "
                   "alone. If they are different purchases, choose They're different and the set stops showing "
                   "up. If they're one purchase, choose Keep one: you'll see which is kept before anything is "
                   "deleted.", className="text-secondary small"),
            dbc.Table([
                html.Thead(html.Tr([html.Th("Date"), html.Th("Card"), html.Th("Names"),
                                    html.Th("Amount", className="text-end"),
                                    html.Th(html.Span("What they are", className="visually-hidden"))])),
                html.Tbody([
                    html.Tr([html.Td(date, className="mt-nowrap"), html.Td(card_label(card)),
                             html.Td(" / ".join(names)), html.Td(fmt.money(amount), className="text-end mt-amount"),
                             html.Td([
                                 dbc.Button("They're different", color="link", size="sm", className="p-0 me-3",
                                            id={"type": "copies-checked", "key": set_key(date, amount, card)}),
                                 dbc.Button("Keep one", color="link", size="sm", className="p-0",
                                            id={"type": "copies-same", "key": set_key(date, amount, card)}),
                             ], className="text-end mt-nowrap")])
                    for date, amount, card, names in others
                ]),
            ], size="sm", className="mt-table", responsive=True),
        ]
    return parts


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
    ], size="sm", className="mt-table", responsive=True)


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
    learned = (f"Learned from {_plural(summary['transactions'], 'transaction')} you labeled, across "
               f"{_plural(summary['merchants'], 'merchant')}: categories you picked or accepted, your rules' and "
               f"the old CSV's, never its own guesses. It also uses {summary['keywords']} seed keywords"
               + (f" and your {_plural(summary['rules'], 'rule')}." if summary["rules"] else "."))
    if summary["model"]:
        model = f"The model is on, trained on {_plural(summary['model_examples'], 'transaction')}."
    elif not model_installed:
        model = ("The model is off because scikit-learn isn't installed. Your rules, past labels and keywords "
                 "still work.")
    else:
        model = f"The model starts once you've labeled {MIN_EXAMPLES} transactions."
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

def _month_of(period):
    return dt.date.fromisoformat(period + "-01")


def score_now(result):
    """The eating-out score, in words."""
    if result["score"] is None:
        if result["as_of"] is None:
            reason = "import some transactions"
        elif result["period"] is None:
            reason = "it needs a whole month of data"
        else:
            reason = "set a target, or import a few months so it can use your typical month"
        return html.P(f"No score yet: {reason}.", className="mb-0")

    month = _month_of(result["period"])
    what = result["what"]
    target = f"${result['target']:,.0f} target" + (", your typical month" if result["target_source"] == "typical"
                                                     else "")
    details = [f"{what} in {month:%B %Y}: ${result['spent']:,.0f}, against a {target}."]
    if result["prev_score"] is not None:
        before = month.replace(day=1) - dt.timedelta(days=1)
        details.append(f"{before:%B}, against the same target: {result['prev_score']}.")
    hits = result.get("hits") or []
    if len(hits) >= 2:
        details.append(f"At or under the target in {sum(hit for _, hit in hits)} of the last {len(hits)} months.")
    if result["rides"] is not None:
        details.append(f"Rides in {month:%B}: ${result['rides']:,.0f}.")
    if result["so_far"] and result["as_of"]:
        as_of = dt.date.fromisoformat(result["as_of"])
        details.append(f"{what} in {as_of:%B} so far: ${result['so_far']:,.0f}, up to {as_of:%b} {as_of.day}.")
    if result["import_due"]:
        details.append("Last month's statements aren't all in yet, so this is the month before.")
    return html.Div([
        html.Div([html.Span(f"{result['score']}", className="mt-score-value"), html.Span(" out of 10, "),
                  html.Strong(result["label"])]),
        *[html.Div(text, className="text-secondary small") for text in details],
    ])


def score_panel(result, target, editable, broker, sent, demo):
    """The target the score measures against, the latest score, and where it's sent for a gadget."""
    typical = result.get("typical")
    hint = (f"Leave it empty to use your typical month, ${typical:,.0f}." if typical
            else "Leave it empty to use your typical month, once you have a few months of data.")
    parts = [
        html.P("A score from 1 to 10 for a small screen, such as a desk gadget: how last month's eating out "
               "compared with your target. On target is a 7; each 10% under the target gains a point, and each "
               "10% over costs one. Travel, groceries and everything else don't count, and neither do meals on "
               "your trips, so a trip can't skew it.",
               className="text-secondary small"),
        html.Div([
            dbc.Label("Monthly target for eating out", html_for="score-target", className="mb-0 me-2"),
            dbc.InputGroup([dbc.InputGroupText("$"),
                            dbc.Input(id="score-target", type="number", min=0, step=10, value=target,
                                      placeholder=f"{typical:,.0f}" if typical else "", disabled=not editable)],
                           size="sm", className="mt-field", style={"width": "9rem"}),
            dbc.Button("Save", id="score-save", color="primary", outline=True, size="sm", disabled=not editable),
        ], className="d-flex flex-wrap align-items-center gap-2 mb-1"),
        html.P(hint, className="text-secondary small"),
        html.Div(id="score-message", className="small mb-2"),
        html.Div(score_now(result), id="score-now", className="mb-3"),
    ]
    if not demo:
        parts.append(dcc.Loading(html.Div(gadget_status(broker, sent), id="score-sent"), type="dot"))
    return html.Div(parts)


def _local(iso):
    """A stored UTC time, in this computer's time zone, for people."""
    when = dt.datetime.fromisoformat(iso).astimezone()
    return f"{when:%b} {when.day} at {when:%H:%M}"


def gadget_status(broker, sent):
    """
    Where the score is sent for a gadget (core/score_mqtt.py) and how the last
    send went, with a button to send it now.
    """
    if broker is None:
        return html.P([
            "To show it on a desk gadget or phone, even when this computer is off, set up an MQTT broker, "
            "such as a free EMQX Serverless deployment, in ", html.Code(".env"), " (see ", html.Code(".env.example"),
            "). The score is then sent whenever it changes, by ", html.Code("python src/publish_score.py --watch"),
            ". Tuning: ", html.Code("src/config/spending_score.json"), ".",
        ], className="text-secondary small mb-0")
    lines = [html.Span(["Sent to ", html.Code(broker.topic), f" on {broker.host}, as a retained message: "
                        "the gadget gets the latest score whenever it connects."])]
    if not sent:
        lines.append(html.Span("Not sent yet."))
    else:
        if sent.get("sent_at"):
            lines.append(html.Span(f"Last sent {_local(sent['sent_at'])}."))
        if not sent.get("ok"):
            lines.append(html.Span(f"Last try, {_local(sent['tried_at'])}, failed: {sent['error']}",
                                   className="text-danger"))
    return html.Div([
        html.Div([html.Div(line) for line in lines], className="text-secondary small mb-2"),
        dbc.Button("Send now", id="score-send", color="secondary", outline=True, size="sm"),
    ])
