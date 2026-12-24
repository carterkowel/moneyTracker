"""The parts of the Month in review page."""
import dash_bootstrap_components as dbc
import pandas as pd
from dash import dcc, html

from components.links import WHAT_IF_PAGE, merchant_href, review_href
from core import fmt, merchant
from core.db import OTHER_CATEGORY_COLOR
from core.parsers import card_label
from core.plot_theme import paint
from core.review import EVERYTHING_ELSE, NOTE_MAX, rise_text

HIDDEN_ICON = {"aria-hidden": "true"}


def _day(date):
    return f"{date:%b} {date.day}"


def _names(items):
    """['a'] -> 'a'; ['a', 'b', 'c'] -> 'a, b and c'."""
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _tile(label, value, *notes):
    return html.Div([html.Div(label, className="mt-tile-label"), html.Div(value, className="mt-tile-value"), *notes],
                    className="mt-tile")


def _note(*children, tone=""):
    return html.Div(list(children), className=f"mt-tile-note {tone}".strip())


# ---------- The top of the page ----------

def _step(month, available, arrow_first):
    """A link to the month before or after, or its name greyed out when there's no review for it."""
    name = fmt.month_name(month).split()[0]
    text = f"‹ {name}" if arrow_first else f"{name} ›"
    if month in available:
        return dcc.Link(text, href=review_href(month), title=f"Review {fmt.month_name(month)}")
    why = "isn't over yet" if month > available[-1] else "is before your data starts"
    return html.Span(text, className="mt-disabled", title=f"{fmt.month_name(month)} {why}")


def header(month, available, subtitle):
    return html.Div([
        html.Div([
            html.H1(f"{fmt.month_name(month).split()[0]} in review", className="mb-0"),
            html.P(subtitle, className="text-secondary mb-0"),
        ]),
        html.Nav([_step(month - 1, available, True), _step(month + 1, available, False)],
                 className="mt-month-steps", **{"aria-label": "Other months"}),
    ], className="mt-review-head")


def subtitle(month, reach, set_aside):
    """'Nov 1–30, 2026 · 3 cards · travel set aside', saying which cards' data stops early."""
    last = month.end_time
    parts = [f"{month.start_time:%b} 1–{last.day}, {month.year}"]
    if reach:
        short = {card: day for card, day in reach.items() if day < last.normalize() - pd.Timedelta(days=7)}
        text = fmt.plural(len(reach), "card")
        if short:
            text += ": " + "; ".join(f"{card_label(c)} only to {_day(d)}" for c, d in sorted(short.items()))
        parts.append(text)
    if set_aside:
        parts.append(f"{_names(c.lower() for c in set_aside)} set aside")
    return " · ".join(parts)


# ---------- The three tiles ----------

def score_tile(s):
    if s["score"] is None:
        why = ("Set a target on the Settings page, or wait for a month to compare with."
               if s["spent"] is not None else "It counts your Restaurants category, which you don't have.")
        return _tile("Eating-out score", "No score", _note(why))
    filled = s["score"]
    bar = html.Div([html.Span(className="on" if i < filled else "") for i in range(10)], className="mt-score-bar",
                   role="img", **{"aria-label": f"{filled} out of 10"})
    target = fmt.money(s["target"], cents=False)
    whose = f"your {target} target" if s["target_source"] == "set" else f"your typical month, {target}"
    return _tile("Eating-out score",
                 [str(filled), html.Span(f"/ 10 · {s['label']}", className="mt-of")],
                 bar,
                 _note(f"{fmt.money(s['spent'], cents=False)} against {whose}."))


def _change_note(change, typical):
    if change is None:
        return _note("Nothing to compare with yet")
    points = round(change * 100)
    if points == 0:
        return _note(f"About the same as your typical month ({fmt.money(typical, cents=False)})")
    up = points > 0
    return _note(html.I(className=f"bi bi-arrow-{'up' if up else 'down'} me-1", **HIDDEN_ICON),
                 f"{abs(points)}% {'above' if up else 'below'} your typical month ({fmt.money(typical, cents=False)})",
                 tone="mt-bad" if up else "mt-good")


def everyday_tile(total, aside_month, aside_names, trips):
    notes = [_change_note(total.change, total.typical)]
    if round(aside_month) > 0:
        text = f"Plus {fmt.money(aside_month, cents=False)} of {_names(c.lower() for c in aside_names)}"
        if trips:
            text += " (" + "; ".join(
                f"{name}, {_day(first)}–{last.day if first.month == last.month else _day(last)}"
                for name, first, last in trips) + ")"
        notes.append(_note(text + ", not counted here"))
    return _tile("Everyday spending", fmt.money(total.month, cents=False), *notes)


def streak_tile(s, month):
    if s["score"] is None:
        return _tile("Under your eating-out target", "—", _note("Shows once there's a score."))
    hits = s["hits"]
    boxes = html.Div([
        html.Span([html.Span(className="mt-streak-box on" if hit else "mt-streak-box"), f"{m:%b}"[0]])
        for m, hit in hits
    ], className="mt-streak", role="img",
        **{"aria-label": "Under the target in " + (_names(f"{m:%b}" for m, hit in hits if hit)
                                                    if any(h for _, h in hits) else "none of these months")})
    count = sum(hit for _, hit in hits)
    return _tile("Under your eating-out target", f"{count} of {fmt.plural(len(hits), 'month')}", boxes,
                 _note(f"Filled squares are the months at or under it, up to {fmt.month_name(month).split()[0]}"))


# ---------- Compared with your typical month ----------

def _swatch(color):
    return html.Span(className="mt-swatch", style={"background": paint(color)}, **HIDDEN_ICON)


def _typical_cell(line):
    """The typical month's figure; a dash when there are no months before to compare with."""
    if line.typical is None:
        return html.Td("—", className="mt-num text-secondary")
    return html.Td(fmt.money(line.typical, cents=False), className="mt-num")


def _change_cell(line):
    change = line.change
    if change is None:
        new = line.month > 0 and line.typical is not None
        return html.Td("new" if new else "—", className="mt-num text-secondary")
    points = round(change * 100)
    tone = ("mt-bad" if points > 0 else "mt-good" if points < 0 else "") if line.judged else ""
    return html.Td(fmt.percent(change, signed=True), className=f"mt-num {tone}".strip())


def compare_panel(lines, total, month, colors, pairs):
    name = fmt.month_name(month).split()[0]
    body = [
        html.Tr([
            html.Th([_swatch(OTHER_CATEGORY_COLOR if line.name == EVERYTHING_ELSE else colors.get(line.name,
                                                                                                    OTHER_CATEGORY_COLOR)),
                     line.label], scope="row",
                    title=", ".join(line.categories) if line.name == EVERYTHING_ELSE else None),
            html.Td(fmt.money(line.month, cents=False), className="mt-num"),
            _typical_cell(line),
            _change_cell(line),
        ])
        for line in lines
    ]
    if not body:
        body = [html.Tr(html.Td("No everyday spending in these months.", colSpan=4, className="text-secondary"))]
    table = html.Table([
        html.Thead(html.Tr([html.Th("Spending", scope="col"), html.Th(name, scope="col", className="mt-num"),
                            html.Th("Typical month", scope="col", className="mt-num"),
                            html.Th("Change", scope="col", className="mt-num")])),
        html.Tbody(body),
        html.Tfoot(html.Tr([html.Th(total.label, scope="row"),
                            html.Td(fmt.money(total.month, cents=False), className="mt-num"),
                            _typical_cell(total),
                            _change_cell(total)])),
    ], className="mt-data-table")

    sentences = []
    for habit in pairs:
        if habit.share is None:
            continue
        typical = f" (typical {fmt.percent(habit.typical_share)})" if habit.typical_share is not None else ""
        verb = "were" if habit.bad_label.endswith("s") else "was"
        sentences.append(f"{habit.bad_label} {verb} {fmt.percent(habit.share)} of {habit.name.lower()}{typical}.")
    return [
        html.H2("Compared with your typical month", className="mt-panel-title"),
        html.Div(table, className="mt-table-scroll"),
        html.P([" ".join(sentences) + (" " if sentences else ""), dcc.Link("Try a what-if →", href=WHAT_IF_PAGE)],
               className="mt-subtle mt-2 mb-0"),
    ]


# ---------- Worth a look ----------

def _item(title, *text):
    return html.Li([html.Span(title, className="mt-look-title"), *text])


def _place(name):
    return dcc.Link(merchant.display(name), href=merchant_href(name))


def look_panel(look):
    items = []
    if look.rises:
        lines = [f"{merchant.display(r.merchant)}: {rise_text(r)}, from {_day(r.rise[2])}." for r in look.rises]
        items.append(_item("A price went up" if len(lines) == 1 else "Prices went up", " ".join(lines) + " ",
                           dcc.Link("Recurring charges", href="/tools/recurring")))
    if look.new_places:
        links = []
        for i, (name, _) in enumerate(look.new_places):
            links += ([", "] if i else []) + [_place(name)]
        more = look.new_count - len(look.new_places)
        title = f"{fmt.plural(look.new_count, 'place')} you hadn't been to"
        items.append(_item(title, *links, f", and {more} more" if more > 0 else ""))
    if look.biggest:
        b = look.biggest
        items.append(_item("Biggest purchase", f"{fmt.money(b['amount'])} at ", _place(b["name"]),
                           f" ({b['category']}), {_day(b['date'])}"))
    if look.refunds:
        r = look.refunds[0]
        text = f"{merchant.display(r.name)}: {fmt.money(r.amount)} on {_day(r.date)}"
        if r.purchase_date is not None:
            text += f", for a purchase on {_day(r.purchase_date)}"
        text += "."
        if len(look.refunds) > 1:
            rest = look.refunds[1:]
            text += f" Plus {fmt.plural(len(rest), 'more refund')}, {fmt.money(sum(x.amount for x in rest))} in all."
        items.append(_item("A refund came back" if len(look.refunds) == 1 else "Refunds came back", text))
    if look.note:
        items.append(_item("Last month's note to yourself", f"“{look.note}”"))
    return [
        html.H2("Worth a look", className="mt-panel-title"),
        html.Ul(items, className="mt-look") if items else html.P("Nothing stood out this month.",
                                                                  className="text-secondary mb-0"),
    ]


# ---------- Your note for next month ----------

def note_panel(next_month, text, editable):
    name = fmt.month_name(next_month).split()[0]
    return html.Section([
        dcc.Store(id="review-note-month", data=str(next_month)),
        html.Label(f"Your note for {name}", htmlFor="review-note", className="mt-panel-title d-block"),
        dcc.Textarea(id="review-note", value=text or "", maxLength=NOTE_MAX, rows=3, disabled=not editable,
                     placeholder="Something to try next month, such as cooking on Sundays",
                     className="form-control mt-note-input"),
        html.Div([
            dbc.Button("Save note", id="review-note-save", color="primary", outline=True, size="sm",
                       disabled=not editable),
            html.Span(id="review-note-status", className="mt-subtle", role="status"),
            html.Span(f"{name}'s review shows it back to you.", className="mt-subtle"),
        ], className="mt-note-actions"),
    ], className="mt-panel")
