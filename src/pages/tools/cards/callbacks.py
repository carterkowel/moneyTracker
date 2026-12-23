"""
The card comparison: your spending for the period, the ranking, where each
card earns, and the cards you add yourself.
"""
import uuid

import pandas as pd
from dash import ALL, Input, Output, State, callback, ctx, html, no_update
from dash.exceptions import PreventUpdate

from components.period_filter import period_ids
from core import fmt, repo
from core.cards import catalog as card_catalog
from core.cards import engine
from core.cards.spending import Spending, empty, monthly_spending, what_if
from core.overview import ended
from core.periods import filter_period
from .components import (Row, assignment, badge, card_notes, custom_list, earn_table, ranking_table, summary,
                         total_line)

PERIOD = period_ids("cards")
SHOWN_CARDS = 4  # cards in "where each card earns" to start with


def _number(value):
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def default_shown(result):
    """The cards to show side by side at first: yours, then the best pair's, then the best others."""
    ids = [c.id for c in result.held]
    if result.best_pair:
        ids += result.best_pair.card_ids
    ids += [o.card_ids[0] for o in result.singles]
    shown = list(dict.fromkeys(ids))
    return shown[:max(SHOWN_CARDS, len(result.held))]


@callback(
    Output("cards-actual", "data"),
    Output({"type": "cards-spend", "key": ALL}, "value"),
    Output("cards-compare", "value"),
    Input(PERIOD["preset"], "value"),
    Input(PERIOD["year"], "value"),
    Input(PERIOD["dates"], "start_date"),
    Input(PERIOD["dates"], "end_date"),
    Input("cards-reset", "n_clicks"),
    State("cards-custom", "data"),
)
def load_spending(preset, year, start, end, _reset, custom):
    """Your spending per month in the period. Reset puts your real amounts back."""
    base = card_catalog.load()
    df = repo.load_transactions()
    data = empty(base.keys)
    if not df.empty:
        rows, months = filter_period(df, preset, year, start, end)
        # Like the Overview: a month your data doesn't cover in full would pull the average down
        complete = ended(months, data_end=df["Date"].max())
        if len(complete):
            rows = rows[rows["Date"].dt.to_period("M").isin(complete)]
            months = complete
        if len(months):
            data = monthly_spending(rows, months, base.categories)

    per_year = dict(zip(data.keys, data.per_year()))
    values = [round(float(per_year.get(o["id"]["key"], 0.0))) for o in ctx.outputs_list[1]]

    shown = no_update
    if ctx.triggered_id != "cards-reset":
        catalog = base.with_cards(card_catalog.custom_cards(custom, base.keys))
        shown = default_shown(engine.compare(catalog, data))
    return data.to_dict(), values, shown


def _period_text(spending):
    try:
        months = pd.PeriodIndex(spending.months, freq="M")
    except (ValueError, TypeError):
        return ""
    return fmt.month_range(months)


@callback(
    Output("cards-badge", "children"),
    Output("cards-total", "children"),
    Output("cards-ranking-note", "children"),
    Output("cards-ranking", "children"),
    Output("cards-summary", "children"),
    Output("cards-compare", "options"),
    Output("cards-earn", "children"),
    Output("cards-notes", "children"),
    Input({"type": "cards-spend", "key": ALL}, "value"),
    Input("cards-actual", "data"),
    Input("cards-first-year", "value"),
    Input("cards-custom", "data"),
    Input("cards-compare", "value"),
    State({"type": "cards-spend", "key": ALL}, "id"),
)
def update_comparison(values, actual, first_year, custom, shown, ids):
    base = card_catalog.load()
    yours = card_catalog.custom_cards(custom, base.keys)
    catalog = base.with_cards(yours)
    keys = catalog.keys
    first_year = bool(first_year)

    real = Spending.from_dict(actual, keys) if actual else empty(keys)
    if not real.months:
        real = empty(keys)
    typed_by_key = {i["key"]: _number(v) for i, v in zip(ids, values)}
    typed = [typed_by_key.get(k, 0.0) for k in keys]
    edited = any(abs(t - round(a)) >= 1 for t, a in zip(typed, real.per_year()))
    data = what_if(real, typed) if edited else real
    total = float(data.per_year().sum())

    catalog = engine.for_you(catalog, data)  # no welcome offers you can't get
    result = engine.compare(catalog, data, first_year=first_year)

    def value(option):
        return option.value(first_year)

    # The ranking: your cards now, the best use of them, the best pair, then every card alone
    rows = []
    now_value = None
    if result.now:
        now_value = value(result.now)
        used = ", ".join(p.card.short for p in result.now.parts)
        rows.append(Row("Your cards now", f"As you used them: {used}", result.now, is_now=True))
    split = result.best_split
    if split and (now_value is None or value(split) > now_value + 0.5):
        rows.append(Row("Best use of your cards", assignment(split, data, catalog), split))
    pair = result.best_pair
    if pair:
        rows.append(Row(" + ".join(p.card.short for p in pair.parts), assignment(pair, data, catalog), pair))
    held = {c.id for c in result.held}
    for option in result.singles:
        card = option.parts[0].card
        sub = ("Yours · " if card.id in held else "") + ("Your own card · " if card.custom else "")
        rows.append(Row(card.name, sub + summary(card, catalog), option))
    rows.sort(key=lambda r: value(r.option), reverse=True)

    if edited:
        basis = f"your what-if spending of {fmt.money(total, cents=False)} a year"
    elif actual and actual.get("months") and total > 0:
        basis = f"{fmt.money(total, cents=False)} a year, your average month in {_period_text(real)} times 12"
    else:
        basis = "the amounts you type in"
    what = "Rewards plus welcome offers, less first-year fees" if first_year else "Rewards less the annual fee"
    note = f"{what}, on {basis}."

    summary_lines = _summary(result, rows, data, catalog, first_year)

    options = [{"label": c.short, "value": c.id} for c in catalog.cards]
    shown_cards = [catalog.card(i) for i in (shown or []) if catalog.card(i)]
    if shown_cards:
        details = [(c, engine.detail(c, data.total, catalog)) for c in shown_cards]
        rivals = [c for c in catalog.cards if c.annual_fee <= 0]
        monthly = total / 12
        notes = [card_notes(c, d, catalog, held,
                            engine.break_even(c, data, [r for r in rivals if r.id != c.id], catalog), monthly)
                 for c, d in details]
        earn = earn_table([(d.card, d) for _, d in details], data, catalog, first_year)
    else:
        earn, notes = html.P("Pick cards above to see where each one earns.", className="mt-subtle"), None

    return (badge(edited), total_line(total), note, ranking_table(rows, first_year, now_value),
            summary_lines, options, earn, notes)


def _summary(result, rows, data, catalog, first_year):
    """A sentence or two under the ranking: the best use of your cards, and the best overall."""
    def value(option):
        return option.value(first_year)

    lines = []
    now = result.now
    if result.best_split and now:
        gain = value(result.best_split) - value(now)
        if gain < 1:
            text = "You already use them about as well as they can be used."
        else:
            text = (f"{assignment(result.best_split, data, catalog)}: {fmt.money(value(result.best_split), cents=False)}"
                    f" a year, {fmt.money(gain, cents=False)} more than now.")
        lines.append(("Best with the cards you hold", text))

    best = next((r for r in rows if not r.is_now), None)
    if best:
        o = best.option
        text = f"{best.name}"
        if o.kind in ("pair", "split"):
            text = assignment(o, data, catalog)
        text += f": {fmt.money(value(o), cents=False)} a year after fees"
        if now:
            gain = value(o) - value(now)
            text += (f", {fmt.money(gain, cents=False)} more than now." if gain >= 1
                     else ". Nothing here beats how you use your cards now.")
        else:
            text += "."
        lines.append(("Best overall", text))

    if result.unknown_spend > 0.5:
        lines.append(("Not counted", f"{fmt.money(result.unknown_spend, cents=False)} a year went on cards the list "
                                     "doesn't have, so “Your cards now” leaves it out."))

    return [html.Div([html.Div(label, className="mt-label"), html.Div(text)], className="mt-summary-item")
            for label, text in lines]


@callback(
    Output("cards-custom", "data"),
    Output("custom-message", "children"),
    Output("custom-name", "value"),
    Input("custom-add", "n_clicks"),
    Input({"type": "custom-remove", "id": ALL}, "n_clicks"),
    State("custom-name", "value"),
    State("custom-network", "value"),
    State("custom-fee", "value"),
    State("custom-base", "value"),
    State({"type": "custom-kind", "row": ALL}, "value"),
    State({"type": "custom-rate", "row": ALL}, "value"),
    State({"type": "custom-cap", "row": ALL}, "value"),
    State("cards-custom", "data"),
    prevent_initial_call=True,
)
def edit_custom_cards(_add, _remove, name, network, fee, base_rate, kinds, rates, caps, saved):
    """Add a card from the form, or remove one. Your cards live in this browser only."""
    saved = list(saved or [])
    trigger = ctx.triggered_id
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        raise PreventUpdate  # a remove button appearing, not being clicked

    if isinstance(trigger, dict) and trigger.get("type") == "custom-remove":
        gone = next((c.get("name") for c in saved if c.get("id") == trigger["id"]), "the card")
        return [c for c in saved if c.get("id") != trigger["id"]], f"Removed {gone}.", no_update

    name = (name or "").strip()
    if not name:
        return no_update, "Give the card a name.", no_update

    tiers = []
    for kind, pct, cap in zip(kinds, rates, caps):
        has_rate = pct not in (None, "")
        if not kind and not has_rate:
            continue
        if not kind or not has_rate:
            return no_update, "Each higher rate needs a kind of spending and a rate.", no_update
        tier = {"categories": [kind], "rate": pct}
        if cap not in (None, "", 0):
            tier.update(cap=cap, per="month")
        tiers.append(tier)

    item = {"id": f"custom-{uuid.uuid4().hex[:8]}", "name": name, "short": name,
            "annual_fee": fee or 0, "base": base_rate or 0, "tiers": tiers}
    if network:
        item["network"] = network
    try:
        card_catalog.card_from_dict(item, card_catalog.load().keys, custom=True)
    except card_catalog.CatalogError as error:
        return no_update, str(error), no_update
    return saved + [item], f"Added {name}. It's in the ranking now.", ""


@callback(Output("custom-list", "children"), Input("cards-custom", "data"))
def show_custom_cards(saved):
    catalog = card_catalog.load()
    return custom_list(card_catalog.custom_cards(saved, catalog.keys), catalog)
