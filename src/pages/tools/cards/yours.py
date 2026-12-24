"""
Your cards in use: which card you hold to use for each kind of spending,
and what paying with another one cost you (core/cards/wallet.py).
"""
import datetime as dt
from collections import Counter

import dash
from dash import Input, Output, callback, dcc, html

from components.links import merchant_href
from components.page_tabs import CARDS, page_tabs
from components.period_filter import period_filter, period_ids, recent_preset
from core import fmt, merchant, repo
from core.cards import catalog as card_catalog
from core.cards import wallet
from core.overview import ended
from core.periods import filter_period
from .components import names, rate, top_kinds

dash.register_page(__name__, path="/tools/cards/yours", title="Your cards in use")

PERIOD = period_ids("wallet")
HIDDEN_ICON = {"aria-hidden": "true"}
PER = {"month": "a month", "year": "a year"}
LISTED = 50     # purchases listed under each row of what you missed, latest first
WIDE = "d-none d-sm-table-cell"  # a column a phone leaves out
PLACES = 3      # places named in a row's summary when there are more than PLACES + 1


def layout(**kwargs):
    """Built on every visit, so the period offers the latest years."""
    dates = repo.load_transactions()["Date"]
    head = [
        page_tabs(CARDS, "/tools/cards/yours", "Card comparison"),
        html.Div([
            html.H1("Your cards in use", className="mb-0"),
            html.P("Which of your cards to use for each kind of spending, and what paying with another one cost.",
                   className="text-secondary mb-0"),
        ], className="mb-3"),
    ]
    if not dates.notna().any():
        return html.Div([*head, html.P(["No transactions yet. ", dcc.Link("Import a statement", href="/import"),
                                        " to get started."], className="text-secondary")])
    return html.Div([
        *head,
        html.Div(period_filter("wallet", dates, default=recent_preset(dates)), className="mt-filter-row"),
        html.Div(id="wallet-body"),
    ])


# ---------- The parts ----------

def _kind(key, catalog):
    return catalog.by_key[key].name


def _tile(label, value, *notes):
    return html.Div([html.Div(label, className="mt-tile-label"), html.Div(value, className="mt-tile-value"),
                     *(html.Div(n, className="mt-tile-note") for n in notes)], className="mt-tile")


def guide_panel(w, catalog, span):
    """Which card to use: the exceptions first, then the card for everything else, then any card it never picks."""
    rows = []
    primary = w.primary
    # Kinds on one card at one rate go in one row; a cap they share is for all of them together
    groups = {}
    for use in w.uses:
        if use.card.id != primary.id:
            groups.setdefault((use.card.id, use.rate, use.cap, use.per), []).append(use)
    for (_, pct, cap, per), uses in groups.items():
        card = uses[0].card
        # A kind inside another on the same row goes without saying: Sobeys-family stores beside Groceries
        shown = top_kinds([u.key for u in uses], catalog)
        label = names(shown, catalog)
        note = ""
        if cap is not None:
            label += f", up to {fmt.money(cap, cents=False)} {PER.get(per, 'a year')}"
            label += " together" if len(shown) > 1 else ""
            past = f"Past {fmt.money(cap, cents=False)}"
            then = {}  # (card, rate) past the cap -> the kinds that go there
            for u in uses:
                then.setdefault((u.then.short if u.then is not None else card.short, u.then_rate), []).append(u.key)
            if len(then) == 1:
                (name, then_rate), = then
                note = (f"{past}, switch to {name} ({rate(then_rate)})." if name != card.short else
                        f"{past}, it earns {rate(then_rate)}.")
            elif len({name for name, _ in then}) == 1:
                name = next(iter(then))[0]
                note = (f"{past}, " + ("it earns " if name == card.short else f"switch to {name}: ") + ", ".join(
                    f"{rate(then_rate)} on {names(top_kinds(keys, catalog), catalog, lower=True)}"
                    for (_, then_rate), keys in then.items()) + ".")
            else:
                note = f"{past}: " + "; ".join(f"{names(top_kinds(keys, catalog), catalog, lower=True)} on {name}"
                                               f" ({rate(then_rate)})" for (name, then_rate), keys in then.items()) + "."
        # A store that doesn't take one of your cards: say why it's on this one
        picky = [catalog.by_key[k] for k in shown
                 if not all(catalog.by_key[k].takes_card(held) for held in w.held)]
        if picky:
            why = (picky[0].note + "." if len(picky) == 1 else
                   " ".join(f"{c.name}: {c.note}." for c in picky))
            note = f"{note} {why}".strip()
        rows.append((label, card.short, f"{rate(pct)} back", note))

    extras = {}  # rate -> kinds the card for everything else is also best for, past its base rate
    for u in w.uses:
        if u.card.id == primary.id and u.rate > primary.base:
            extras.setdefault(u.rate, []).append(u.key)
    rows.append(("Everything else", primary.short, f"{rate(primary.base)} back",
                 "Also best for " + _and(f"{names(top_kinds(keys, catalog), catalog, lower=True)} at {rate(pct)}"
                                         for pct, keys in extras.items()) + "." if extras else ""))
    used = {u.card.id for u in w.uses} | {primary.id}
    for card in w.held:
        if card.id not in used:
            rows.append(("Keep as a backup", card.short, "",
                         "On your spending, it never earns more than the cards above."))

    table = html.Table([
        html.Thead(html.Tr([html.Th("Spending", scope="col"), html.Th("Card", scope="col"),
                            html.Th("Earns", scope="col"), html.Th("", scope="col")])),
        html.Tbody([html.Tr([html.Th(label, scope="row"), html.Td(card, className="mt-strong"),
                             html.Td(earns, className="mt-nowrap"), html.Td(note, className="mt-subtle")])
                    for label, card, earns, note in rows]),
    ], className="mt-data-table")
    return html.Section([
        html.H2("Which card to use", className="mt-panel-title"),
        html.P(f"From your purchases {span}, and the cards you hold. Rates from the card catalog, "
               f"checked {_checked(catalog)}.", className="mt-subtle mb-2"),
        html.Div(table, className="mt-table-scroll"),
    ], className="mt-panel")


def _and(items):
    """['a'] -> 'a'; ['a', 'b', 'c'] -> 'a, b and c'."""
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _places(purchases):
    """'Pho Hoa, Uber Eats and 3 other places': where they were, the most purchases first."""
    counts = Counter(p.name for p in purchases)
    names = [merchant.display(n) for n in sorted(counts, key=lambda n: (-counts[n], n))]
    if len(names) > PLACES + 1:
        names = names[:PLACES] + [f"{len(names) - PLACES} other places"]
    return _and(names)


def _cents(amount):
    return "under $0.01" if amount < 0.005 else fmt.money(amount)


def purchases_list(m, label, used, better):
    """The purchases behind one row of what you missed, latest first, in a section you open."""
    latest = list(reversed(m.purchases))
    shown = latest[:LISTED]
    table = html.Table([
        html.Caption(f"{label}: purchases on {used.short} that would have earned more on {better.short}",
                     className="visually-hidden"),
        html.Thead(html.Tr([html.Th("Date", scope="col"), html.Th("Where", scope="col"),
                            html.Th("Amount", scope="col", className="mt-num"),
                            html.Th("Missed", scope="col", className="mt-num")])),
        html.Tbody([html.Tr([
            html.Td(f"{p.date:%b} {p.date.day}, {p.date.year}", className="mt-nowrap"),
            html.Td(dcc.Link(merchant.display(p.name), href=merchant_href(p.name))),
            html.Td(fmt.money(p.amount), className="mt-num"),
            html.Td(_cents(p.missed), className="mt-num"),
        ]) for p in shown]),
    ], className="mt-data-table mt-purchases")
    return html.Details([
        html.Summary(f"{fmt.plural(m.count, 'purchase')} at {_places(m.purchases)}"),
        html.Div(table, className="mt-table-scroll"),
        html.P(f"The latest {len(shown)} of {m.count:,}.", className="mt-subtle mb-1")
        if len(latest) > len(shown) else None,
    ])


def missed_table(w, catalog):
    cards = {card.id: card for card in w.held}
    body = []
    for m in w.missed:
        used, better = cards[m.used], cards[m.better]
        label = _kind(m.key, catalog) + (", past the cap" if m.past_cap else "")
        body.append(html.Tr([
            html.Th(label, scope="row"),
            html.Td(f"{used.short} · {rate(wallet.rate_for(used, m.key, catalog, past_cap=m.past_cap))}"),
            html.Td(f"{better.short} · {rate(wallet.rate_for(better, m.key, catalog))}"),
            html.Td(fmt.money(m.spent), className=f"mt-num {WIDE}"),
            html.Td(fmt.money(m.missed), className="mt-num"),
        ], className="mt-has-purchases"))
        body.append(html.Tr(html.Td(purchases_list(m, label, used, better), colSpan=5),
                            className="mt-purchases-row"))
    return html.Table([
        html.Thead(html.Tr([html.Th("Spending", scope="col"), html.Th("Card you used", scope="col"),
                            html.Th("Better card", scope="col"), html.Th("Spent", scope="col", className=f"mt-num {WIDE}"),
                            html.Th("Missed", scope="col", className="mt-num")])),
        html.Tbody(body),
        html.Tfoot(html.Tr([html.Th("Total", scope="row", colSpan=3),
                            html.Td(fmt.money(sum(m.spent for m in w.missed)), className=f"mt-num {WIDE}"),
                            html.Td(fmt.money(w.total_missed), className="mt-num")])),
    ], className="mt-data-table")


def _checked(catalog):
    """The catalog's last check, as 'Dec 13, 2026'."""
    try:
        day = dt.date.fromisoformat(catalog.last_checked)
    except (TypeError, ValueError):
        return catalog.last_checked
    return f"{day:%b} {day.day}, {day.year}"


def cap_notes(w, catalog):
    """A note on each cap the guide relies on, or that you went past."""
    relied = {(u.card.id, u.cap) for u in w.uses if u.cap is not None}
    notes = []
    for c in w.caps:
        if (c.card.id, c.cap) not in relied and not c.months_over:
            continue
        per = PER.get(c.per, "a year")
        text = (f"{c.card.short}'s {rate(c.rate)} stops at {fmt.money(c.cap, cents=False)} of "
                f"{names(top_kinds(c.keys, catalog), catalog, lower=True)} {per}.")
        if c.per == "month":
            over = sorted({m for m, _ in c.months_over})
            if not over:
                text += f" You stayed under it in all {fmt.plural(c.months, 'month')}."
            else:
                day = max(d for _, d in c.months_over)
                text += (f" You went past it in {len(over)} of {fmt.plural(c.months, 'month')}, most recently on "
                         f"{day:%b} {day.day}, {day.year}; past it, the guide switches cards.")
        elif c.months_over:
            day = max(d for _, d in c.months_over)
            text += f" You went past it on {day:%b} {day.day}, {day.year}."
        notes.append(html.Li(text))
    return notes


def wallet_view(w, months, catalog):
    span = fmt.month_range(months)
    n = len(months)
    count = sum(m.count for m in w.missed)
    per_year = w.total_missed * 12 / n if n else 0.0
    tiles = html.Section([
        _tile(f"Missed in {'this month' if n == 1 else f'these {n} months'}", fmt.money(w.total_missed),
              f"About {fmt.money(per_year, cents=False)} a year",
              f"From {fmt.plural(count, 'purchase')} on a card that earns less" if count else
              "You used the best card every time"),
        _tile("Your cards earned", fmt.money(w.earned),
              f"On {fmt.money(w.spent, cents=False)} of purchases, "
              f"{rate(round(w.earned / w.spent * 100, 2)) if w.spent else '0%'} back"),
        _tile("The guide's way", fmt.money(w.best), "Each purchase on the card that earns the most on it"),
    ], className="mt-tiles", **{"aria-label": "Summary"})

    missed = html.Section([
        html.H2("Where another card would have earned more", className="mt-panel-title"),
        html.Div(missed_table(w, catalog), className="mt-table-scroll") if w.missed else
        html.P("Nowhere: every purchase was on the card that earns the most on it.", className="text-secondary mb-0"),
    ], className="mt-panel")

    notes = cap_notes(w, catalog)
    if w.unknown > 0.005:
        notes.append(html.Li(f"{fmt.money(w.unknown)} of purchases on cards that aren't in the card catalog "
                             "aren't counted."))
    notes.append(html.Li("Refunds aren't counted. Caps are counted month by month or by calendar year, the way the "
                         "bank counts them, and points at the value the card comparison uses."))
    return [
        guide_panel(w, catalog, span),
        tiles,
        missed,
        html.Ul(notes, className="mt-footnote mt-notes"),
        html.P(f"Rates last checked {_checked(catalog)}. Confirm them on each issuer's site before changing how "
               "you pay.", className="mt-footnote"),
    ]


@callback(
    Output("wallet-body", "children"),
    Input(PERIOD["preset"], "value"),
    Input(PERIOD["year"], "value"),
    Input(PERIOD["dates"], "start_date"),
    Input(PERIOD["dates"], "end_date"),
)
def show(preset, year, start, end):
    df = repo.load_transactions()
    if df.empty:
        return html.P("No transactions yet.", className="text-secondary")
    rows, months = filter_period(df, preset, year, start, end)
    complete = ended(months, data_end=df["Date"].max())  # as on Compare cards: a month still filling up is left out
    if len(complete):
        rows = rows[rows["Date"].dt.to_period("M").isin(complete)]
        months = complete
    if rows.empty or not (rows["Amount"] > 0).any():
        return html.P("No purchases in this period.", className="text-secondary")
    catalog = card_catalog.load()
    w = wallet.compare(rows, months, catalog)
    if w is None:
        return html.P(["None of the cards in this period are in the card catalog. ",
                       dcc.Link("Compare cards", href="/tools/cards"), " lists the cards it knows."],
                      className="text-secondary")
    return wallet_view(w, months, catalog)
