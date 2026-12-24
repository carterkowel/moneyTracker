"""The parts of the card comparison page."""
from __future__ import annotations

from dataclasses import dataclass

import dash_bootstrap_components as dbc
from dash import dcc, html

from core import fmt
from core.cards.catalog import NETWORKS, OTHER
from core.plot_theme import NEEDS_COLOR, WANTS_COLOR, paint

NOW_COLOR = NEEDS_COLOR  # your cards today, in the stronger step of the navy accent
BAR_COLOR = WANTS_COLOR  # every other option, in its softer step
BONUS_ROWS = 3  # bonus rates on the add-a-card form
PER = {"month": "a month", "year": "a year"}
PER_SHORT = {"month": "/mo", "year": "/yr"}


def rate(pct):
    """3 -> '3%', 0.5 -> '0.5%', 1.25 -> '1.25%'."""
    return f"{pct:.2f}".rstrip("0").rstrip(".") + "%"


def names(keys, catalog, lower=False):
    """'Groceries, Dining and Transit'."""
    words = [catalog.by_key[k].phrase if lower else catalog.by_key[k].name for k in keys]
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def top_kinds(keys, catalog):
    """
    The kinds worth naming among these: one that's within another of them
    goes without saying ('groceries' covers Sobeys-family stores beside it).
    """
    inside = set(keys)
    return [k for k in keys if not any(a in inside for a in catalog.lineage(k)[1:])]


def summary(card, catalog):
    """The card's rates in a few words: its own summary, or one written from its rates."""
    if card.summary and not card.chosen:
        return card.summary
    parts = []
    for tier in card.tiers:
        text = f"{rate(tier.rate)} {names(tier.categories, catalog, lower=True)}"
        if card.chosen and tier.categories == card.chosen:
            text += " (your picks)"
        if tier.cap is not None:
            text += f" to {fmt.money(tier.cap, cents=False)} {PER[tier.per]}"
        parts.append(text)
    parts.append(f"{rate(card.base)} {'the rest' if parts else 'on everything'}")
    return ", ".join(parts)


def assignment(option, spending, catalog):
    """
    'BMO CashBack for groceries, Scotia Scene for the rest': the card that
    gets everything else is 'the rest' (with nothing else spent, the card
    with the most spending). A kind inside another on the same card goes
    without saying; one on 'the rest' while the kind it's inside is on
    another card is named: 'Scene for Sobeys-family stores and the rest'.
    Stores that take none of the cards come last: '(Costco takes neither
    card)'.
    """
    per_year = dict(zip(spending.keys, spending.per_year()))
    cards = [p.card for p in option.parts]
    nowhere = [k for p in option.parts for k in p.keys
               if per_year.get(k, 0) > 0.5 and not any(catalog.by_key[k].takes_card(c) for c in cards)]
    parts = sorted(option.parts, key=lambda p: (OTHER in p.keys and per_year.get(OTHER, 0) > 0.5,
                                                sum(per_year[k] for k in p.keys)))
    if len(parts) == 1:
        text = f"{parts[0].card.short} for everything"
    else:
        phrases = [f"{p.card.short} for {names(top_kinds(keys, catalog), catalog, lower=True)}" for p in parts[:-1]
                   if (keys := [k for k in p.keys if k not in nowhere])]
        # A kind in 'the rest' whose parent kind went on another card is named, or it'd seem to go with its parent
        elsewhere = {k for p in parts[:-1] for k in p.keys}
        apart = [k for k in parts[-1].keys if k not in nowhere and set(catalog.lineage(k)[1:]) & elsewhere]
        rest = (f"{names(apart, catalog, lower=True)} and the rest" if apart else "the rest")
        text = ", ".join(phrases + [f"{parts[-1].card.short} for {rest}"])
    if nowhere:
        verbs = {1: ("doesn't take it", "don't take it"), 2: ("takes neither card", "take neither card")}.get(
            len(cards), ("takes none of them", "take none of them"))
        text += f" ({names(nowhere, catalog, lower=True)} {verbs[len(nowhere) > 1]})"
    return text


# ---------- Spending ----------

def spending_panel(catalog):
    """An amount per year for each kind of spending: filled in from your data, open to what-ifs."""
    rows = []
    for c in catalog.categories:
        rows.append(html.Label([
            html.Span([html.Span(c.name, className="mt-spend-name"), html.Span(c.note, className="mt-subtle")],
                      className="mt-spend-label"),
            dbc.InputGroup([
                dbc.InputGroupText("$"),
                dbc.Input(id={"type": "cards-spend", "key": c.key}, type="number", min=0, step=1, debounce=True),
            ], size="sm", className="mt-spend-input"),
        ], className="mt-spend-row"))

    return html.Section([
        html.Div([
            html.H2("Spending per year", className="mt-panel-title"),
            html.Span(id="cards-badge"),
        ], className="mt-panel-head"),
        html.P("Filled in from your transactions. Type over an amount to try a what-if.", className="mt-subtle"),
        html.Div(rows, className="mt-spend-list"),
        html.Div(id="cards-total", className="mt-spend-total"),
        html.Div([
            dbc.Button("Reset to actual", id="cards-reset", color="secondary", outline=True, size="sm"),
            html.Span("What-if amounts aren't saved.", className="mt-subtle"),
        ], className="mt-actions mt-spend-actions"),
    ], className="mt-panel mt-narrow")


def badge(edited):
    if edited:
        return html.Span("What-if", className="mt-badge mt-badge-whatif")
    return html.Span("Actual", className="mt-badge")


def total_line(per_year):
    return [
        html.Span("Total", className="mt-spend-name"),
        html.Span([
            html.Span(fmt.money(per_year, cents=False), className="mt-spend-name"),
            html.Span(f"{fmt.money(per_year / 12, cents=False)} a month", className="mt-subtle"),
        ], className="mt-spend-figure"),
    ]


# ---------- Ranking ----------

def ranking_panel():
    return html.Section([
        html.Div([
            html.H2("Ranked by what you'd keep", className="mt-panel-title"),
            dbc.Checkbox(id="cards-first-year", value=False,
                         label="First year: count welcome offers and fee waivers"),
        ], className="mt-panel-head"),
        html.P(id="cards-ranking-note", className="mt-subtle"),
        html.Div(id="cards-ranking", className="mt-table-scroll"),
        html.Div(id="cards-summary", className="mt-summary"),
    ], className="mt-panel mt-wide")


@dataclass
class Row:
    """One line of the ranking."""
    name: str
    sub: str
    option: object
    is_now: bool = False


def _delta(value, now_value):
    gap = value - now_value
    if abs(gap) < 0.5:
        return html.Span("same", className="mt-subtle")
    sign = "+" if gap > 0 else "−"
    return html.Span(f"{sign}{fmt.money(abs(gap), cents=False)}", className="mt-good" if gap > 0 else "mt-bad")


def ranking_table(rows, first_year, now_value=None):
    """
    The options, best first, with a bar for what each keeps. Your cards today
    are the darker bar; the change from them is written with its sign.
    """
    value = (lambda o: o.value(first_year))
    top = max([value(r.option) for r in rows] + [1.0])
    has_now = now_value is not None

    head = ["Card", "Fee" + (" (first year)" if first_year else ""),
            "Rewards" + (" and welcome offer" if first_year else ""), "You keep"]
    if has_now:
        head.append("vs now")
    header = html.Thead(html.Tr([html.Th(h, scope="col", className="" if i in (0, 3) else "mt-num")
                                 for i, h in enumerate(head)]))

    body = []
    for row in rows:
        o = row.option
        kept = value(o)
        fee = o.first_year_fees if first_year else o.fees
        rewards = o.rewards + (o.welcome if first_year else 0)
        width = max(kept, 0) / top * 100
        cells = [
            html.Th([html.Div(row.name, className="mt-rank-name"), html.Div(row.sub, className="mt-subtle")],
                    scope="row"),
            html.Td(fmt.money(fee, cents=False), className="mt-num"),
            html.Td(fmt.money(rewards, cents=False), className="mt-num"),
            html.Td(html.Div([
                html.Span(html.Span(className="mt-bar", style={
                    "width": f"{width:.1f}%", "background": paint(NOW_COLOR if row.is_now else BAR_COLOR)}),
                    className="mt-bar-track"),
                html.Span(fmt.money(kept, cents=False), className="mt-bar-value"),
            ], className="mt-bar-cell")),
        ]
        if has_now:
            cells.append(html.Td(html.Span("now", className="mt-subtle") if row.is_now
                                 else _delta(kept, now_value), className="mt-num"))
        body.append(html.Tr(cells, className="mt-row-now" if row.is_now else None))

    return html.Table([header, html.Tbody(body)], className="mt-data-table mt-rank-table")


# ---------- Where each card earns ----------

def earn_panel():
    return html.Section([
        html.H2("Where each card earns", className="mt-panel-title"),
        html.P("Rewards per year on each kind of spending. Bold is the most among these cards.",
               className="mt-subtle"),
        html.Div([
            dbc.Label("Cards side by side", html_for="cards-compare", className="mt-label"),
            dcc.Dropdown(id="cards-compare", multi=True, placeholder="Pick cards to compare"),
        ], className="mt-compare-pick"),
        html.Div(id="cards-earn", className="mt-table-scroll"),
        html.Div(id="cards-notes", className="mt-card-notes"),
    ], className="mt-panel")


def _rate_text(line, card):
    if line.refused:
        return "Not taken"
    tier = line.tier
    if tier is None:
        return rate(card.base)
    text = rate(tier.rate)
    if tier.cap is not None:
        text += f" to {fmt.money(tier.cap, cents=False)}{PER_SHORT[tier.per]}"
    return text


def earn_table(details, spending, catalog, first_year):
    """
    Rows for the kinds you spend on, a column per card.

    Args:
        details (list[tuple]): (Card, engine.Detail) per card shown.
    """
    per_year = dict(zip(spending.keys, spending.per_year()))
    keys = [k for k in catalog.keys if per_year[k] > 0.5] or [OTHER]

    head = html.Thead(html.Tr(
        [html.Th("Spending", scope="col"), html.Th("Per year", scope="col", className="mt-num")]
        + [html.Th(card.short, scope="col", className="mt-num") for card, _ in details]
    ))

    rows = []
    for key in keys:
        lines = [next(line for line in d.lines if line.key == key) for _, d in details]
        best = max(line.rewards for line in lines)
        cells = [html.Th(catalog.by_key[key].name, scope="row"),
                 html.Td(fmt.money(per_year[key], cents=False), className="mt-num")]
        for (card, d), line in zip(details, lines):
            strong = line.rewards >= best - 0.005 and best > 0.005
            cells.append(html.Td([
                html.Div(fmt.money(line.rewards, cents=False), className="mt-strong" if strong else None),
                html.Div(_rate_text(line, d.card), className="mt-subtle"),
            ], className="mt-num"))
        rows.append(html.Tr(cells))

    def foot(label, values, total=""):
        return html.Tr([html.Th(label, scope="row"), html.Td(total, className="mt-num")]
                       + [html.Td(v, className="mt-num") for v in values])

    fee_of = (lambda c: c.fee_first_year if first_year else c.annual_fee)
    kept = [d.rewards - fee_of(card) + (card.welcome_value if first_year else 0) for card, d in details]
    footer = [
        foot("Rewards per year", [fmt.money(d.rewards, cents=False) for _, d in details],
             fmt.money(sum(per_year.values()), cents=False)),
        foot("Fee" + (" (first year)" if first_year else ""),
             [fmt.money(fee_of(card), cents=False) for card, _ in details]),
    ]
    if first_year:
        footer.append(foot("Welcome offer", [fmt.money(card.welcome_value, cents=False) for card, _ in details]))
    footer.append(foot("You keep", [fmt.money(k, cents=False) for k in kept]))

    return html.Table([head, html.Tbody(rows), html.Tfoot(footer)], className="mt-data-table mt-earn-table")


def _cap_note(cap, catalog, base):
    tier = cap.tier
    after = rate(base if tier.after is None else tier.after)
    what = f"{rate(tier.rate)} on {names(tier.categories, catalog, lower=True)} up to {fmt.money(tier.cap, cents=False)} " \
           f"{PER[tier.per]}"
    if tier.per == "month":
        if cap.months_over:
            return f"{what}: you went over it in {cap.months_over} of {cap.months} months, " \
                   f"and spending past it earns {after}."
        return f"{what}: you stayed under it every month."
    if cap.reached:
        return f"{what}: at {fmt.money(cap.yearly_spend, cents=False)} a year, " \
               f"{fmt.money(cap.yearly_spend - tier.cap, cents=False)} of it earns {after}."
    return f"{what}: you'd use {fmt.percent(cap.yearly_spend / tier.cap)} of it."


def card_notes(card, d, catalog, held, break_even, monthly_spend):
    """The fine print for one card: its caps against your spending, the fee, offers, and where the rates came from."""
    items = []
    if d.card.chosen:
        items.append(f"You pick the categories; {names(d.card.chosen, catalog, lower=True)} earn the most for you.")
    items += [_cap_note(cap, catalog, d.card.base) for cap in d.caps]
    refused = [line for line in d.lines if line.refused and line.spend > 0.5]
    if refused:
        items.append(f"Not taken at {names([line.key for line in refused], catalog, lower=True)}: the "
                     f"{fmt.money(sum(line.spend for line in refused), cents=False)} a year you spend there earns "
                     "nothing on this card.")
    if card.annual_fee > 0:
        if break_even is None:
            items.append(f"Its {fmt.money(card.annual_fee, cents=False)} fee doesn't pay off against the best "
                         "no-fee card at this mix of spending.")
        else:
            verdict = "you're past that" if monthly_spend >= break_even else "you're under that"
            items.append(f"Its {fmt.money(card.annual_fee, cents=False)} fee pays off against the best no-fee card "
                         f"from about {fmt.money(round(break_even, -1), cents=False)} a month of spending at this "
                         f"mix; {verdict}.")
    if card.points:
        items.append(card.points)
    if card.welcome and card.welcome_blocked != "you have this card":
        if card.welcome_blocked:
            items.append(f"Welcome offer, which isn't for you since {card.welcome_blocked}: {card.welcome}")
        else:
            items.append(f"Welcome offer: {card.welcome}")
    items += list(card.notes)

    if card.custom:
        source = html.Span("Your own card, kept in this browser.", className="mt-subtle")
    elif not card.source_url:
        source = None
    else:
        source = html.Span([
            html.A("Rates from the issuer", href=card.source_url, target="_blank", rel="noopener noreferrer"),
            f", checked {card.last_verified}.",
        ], className="mt-subtle")

    title = card.name + (" (yours)" if card.id in held else "")
    return html.Div([
        html.H3(title, className="mt-card-note-title"),
        html.Div(summary(card, catalog), className="mt-subtle"),
        html.Ul([html.Li(i) for i in items]) if items else None,
        source,
    ], className="mt-card-note")


# ---------- Your own cards ----------

def custom_panel(catalog):
    """A form to add a card the catalog doesn't have, and the ones you've added."""
    # Store groups that are only there for which cards they take aren't kinds a card names
    kinds = [{"label": c.name, "value": c.key} for c in catalog.categories if c.key != OTHER and not c.takes]
    networks = [{"label": label, "value": key} for key, label in NETWORKS.items()]

    def field(label, input_id, component, width):
        return dbc.Col([dbc.Label(label, html_for=input_id, className="mt-label"), component], xs=12, sm=width)

    bonus_rows = []
    for i in range(BONUS_ROWS):
        bonus_rows.append(dbc.Row([
            dbc.Col(dbc.Select(id={"type": "custom-kind", "row": i}, options=kinds,
                               placeholder="Kind of spending"), xs=12, sm=5),
            dbc.Col(dbc.InputGroup([dbc.Input(id={"type": "custom-rate", "row": i}, type="number", min=0, step="any",
                                              placeholder="Rate"), dbc.InputGroupText("%")]), xs=6, sm=3),
            dbc.Col(dbc.InputGroup([dbc.InputGroupText("$"),
                                    dbc.Input(id={"type": "custom-cap", "row": i}, type="number", min=0, step=1,
                                              placeholder="Cap a month")]), xs=6, sm=4),
        ], className="g-2 mb-2"))

    return html.Section([
        html.H2("Add a card", className="mt-panel-title"),
        html.P("For a card the list doesn't have, or to try made-up rates. Points cards: enter what the points are "
               "worth as a percent, e.g. 2 points per dollar at 1 cent each is 2%.", className="mt-subtle"),
        dbc.Row([
            field("Name", "custom-name", dbc.Input(id="custom-name", placeholder="e.g. My store card"), 8),
            field("Network", "custom-network", dbc.Select(id="custom-network", options=networks,
                                                         placeholder="Not sure"), 4),
            field("Annual fee", "custom-fee", dbc.InputGroup([dbc.InputGroupText("$"), dbc.Input(
                id="custom-fee", type="number", min=0, step="any", placeholder="0")]), 6),
            field("On everything else", "custom-base", dbc.InputGroup([dbc.Input(
                id="custom-base", type="number", min=0, step="any", placeholder="1"), dbc.InputGroupText("%")]), 6),
        ], className="g-3 mb-2"),
        html.P("The network decides where it's taken: Costco takes only Mastercard, and some grocers don't take "
               "Amex. Not sure: it's counted as taken everywhere.", className="mt-subtle"),
        html.Div("Higher rates (optional). Leave the cap blank if there isn't one.", className="mt-label"),
        *bonus_rows,
        html.Div([
            dbc.Button("Add card", id="custom-add", color="primary", size="sm"),
            html.Span(id="custom-message", className="mt-subtle", role="status"),
        ], className="mt-actions"),
        html.Div(id="custom-list"),
    ], className="mt-panel")


def custom_list(cards, catalog):
    if not cards:
        return None
    items = [html.Li([
        html.Span([html.Span(card.name, className="mt-strong"), " ",
                   html.Span(" · ".join(filter(None, [NETWORKS.get(card.network),
                                                      f"{fmt.money(card.annual_fee, cents=False)} fee",
                                                      summary(card, catalog)])),
                             className="mt-subtle")]),
        dbc.Button("Remove", id={"type": "custom-remove", "id": card.id}, color="link", size="sm"),
    ], className="mt-custom-item") for card in cards]
    return html.Div([html.Div("Your cards", className="mt-label"), html.Ul(items, className="mt-custom-list")],
                    className="mt-custom-cards")


def footnote(catalog):
    return html.P([
        f"Rates were last checked on each issuer's site on {catalog.last_checked}; check there before applying. ",
        "Cards decide what counts as groceries or transit from the kind of store, so these sums are close, "
        "not exact. Pairs and splits put each kind of spending on one card.",
    ], className="mt-subtle mt-footnote")
