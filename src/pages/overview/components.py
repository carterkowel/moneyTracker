"""The parts of the Overview page."""
from urllib.parse import urlencode

import dash_bootstrap_components as dbc
import pandas as pd
from dash import dcc, html

from core import fmt, merchant
from core.overview import ALL, NEEDS, WANTS
from core.parsers import card_label
from core.plot_theme import NECESSITY_COLORS, NEUTRAL, paint

GROUPS = [
    {"label": "Category", "value": "Category"},
    {"label": "Need or want", "value": "Necessity"},
    {"label": "Card", "value": "Card"},
]
GROUP_COLUMN = {"Category": "Category", "Necessity": "Need or want", "Card": "Card"}
GROUP_TITLE = {"Category": "By category", "Necessity": "Needs and wants", "Card": "By card"}
NOT_SORTED = "Not sorted"  # how the Unknown need/want reads
DETAIL_LIMIT = 200
REVIEW_LINK = "/transactions?view=review"
HIDDEN_ICON = {"aria-hidden": "true"}


def series_name(group, value):
    """A series' name for people: a card's name, not its id."""
    if group == "Card":
        return card_label(value)
    if group == "Necessity" and value not in (NEEDS, WANTS):
        return NOT_SORTED
    return value


def transactions_link(search):
    """The Transactions page with its search box filled in."""
    return "/transactions?" + urlencode({"q": search})


# ---------- Filters ----------

def _field(label, control, wide=False):
    return html.Div([html.Div(label, className="mt-label"), control],
                    className="mt-field-wide" if wide else "mt-field")


def filter_controls(cards, category_names):
    """The card, category and group-by dropdowns, next to the period control."""
    card_options = [{"label": "All cards", "value": ALL}] + [{"label": card_label(c), "value": c} for c in cards]
    category_options = (
        [{"label": "All categories", "value": ALL}, {"label": "Needs only", "value": NEEDS},
         {"label": "Wants only", "value": WANTS}]
        + [{"label": name, "value": name} for name in category_names]
    )
    return [
        _field("Cards", dcc.Dropdown(id="ov-card", options=card_options, value=ALL, clearable=False)),
        _field("Categories", dcc.Dropdown(id="ov-category", options=category_options, value=ALL,
                                          clearable=False), wide=True),
        _field("Group by", dcc.Dropdown(id="ov-group", options=GROUPS, value="Category", clearable=False)),
    ]


# ---------- The figures across the top ----------

def _tile(label, value, *notes):
    return html.Div([
        html.Div(label, className="mt-tile-label"),
        html.Div(value, className="mt-tile-value"),
        *notes,
    ], className="mt-tile")


def _note(*children, tone=""):
    return html.Div(list(children), className=f"mt-tile-note {tone}".strip())


def change_note(change):
    """'16% below your typical month', with an arrow; spending less reads as good."""
    if change is None:
        return _note("Nothing to compare with yet")
    points = round(change * 100)
    if points == 0:
        return _note("About the same as your typical month")
    up = points > 0
    return _note(
        html.I(className=f"bi bi-arrow-{'up' if up else 'down'} me-1", **HIDDEN_ICON),
        f"{abs(points)}% {'above' if up else 'below'} your typical month",
        tone="mt-bad" if up else "mt-good",
    )


def _names(categories):
    """['Travel'] -> 'travel'; two or more joined with 'and'."""
    names = [c.lower() for c in categories]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def split_bar(needs, wants):
    """A thin bar in two parts: needs, then wants. A part with nothing in it draws nothing."""
    whole = needs + wants
    parts = [(name, amount) for name, amount in [(NEEDS, needs), (WANTS, wants)] if amount > 0]
    label = ", ".join(f"{name} {fmt.percent(amount / whole)}" for name, amount in parts)
    return html.Div(
        [html.Span(style={"flexGrow": amount, "background": paint(NECESSITY_COLORS[name])}) for name, amount in parts],
        className="mt-split", role="img", **{"aria-label": label},
    )


def headline_tiles(h, review_count, data_end):
    """
    Args:
        h (core.overview.Headline): The figures.
        review_count (int): Transactions waiting for review, across all your data.
        data_end (pd.Timestamp): The date of your latest transaction.
    """
    month = fmt.month_name(h.month)
    if h.month_over:
        notes = [change_note(h.typical_change)]
        if h.set_aside and round(h.set_aside_month) > 0:
            notes.append(_note(f"Not counting {fmt.money(h.set_aside_month, cents=False)} of {_names(h.set_aside)}"))
        spent = _tile(f"Spent in {month}", fmt.money(h.everyday, cents=False), *notes)
    else:
        spent = _tile(f"Spent so far in {month}", fmt.money(h.month_total, cents=False),
                      _note(f"Your data runs to {data_end:%b} {data_end.day}"))

    first, last = h.average_months[0], h.average_months[-1]
    span = fmt.month_name(first, short=True) if first == last else \
        f"{fmt.month_name(first, short=True)} – {fmt.month_name(last, short=True)}"
    notes = [_note(f"The middle month of {span}, {fmt.plural(len(h.average_months), 'month')}")]
    if h.set_aside:
        notes.append(_note(f"Without {_names(h.set_aside)}, which averages "
                           f"{fmt.money(h.set_aside_average, cents=False)} a month"))
    average = _tile("Typical month", fmt.money(h.typical, cents=False), *notes)

    sorted_total = h.needs + h.wants
    if sorted_total > 0:
        notes = [split_bar(h.needs, h.wants),
                 _note(f"Needs {fmt.money(h.needs, cents=False)} · Wants {fmt.money(h.wants, cents=False)}")]
        if round(h.unsorted) > 0:
            notes.append(_note(f"Plus {fmt.money(h.unsorted, cents=False)} not sorted yet"))
        split = _tile("Needs and wants",
                      f"{fmt.percent(h.needs / sorted_total)} · {fmt.percent(h.wants / sorted_total)}", *notes)
    else:
        split = _tile("Needs and wants", "None yet", _note("Nothing here is sorted into needs or wants"))

    if review_count:
        action = dcc.Link(["Review them", html.I(className="bi bi-arrow-right ms-1", **HIDDEN_ICON)],
                          href=REVIEW_LINK, className="mt-tile-link")
    else:
        action = _note("Nothing waiting")
    review = _tile("To review", f"{review_count:,}", action)

    return [spent, average, split, review]


# ---------- Habits ----------

SHARE_NOTICED = 3  # percentage points from typical before the share reads as up or down


def _spark(habit, color):
    """The bad one's share of both, month by month: small columns, with your typical share as a line."""
    label = habit.bad_label.lower()
    bars, said = [], []
    for month, good, bad in habit.trend:
        whole = good + bad
        name = fmt.month_name(month, short=True)
        if whole > 0:
            share = bad / whole
            said.append(f"{name} {fmt.percent(share)}")
            bars.append(html.Span(className="mt-spark-bar", style={"height": f"{share * 100:.1f}%", "background": paint(color)},
                                  title=f"{name}: {fmt.percent(share)} {label} "
                                        f"({fmt.money(bad, cents=False)} of {fmt.money(whole, cents=False)})"))
        else:
            said.append(f"{name} none")
            bars.append(html.Span(className="mt-spark-bar mt-spark-empty", title=f"{name}: nothing in either"))
    if habit.typical_share is not None:
        bars.append(html.Span(className="mt-spark-typical", style={"bottom": f"{habit.typical_share * 100:.1f}%"}))
    return html.Div([
        html.Div(bars, className="mt-spark", role="img",
                 **{"aria-label": f"Share on {label} by month: {', '.join(said)}"}),
        html.Div(f"Share on {label}, month by month. The line is your typical share.", className="mt-subtle"),
    ], className="mt-spark-box")


def _habit(habit, colors):
    good_color = colors.get(habit.good_category, NEUTRAL)
    bad_color = colors.get(habit.bad_category, NEUTRAL)
    share, typical = habit.share, habit.typical_share
    if share is None:
        verdict = html.Span("Nothing in either", className="mt-habit-share")
    else:
        points = round((share - typical) * 100) if typical is not None else 0
        tone, arrow = ("mt-bad", "up") if points >= SHARE_NOTICED else \
            ("mt-good", "down") if points <= -SHARE_NOTICED else ("", None)
        verdict = html.Span([
            html.I(className=f"bi bi-arrow-{arrow} me-1", **HIDDEN_ICON) if arrow else None,
            f"{fmt.percent(share)} {habit.bad_label.lower()}",
        ], className=f"mt-habit-share {tone}".strip())

    parts = [(habit.good_label, habit.good, good_color), (habit.bad_label, habit.bad, bad_color)]
    bar = html.Div(
        [html.Span(style={"flexGrow": amount, "background": paint(color)}) for _, amount, color in parts if amount > 0],
        className="mt-split mt-habit-bar", role="img",
        **{"aria-label": ", ".join(f"{name} {fmt.money(amount, cents=False)}" for name, amount, _ in parts)},
    )
    key = html.Div([
        html.Span([_swatch(good_color), f"{habit.good_label} {fmt.money(habit.good, cents=False)}",
                   html.Span(f" · typical {fmt.money(habit.typical_good, cents=False)}", className="mt-subtle")]),
        html.Span([_swatch(bad_color), f"{habit.bad_label} {fmt.money(habit.bad, cents=False)}",
                   html.Span(f" · typical {fmt.money(habit.typical_bad, cents=False)}", className="mt-subtle")]),
    ], className="mt-habit-key")

    return html.Div([
        html.Div([
            html.H3(habit.name, className="mt-habit-name"),
            verdict,
            html.Span(f"typical {fmt.percent(typical)}" if typical is not None else "", className="mt-subtle"),
        ], className="mt-habit-head"),
        html.Div([html.Div([bar, key], className="mt-habit-main"), _spark(habit, bad_color)],
                 className="mt-habit-body"),
    ], className="mt-habit")


def habits_panel(items, month, colors):
    """
    Each pair of categories in config/habits.json, in the headline month
    against your typical month.

    Args:
        items (list[core.overview.Habit]): The pairs.
        month (pd.Period): The headline month.
        colors (dict): Category -> color.
    """
    if not items:
        return []
    return [
        html.Div([
            html.H2("Habits", className="mt-panel-title"),
            html.Span(f"{fmt.month_name(month)}, against your typical month", className="mt-subtle"),
        ], className="mt-panel-head"),
        *[_habit(item, colors) for item in items],
    ]


# ---------- Budgets ----------

def _budget_meter(value, limit, mark, color, label):
    """A thin bar: `value` filled in the category's color, against `limit`, with a tick at `mark`."""
    scale = max(limit, value, 0.01)
    return html.Div([
        html.Div(className="mt-meter-fill", style={"width": f"{value / scale * 100:.1f}%", "background": paint(color)}),
        html.Div(className="mt-meter-target", style={"left": f"calc({mark / scale * 100:.1f}% - 1px)"}),
    ], className="mt-meter-track mt-budget-track", role="img", **{"aria-label": label})


def _status(text, tone, icon):
    return html.Span([html.I(className=f"bi bi-{icon} me-1", **HIDDEN_ICON), text], className=f"mt-nowrap {tone}")


def _month_status(item):
    left = round(item.left)
    if left < 0:
        return _status(f"{fmt.money(-left, cents=False)} over", "mt-bad", "exclamation-circle")
    if left == 0:
        return _status("On budget", "mt-good", "check2")
    return _status(f"{fmt.money(left, cents=False)} left", "mt-good", "check2")


def _pace_status(item):
    if item.current > item.budget:
        return _status(f"{fmt.money(item.current - item.budget, cents=False)} over", "mt-bad", "exclamation-circle")
    gap = round(item.current - item.pace)
    if gap > 0:
        return _status(f"{fmt.money(gap, cents=False)} ahead of pace", "mt-warn", "arrow-up")
    return _status("On pace" if gap == 0 else f"{fmt.money(-gap, cents=False)} under pace", "mt-good", "check2")


def _budget_line(when, value, limit, mark, color, aria, status):
    return [
        html.Div(when, className="mt-budget-when"),
        _budget_meter(value, limit, mark, color, aria),
        html.Div(fmt.money(value, cents=False), className="mt-budget-value"),
        html.Div(status, className="mt-budget-status"),
    ]


def budgets_prompt():
    """In place of the budgets while no category has one."""
    return [
        html.Div(html.H2("Budgets", className="mt-panel-title"), className="mt-panel-head"),
        html.P(["No budgets yet. Give a category a monthly budget in ", dcc.Link("Settings", href="/settings"),
                " and this shows each month against it, and how the month after is pacing."],
               className="text-secondary mb-0"),
    ]


def budgets_panel(items, month, current, data_end):
    """
    Each category with a budget: the headline month against it, and the
    month after so far against its pace.

    Args:
        items (list[core.budgets.Budget]): The budgets.
        month (pd.Period): The headline month.
        current (pd.Period): The month after, if your data reaches into it, else None.
        data_end (pd.Timestamp): The date of your latest transaction.
    """
    if not items:
        return []
    short = fmt.month_name(month, short=True)
    so_far = None
    if current is not None:
        so_far = fmt.month_name(current, short=True).split()[0] + (f" 1–{data_end.day}" if data_end.day > 1 else " 1")
    cells = []  # one grid for every category, so their bars line up
    for item in items:
        budget = fmt.money(item.budget, cents=False)
        cells.append(html.Div([_swatch(item.color), html.Span(item.category, className="mt-strong"),
                               html.Span(f"{budget} a month", className="mt-subtle")], className="mt-budget-head"))
        cells += _budget_line(short, item.spent, item.budget, item.budget, item.color,
                              f"{short}: {fmt.money(item.spent, cents=False)} of {budget}", _month_status(item))
        if so_far:
            cells += _budget_line(so_far, item.current, item.budget, item.pace, item.color,
                                  f"{so_far}: {fmt.money(item.current, cents=False)}; the pace for those days is "
                                  f"{fmt.money(item.pace, cents=False)}", _pace_status(item))

    note = []
    if so_far:
        note.append(f"The tick in {so_far} is the pace: the share of the budget those days get if spending is "
                    "even across the month. ")
    note += ["Budgets are set with each category in ", dcc.Link("Settings", href="/settings"), "."]
    return [
        html.Div([
            html.H2("Budgets", className="mt-panel-title"),
            html.Span(fmt.month_name(month) + (", and the month so far" if so_far else ""), className="mt-subtle"),
        ], className="mt-panel-head"),
        html.Div(cells, className="mt-budget-lines"),
        html.P(note, className="mt-subtle mt-3 mb-0"),
    ]


# ---------- Eating out ----------

def _count(value):
    return "–" if value is None else f"{round(value):,}"


def _share(value):
    return "–" if value is None else fmt.percent(value)


def _dollars(value):
    return "–" if value is None else fmt.money(value, cents=False)


def _with_share(count, share):
    return f"{_count(count)} · {_share(share)}" if count else "none"


def _eating_rows(e):
    now, usual = e.now, e.typical
    big = fmt.money(e.big_meal, cents=False)
    return [
        ("Spent", _dollars(now.spent), _dollars(usual.spent), None),
        ("Visits", _count(now.visits), _count(usual.visits), None),
        ("Per visit", _dollars(now.average), _dollars(usual.average), None),
        (f"Over {big}", _with_share(now.big, now.big_share), _with_share(usual.big, usual.big_share),
         f"Meals over {big}, and their share of what you spent"),
        ("Weekends", _share(now.weekend_share), _share(usual.weekend_share), "Share spent on Saturdays and Sundays"),
        ("Delivery", f"{_dollars(now.delivery)} · {_count(now.delivery_orders)}",
         f"{_dollars(usual.delivery)} · {_count(usual.delivery_orders)}", "Spent on delivery apps, and orders"),
        ("New places", _count(now.new_places), _count(usual.new_places), "Places you hadn't been to before"),
    ]


def eating_out_panel(e):
    """
    What's behind the headline month's eating out, against your typical month.

    Args:
        e (core.eating_out.EatingOut): The figures, or None to show nothing.
    """
    if e is None or (e.now.visits == 0 and not e.typical.visits):
        return []
    short = fmt.month_name(e.month, short=True)
    body = html.Tbody([
        html.Tr([html.Th(label, scope="row", title=hint), html.Td(now, className="mt-num"),
                 html.Td(usual, className="mt-num text-secondary")])
        for label, now, usual, hint in _eating_rows(e)
    ])
    notes = []
    if e.favourites:
        notes.append(html.Div(["Most visits: ", ", ".join(
            f"{merchant.display(name)} ({visits})" for name, visits, _ in e.favourites)]))
    if e.new_names:
        notes.append(html.Div(["New: ", ", ".join(merchant.display(name) for name in e.new_names)
                               + (" and more" if e.now.new_places > len(e.new_names) else "")]))
    if e.trip_meals:
        notes.append(html.Div(f"Not counting {fmt.plural(e.trip_meals, 'meal')} "
                              f"({fmt.money(e.trip_total, cents=False)}) on trips."))
    return [
        html.Div([
            html.H2("Eating out", className="mt-panel-title"),
            html.Span(f"{fmt.month_name(e.month)}, against your typical month", className="mt-subtle"),
        ], className="mt-panel-head"),
        html.Div(html.Table([
            html.Thead(html.Tr([html.Th(e.category, scope="col"), html.Th(short, scope="col", className="mt-num"),
                                html.Th("Typical", scope="col", className="mt-num")])),
            body,
        ], className="mt-data-table"), className="mt-table-scroll"),
        html.Div(notes, className="mt-subtle mt-2") if notes else None,
    ]


# ---------- Tables ----------

def _drill(kind, value, children, keyed=False):
    """A name you can click to list its transactions. keyed: it starts with a color swatch."""
    return html.Button(children, id={"type": "ov-drill", "kind": kind, "value": value},
                       className="mt-link-button mt-keyed" if keyed else "mt-link-button", type="button")


def _swatch(color):
    return html.Span(className="mt-swatch", style={"background": paint(color)}, **HIDDEN_ICON)


def _change_cell(change, in_month, judged=True):
    """The change against the average. judged: color it, red for more and green for less."""
    if change is None:
        return html.Td("new", className="mt-num text-secondary")
    if in_month == 0:
        return html.Td("none", className="mt-num text-secondary")
    points = round(change * 100)
    tone = "mt-bad" if points > 0 else "mt-good" if points < 0 else ""
    return html.Td(fmt.percent(change, signed=True), className=f"mt-num {tone if judged else ''}".strip())


def group_table(table, group, month, colors, total, unjudged=()):
    """
    The table under the chart, and its text version: per series, the
    average month, the latest month and the change.

    Args:
        table (pd.DataFrame): From core.overview.group_table.
        group (str): What the series are.
        month (pd.Period): The latest month that's over.
        colors (dict): Series -> color, as in the chart.
        total (core.overview.Headline): For the total row.
        unjudged: Series whose changes aren't colored good or bad, such as
            needs: more on transit isn't a bad sign.
    """
    month_label = fmt.month_name(month, short=True)
    head = html.Thead(html.Tr([
        html.Th(GROUP_COLUMN[group], scope="col"),
        html.Th("Avg / month", scope="col", className="mt-num"),
        html.Th(month_label, scope="col", className="mt-num"),
        html.Th("vs average", scope="col", className="mt-num"),
    ]))
    body = html.Tbody([
        html.Tr([
            html.Th(_drill("group", row.name, [_swatch(colors[row.name]), series_name(group, row.name)],
                           keyed=True), scope="row"),
            html.Td(fmt.money(row.average, cents=False), className="mt-num"),
            html.Td(fmt.money(row.month, cents=False), className="mt-num"),
            _change_cell(row.change, row.month, judged=row.name not in unjudged),
        ])
        for row in table.itertuples(index=False)
    ])
    foot = html.Tfoot(html.Tr([
        html.Th("Total", scope="row"),
        html.Td(fmt.money(total.average, cents=False), className="mt-num"),
        html.Td(fmt.money(total.month_total, cents=False), className="mt-num"),
        _change_cell(total.change, total.month_total),
    ]))
    return [
        html.H2(GROUP_TITLE[group], className="mt-panel-title"),
        html.Div(html.Table([head, body, foot], className="mt-data-table"), className="mt-table-scroll"),
    ]


def merchants_table(top, span):
    """Where the most money went in the period."""
    if top.empty:
        rows = [html.Tr(html.Td("No purchases in this period.", colSpan=3, className="text-secondary"))]
    else:
        rows = [
            html.Tr([
                html.Th(_drill("merchant", row.merchant, [
                    html.Span(merchant.display(row.merchant), className="d-block"),
                    html.Span(row.category, className="mt-subtle d-block"),
                ]), scope="row"),
                html.Td(f"{row.purchases:,}", className="mt-num"),
                html.Td(fmt.money(row.total, cents=False), className="mt-num"),
            ])
            for row in top.itertuples(index=False)
        ]
    return [
        html.H2(f"Top merchants, {span}", className="mt-panel-title"),
        html.Div(html.Table([
            html.Thead(html.Tr([
                html.Th("Merchant", scope="col"),
                html.Th("Purchases", scope="col", className="mt-num"),
                html.Th("Total", scope="col", className="mt-num"),
            ])),
            html.Tbody(rows),
        ], className="mt-data-table"), className="mt-table-scroll"),
    ]


# ---------- The list that opens on a click ----------

def detail_dialog():
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle(id="ov-detail-title")),
        dbc.ModalBody(id="ov-detail-body"),
    ], id="ov-detail", size="lg", scrollable=True, is_open=False)


def _category_cell(row):
    """
    The category, with what it was and the trip for spending a trip counts
    as travel, and a word for part of a split transaction.
    """
    notes = []
    trip = getattr(row, "Trip", None)
    if isinstance(trip, str):
        notes.append(f"{row.MovedFrom}, on {trip}")
    if pd.notna(getattr(row, "Part", None)):
        notes.append("Part of a split")
    return [row.Category, *(html.Span(note, className="mt-subtle d-block") for note in notes)] if notes \
        else row.Category


def detail_body(rows, search):
    """
    The transactions behind a number, newest first.

    Args:
        rows (pd.DataFrame): The transactions.
        search (str): What to search the Transactions page for, to change them there.
    """
    shown = rows.sort_values(["Date", "id"], ascending=False).head(DETAIL_LIMIT)
    table = html.Table([
        html.Thead(html.Tr([
            html.Th("Date", scope="col"), html.Th("Merchant", scope="col"), html.Th("Card", scope="col"),
            html.Th("Category", scope="col"), html.Th("Amount", scope="col", className="mt-num"),
        ])),
        html.Tbody([
            html.Tr([
                html.Td(f"{row.Date:%b %d, %Y}", className="mt-nowrap"),
                html.Td(merchant.display(row.Merchant) if isinstance(row.Merchant, str) and row.Merchant
                        else row.Description, title=row.Description),
                html.Td(card_label(row.Card), className="mt-nowrap"),
                html.Td(_category_cell(row)),
                html.Td(fmt.money(row.Amount), className="mt-num"),
            ])
            for row in shown.itertuples(index=False)
        ]),
    ], className="mt-data-table")

    count = rows["id"].nunique() if "id" in rows else len(rows)  # a split one has a row per part
    summary = f"{fmt.plural(count, 'transaction')} · {fmt.money(rows['Amount'].sum())}"
    if len(rows) > DETAIL_LIMIT:
        summary += f". Showing the latest {DETAIL_LIMIT}."
    return [
        html.P(summary, className="text-secondary"),
        html.Div(table, className="mt-table-scroll"),
        html.P(dcc.Link(f"Search Transactions for “{search}”", href=transactions_link(search)),
               className="mt-2 mb-0"),
    ]
