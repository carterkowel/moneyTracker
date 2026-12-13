"""
Categorizing transactions: your rules, merchant memory, a small model and
seed keywords, each suggestion with how sure it is and why. See
categorizer.py for how they fit together and backtest.py for how well they
do on your own history.
"""
from .categorizer import (
    AUTO_CHOICES, AUTO_THRESHOLD, REVIEW_THRESHOLD, Categorizer, Prediction, apply_rule, as_columns,
    auto_threshold, build, current, predict_frame, rule_matches,
)
from .model import MIN_EXAMPLES, available as model_available
from .rules import Rule

__all__ = [
    "AUTO_CHOICES", "AUTO_THRESHOLD", "MIN_EXAMPLES", "REVIEW_THRESHOLD", "Categorizer", "Prediction", "Rule",
    "apply_rule", "as_columns", "auto_threshold", "build", "current", "model_available", "predict_frame",
    "rule_matches",
]
