
import dash
from dash import dcc, html
import dash_bootstrap_components as dbc

from core import categorize, repo, score_mqtt, tags, trips
from config import settings
from core.score import TARGET_SETTING
from .components import (
    backtest_result, categories_table, categorizer_status, category_dialog, rule_form, rules_table,
    score_panel, tag_rename_form, tags_table, threshold_control, trip_form, trips_table,
)
from .callbacks import card_choices, copies_refreshed, last_backtest, merchant_names_refreshed, trip_spending
from . import callbacks  # noqa: F401 (registers this page's callbacks)

dash.register_page(__name__, path="/settings", title="Settings", order=9)

SECTIONS = [("categories", "Categories and budgets"), ("trips", "Trips"), ("tags", "Tags"), ("rules", "Rules"),
            ("merchants", "Merchant names"), ("copies", "Copies"), ("categorizer", "Categorizer"),
            ("score", "Eating-out score")]
PERSONAL_ONLY = {"merchants", "copies"}  # they change files or data the demo doesn't have


def _names(categories):
    """['Restaurants', 'Rides'] -> 'restaurants and rides'."""
    names = [c.lower() for c in categories]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def personal_sections():
    """Merging merchant names, and copies: only with your own data."""
    return [
        dcc.ConfirmDialog(id="copies-confirm"),
        dcc.ConfirmDialog(id="copies-one-confirm"),
        dcc.Store(id="copies-one-key"),  # the set Keep one asked about, until you answer
        html.Section([
            html.H2("Merchant names"),
            html.P(["Banks print one shop several ways. Merge the names and every transaction, past and future, "
                    "uses one, so the categorizer, top merchants and recurring charges see one shop. They're saved "
                    "in ", html.Code("data/personal/merchant_aliases.json"), "."], className="text-secondary small"),
            html.Div(id="merchants-message", className="small mb-2"),
            html.Div(merchant_names_refreshed(), id="merchants-body"),
        ], id="merchants", className="mt-panel"),
        html.Section([
            html.H2("Copies"),
            html.P("Transactions in your data twice, from statements that overlap. Imports skip the copies they "
                   "recognize; these got in another way, such as from the old root.csv.",
                   className="text-secondary small"),
            html.Div(id="copies-message", className="small mb-2"),
            html.Div(copies_refreshed(), id="copies-body"),
        ], id="copies", className="mt-panel"),
    ]


def layout(**kwargs):
    """Built on every visit, so it shows the latest categories, rules and status."""
    editable = repo.writable()
    threshold = categorize.auto_threshold()
    backtest = last_backtest()
    return html.Div([
        dcc.Store(id="category-editing"),  # the category in the dialog; None when adding one
        dcc.ConfirmDialog(id="category-merge-confirm"),
        dcc.ConfirmDialog(id="category-delete-confirm"),

        html.H1("Settings"),
        html.Nav([html.A(label, href=f"#{anchor}") for anchor, label in SECTIONS
                  if not (settings.DEMO_MODE and anchor in PERSONAL_ONLY)],
                 className="mt-jump", **{"aria-label": "Sections"}),

        html.Section([
            html.Div([
                html.H2("Categories", className="mb-0"),
                dbc.Button("Add a category", id="category-add", color="primary", outline=True, size="sm",
                           disabled=not editable),
            ], className="d-flex justify-content-between align-items-center mb-2"),
            html.P("Needs and wants split your spending on the Overview and in the budget tool. Each "
                   "category keeps its color in every chart.", className="text-secondary small"),
            html.Div(categories_table(repo.category_usage(), editable), id="categories-table"),
            html.Div(id="categories-message", className="small"),
        ], id="categories", className="mt-panel"),

        html.Section([
            html.H2("Trips"),
            html.P(f"Days you were away. On them, {_names(trips.load_config()['categories'])} count as "
                   f"{trips.load_config()['count_as']}, so a trip doesn't skew your habits, budgets or eating-out "
                   "score. Flights and hotels are travel already, whenever you pay for them.",
                   className="text-secondary small"),
            html.Div(trips_table(repo.trips(), trip_spending(), editable), id="trips-table"),
            trip_form(editable),
            html.Div(id="trips-message", className="small mt-2"),
        ], id="trips", className="mt-panel"),

        html.Section([
            html.H2("Tags"),
            html.P(["Your own labels on transactions, such as a wedding or gifts. Add them on the ",
                    dcc.Link("Transactions", href="/transactions"), " page: tick transactions and choose Tag. "
                    "Turn on Not my spending for a tag whose transactions aren't yours to count, such as work "
                    "expenses that get paid back: totals, budgets and the eating-out score leave them out."],
                   className="text-secondary small"),
            html.Div(tags_table(tags.tags(), editable), id="tags-table"),
            tag_rename_form(tags.names(), editable),
            html.Div(id="tags-message", className="small mt-2"),
        ], id="tags", className="mt-panel"),

        html.Section([
            html.H2("Rules"),
            html.P("A rule always wins: a transaction whose description matches gets the rule's category. "
                   "Words match whole and ignore case, so “pho” finds “PHO HOA 123” but not “ROGERS PHONE”. "
                   "The newest rule is tried first.", className="text-secondary small"),
            html.Div(rules_table(repo.rules(), editable), id="rules-table"),
            rule_form(repo.category_names(), card_choices(), editable),
            html.Div(id="rules-message", className="small mt-2"),
        ], id="rules", className="mt-panel"),

        *([] if settings.DEMO_MODE else personal_sections()),

        html.Section([
            html.H2("Categorizer"),
            html.Div(categorizer_status(categorize.current().summary(), categorize.model_available()),
                     id="categorizer-status"),
            threshold_control(threshold, editable),
            html.P("Below that it labels the transaction but asks you to check it, and when it's less than "
                   f"{categorize.REVIEW_THRESHOLD:.0%} sure it leaves it uncategorized with suggestions.",
                   className="text-secondary small"),
            html.Div(id="categorizer-message", className="small mb-2"),

            html.H3("How well it does on your data", className="h6 mt-4"),
            html.P("The backtest replays your last 12 months in order. For each month it learns only from the "
                   "months before, then compares its suggestions with the categories you have now.",
                   className="text-secondary small"),
            dbc.Button("Run the backtest", id="backtest-run", color="secondary", outline=True, size="sm",
                       className="mb-3"),
            dcc.Loading(html.Div(backtest_result(backtest, threshold) if backtest else None, id="backtest-result"),
                        type="dot"),
        ], id="categorizer", className="mt-panel"),

        html.Section([
            html.H2("Eating-out score"),
            score_panel(repo.spending_score(), repo.get_setting(TARGET_SETTING), editable,
                        score_mqtt.broker_from_env(), None if settings.DEMO_MODE else score_mqtt.status(),
                        settings.DEMO_MODE),
        ], id="score", className="mt-panel"),

        category_dialog(),
    ])
