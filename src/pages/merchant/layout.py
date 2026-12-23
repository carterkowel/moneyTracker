"""
A merchant's page, /merchant?name=UBER%20EATS: what you spend there and
when, its latest purchases, and how it's labeled (core/merchant_stats.py).
"""
import dash
import pandas as pd
from dash import Input, Output, State, callback, dcc, html
from dash.exceptions import PreventUpdate

from config import settings
from core import categorize, fmt, merchant, merchant_stats, merging, repo
from core.cards import catalog as card_catalog
from core.cards import wallet
from core.cards.spending import reward_category
from core.db import OTHER_CATEGORY_COLOR
from core.overview import merchant_names
from core.plot_theme import is_dark, monthly_columns
from pages.tools.cards.components import rate
from .components import actions, charts, header, labels_panel, latest_table, tiles

dash.register_page(__name__, path="/merchant", title="Merchant")


def _merged(name):
    """The names merged into this one."""
    return [variant for _, variants, shows_as in merging.merged()
            if merchant.key(shows_as) == merchant.key(name) for variant in variants]


def _not_same(name):
    """Names you said aren't this merchant."""
    key = merchant.key(name)
    return [b if a == key else a for a, b in merging.not_same_pairs() if key in (a, b)]


def best_card(name, category, cards):
    """
    'Scotia Scene+, 1%': the card you hold that earns the most at this
    merchant, or None. Only cards the store takes: at Costco, a Mastercard.
    """
    catalog = card_catalog.load()
    held = [card for card in catalog.cards if card.id in set(cards) and not card.custom]
    if not held:
        return None
    kind = reward_category(name, category, catalog.categories)
    taken = [c for c in held if wallet.taken(c, kind, catalog)]
    card = max(taken or held, key=lambda c: (wallet.rate_for(c, kind, catalog), c.base, -held.index(c)))
    text = f"{card.short}, {rate(wallet.rate_for(card, kind, catalog))}."
    if len(taken) < len(held):
        text += f" {catalog.by_key[kind].note}."
    return text


def layout(name=None, **kwargs):
    """Built on every visit, from the latest data."""
    raw = repo.load_transactions()
    found = merchant_stats.find(raw, name) if not raw.empty else None
    if found is None:
        what = f"There are no transactions from “{name}”." if name else "No merchant picked."
        return html.Div([
            html.H1("Merchant"),
            html.P([what, " Open one from the ", dcc.Link("Overview", href="/"), "'s top merchants, or from a "
                    "month in review."], id="merchant-missing", className="text-secondary"),
        ])

    s = merchant_stats.stats(raw, found)
    color = repo.category_colors().get(s.category, OTHER_CATEGORY_COLOR)
    others = sorted(merchant_stats.names(raw) - {found}, key=lambda n: (not merging.look_alike(found, n), n))
    return html.Div([
        dcc.Store(id="merchant-data", data={
            "name": found, "category": s.category, "color": color, "typical": s.typical,
            "months": [str(m) for m in s.months], "totals": [round(float(v), 2) for v in s.totals],
        }),
        header(s, len(_merged(found))),
        actions(s, repo.category_names(), others, repo.writable(), not settings.DEMO_MODE),
        tiles(s),
        charts(s, color),
        html.Div([latest_table(s), labels_panel(s, _merged(found), _not_same(found),
                                                best_card(found, s.category, raw["Card"].dropna().unique()))],
                 className="mt-columns"),
    ])


@callback(
    Output("merchant-chart", "figure"),
    Input("mt-theme", "data"),
    Input("merchant-data", "data"),
)
def draw(theme, data):
    if not data:
        raise PreventUpdate
    category = data["category"]
    totals = pd.DataFrame({"Month": [pd.Period(m, freq="M").to_timestamp() for m in data["months"]],
                           "Category": category, "Amount": data["totals"]})
    return monthly_columns(totals, "Category", [category], {category: data["color"]},
                           reference=("Typical month", data["typical"]), height=260, dark=is_dark(theme))


@callback(
    Output("merchant-message", "children"),
    Input("merchant-category-apply", "n_clicks"),
    State("merchant-category", "value"),
    State("merchant-data", "data"),
    prevent_initial_call=True,
)
def change_category(n_clicks, category, data):
    """Set every transaction from this merchant to a category, and add a rule so future ones get it too."""
    if not n_clicks or not data:
        raise PreventUpdate
    if category not in repo.category_names():
        return "Choose one of your categories."
    name = data["name"]
    df = repo.load_transactions()
    ids = df.loc[merchant_names(df) == name, "id"].tolist()
    rule_id = None
    try:
        try:
            rule_id = repo.add_rule(name, category)
        except ValueError:
            rule_id = None  # a name a rule can't look for: these transactions still change
        repo.set_category(ids, category)
        if rule_id:
            categorize.apply_rule(rule_id)
    except (ValueError, PermissionError) as e:
        if rule_id:
            repo.delete_rule(rule_id)
        return str(e)
    text = f"Set {fmt.plural(len(ids), 'transaction')} to {category}."
    if rule_id:
        text += f" New rule: {name} is always {category}, in future imports too."
    return text


@callback(
    Output("merchant-message", "children", allow_duplicate=True),
    Input("merchant-merge-apply", "n_clicks"),
    State("merchant-merge", "value"),
    State("merchant-data", "data"),
    prevent_initial_call=True,
)
def merge_name(n_clicks, other, data):
    """Make another name read as this one, in every transaction."""
    if not n_clicks or not other or not data:
        raise PreventUpdate
    try:
        changed = merging.merge([other], data["name"])
    except (ValueError, PermissionError) as e:
        return str(e)
    return (f"Merged {merchant.display(other)} into {merchant.display(data['name'])}: "
            f"{fmt.plural(changed, 'transaction')} renamed. Reload the page to see them here.")
