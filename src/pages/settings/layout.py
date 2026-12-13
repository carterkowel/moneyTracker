import os

import dash
from dash import dcc, html
import dash_bootstrap_components as dbc

from core import categorize, repo
from config import settings
from core.score import TARGET_SETTING
from .components import (
    backtest_result, categories_table, categorizer_status, category_dialog, rule_form, rules_table,
    score_panel, threshold_control,
)
from .callbacks import card_choices, last_backtest
from . import callbacks  # noqa: F401 (registers this page's callbacks)

dash.register_page(__name__, path="/settings", title="Settings", order=9)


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
        ], className="mt-panel"),

        html.Section([
            html.H2("Rules"),
            html.P("A rule always wins: a transaction whose description matches gets the rule's category. "
                   "Words match whole and ignore case, so “pho” finds “PHO HOA 123” but not “ROGERS PHONE”. "
                   "The newest rule is tried first.", className="text-secondary small"),
            html.Div(rules_table(repo.rules(), editable), id="rules-table"),
            rule_form(repo.category_names(), card_choices(), editable),
            html.Div(id="rules-message", className="small mt-2"),
        ], className="mt-panel"),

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
        ], className="mt-panel"),

        html.Section([
            html.H2("Eating-out score"),
            score_panel(repo.spending_score(), repo.get_setting(TARGET_SETTING), editable,
                        len(os.getenv("MONEYTRACKER_API_KEY", "")) >= 16, settings.DEMO_MODE),
        ], className="mt-panel"),

        category_dialog(),
    ])
