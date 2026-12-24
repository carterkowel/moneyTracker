"""
The categorizer: puts the four sources of suggestions together.

1. Your rules (Settings page): applied whenever they match.
2. Merchant memory: how you labeled the same merchant before.
3. The model, for merchants it hasn't seen, and
4. the seed keywords in config/rule_mapping.json: whichever is more sure.
   Keywords do most of the work until there's history to learn from.

Every suggestion comes with how sure it is (0 to 1) and why. On import, a
transaction is labeled when the categorizer is at least auto_threshold()
sure, labeled and flagged for review from REVIEW_THRESHOLD up to that, and
left uncategorized below, with its best suggestions shown for review.
"""
import collections
import threading
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core import merchant, repo
from .memory import MerchantMemory, merchant_keys
from .model import Model
from .rules import Seeds, first_match, load_rules

AUTO_THRESHOLD = 0.85    # default; changed on the Settings page
AUTO_CHOICES = (0.7, 0.75, 0.8, 0.85, 0.9, 0.95)
REVIEW_THRESHOLD = 0.5
SEED_CONFIDENCE = 0.9    # a keyword match the model doesn't argue with
SEED_DOUBTED = 0.6       # a keyword match when the model is fairly sure of something else
MODEL_DOUBTS_AT = 0.5    # how sure of another category the model must be to doubt a keyword


@dataclass
class Prediction:
    """A suggested category. category is None when the categorizer isn't sure enough to label it."""
    category: str = None
    source: str = None       # 'rule', 'memory', 'model' or 'seed'
    confidence: float = 0.0
    reason: str = ""
    suggestions: list = field(default_factory=list)  # up to 3 categories, best first


def trusted(history):
    """
    Labels worth learning from: the ones you set. That's categories you
    picked or accepted, your rules' and the old CSV's, never the
    categorizer's own guesses, however sure it was. Otherwise one wrong
    guess would teach it to make the same guess again, more surely.
    """
    return history[~history["source"].isin(repo.GUESSED)]


class Categorizer:
    def __init__(self, history, rules=(), seeds=None, auto_threshold=AUTO_THRESHOLD, use_model=True):
        """
        Args:
            history (pd.DataFrame): repo.labeled_history() or part of it. Only
                the labels you set are learned from (see trusted()).
            rules (list[Rule]): Your rules, in the order they're tried.
            seeds (Seeds): The seed keywords.
            auto_threshold (float): How sure is sure enough to label without review.
            use_model (bool): Train the model (if scikit-learn is installed).
        """
        history = trusted(history)
        self.auto_threshold = auto_threshold
        self.rules = list(rules)
        self.seeds = seeds
        self.memory = MerchantMemory(history)
        self.learned_from = len(history)
        self.model = None
        if use_model and len(history):
            names = [m or merchant.name(d) or d for m, d in zip(history["merchant"].fillna(""), history["description"])]
            self.model = Model.train(names, history["cents"].tolist(), history["card"].tolist(),
                                     history["category"].tolist())

    def predict(self, descriptions, cents, cards):
        """
        Suggest a category for each transaction.

        Args:
            descriptions (list[str]): As printed on the statement.
            cents (list[int]): Amounts in cents.
            cards (list[str]): Card ids.

        Returns:
            list[Prediction]
        """
        descriptions = [str(d or "") for d in descriptions]
        cents = [int(c) for c in cents]
        cards = [str(c or "") for c in cards]
        names = [merchant.name(d) for d in descriptions]
        keys = merchant_keys(names, descriptions)

        probabilities = None
        if self.model is not None and descriptions:
            probabilities = self.model.probabilities([n or d for n, d in zip(names, descriptions)], cents, cards)

        predictions = []
        for i, description in enumerate(descriptions):
            ranked = []
            if probabilities is not None:
                order = np.argsort(-probabilities[i])
                ranked = [(self.model.classes[j], float(probabilities[i][j])) for j in order]
            predictions.append(self._one(description, cents[i], cards[i], names[i], keys[i], ranked))

        self._explain_model_guesses(predictions, names, descriptions)
        return predictions

    def predict_frame(self, df):
        """predict() for a DataFrame with Description, Amount (dollars) and Card columns."""
        return self.predict(df["Description"].tolist(), [repo.to_cents(a) for a in df["Amount"]], df["Card"].tolist())

    def _one(self, description, cents, card, name, key, ranked):
        rule = first_match(self.rules, description, cents, card)
        if rule is not None:
            return Prediction(rule.category, "rule", 1.0, f"Your rule: {rule.describe()}", [rule.category])

        recall = self.memory.recall(key) if key else None
        seed = self.seeds.match(description) if self.seeds is not None else None
        model_top = ranked[0] if ranked else (None, 0.0)

        if recall is not None:
            prediction = Prediction(recall.category, "memory", recall.confidence, recall.reason)
            alternatives = [c for c, _ in recall.counts.most_common()]
        else:
            candidates = []
            if model_top[0] is not None:
                candidates.append(Prediction(model_top[0], "model", model_top[1]))
            if seed is not None:
                doubted = (model_top[0] is not None and model_top[0] != seed.category
                           and model_top[1] >= MODEL_DOUBTS_AT)
                confidence = SEED_DOUBTED if doubted else SEED_CONFIDENCE
                candidates.append(Prediction(seed.category, "seed", confidence,
                                             f'The keyword "{seed.keyword}" (rule_mapping.json)'))
            # The more confident wins; a keyword wins a tie
            prediction = max(candidates, key=lambda p: (p.confidence, p.source == "seed"), default=Prediction())
            if prediction.source == "model" and not prediction.reason:
                prediction.reason = "Similar to merchants you've labeled"  # made specific in _explain_model_guesses
            alternatives = []

        suggestions = []
        for category in [prediction.category, *alternatives, *(c for c, _ in ranked[:3]),
                         seed.category if seed else None]:
            if category and category not in suggestions:
                suggestions.append(category)
        prediction.suggestions = suggestions[:3]

        if prediction.confidence < REVIEW_THRESHOLD:
            # Not sure enough to label: leave it for review, with suggestions
            if prediction.category is not None:
                prediction.reason = f"Not sure. Best guess: {prediction.category} ({prediction.confidence:.0%})"
            elif not prediction.reason:
                prediction.reason = "A merchant it hasn't seen, with no keyword it knows"
            prediction.category = None
            prediction.source = None
        return prediction

    def _explain_model_guesses(self, predictions, names, descriptions):
        """Name the most similar merchant behind each of the model's labels."""
        indexes = [i for i, p in enumerate(predictions) if p.source == "model" and p.category]
        if not indexes or self.model is None:
            return
        similar = self.model.most_similar([names[i] or descriptions[i] for i in indexes],
                                          [predictions[i].category for i in indexes])
        for i, found in zip(indexes, similar):
            if found is not None and found[1] > 0:
                predictions[i].reason = f"Similar to {found[0]} ({predictions[i].category})"

    def summary(self):
        """What it learned from, for the Settings page."""
        return {
            "transactions": self.learned_from,
            "merchants": len(self.memory),
            "rules": len(self.rules),
            "keywords": len(self.seeds) if self.seeds is not None else 0,
            "model": self.model is not None,
            "model_examples": self.model.trained_on if self.model is not None else 0,
        }


# ---------- The categorizer for your data ----------

_lock = threading.Lock()
_cached = collections.OrderedDict()  # repo.labels_key() -> Categorizer, newest last
KEEP_CATEGORIZERS = 4  # one per set of data in use; the demo has one per visitor who changed labels


def auto_threshold():
    """How sure the categorizer must be to label a transaction without asking you."""
    value = repo.get_setting("auto_threshold", AUTO_THRESHOLD)
    return value if value in AUTO_CHOICES else AUTO_THRESHOLD


def build(history=None, use_rules=True, threshold=None):
    """A categorizer trained on your data (or on `history`)."""
    threshold = auto_threshold() if threshold is None else threshold
    return Categorizer(
        repo.labeled_history() if history is None else history,
        rules=load_rules(repo.rules()) if use_rules else (),
        seeds=Seeds.load(repo.category_names()),
        auto_threshold=threshold,
    )


def current():
    """
    The categorizer for your data, trained when first needed and again after
    categories, rules or labels change.
    """
    key = repo.labels_key()
    with _lock:
        if key in _cached:
            _cached.move_to_end(key)
            return _cached[key]
    categorizer = build()
    with _lock:
        _cached[key] = categorizer
        while len(_cached) > KEEP_CATEGORIZERS:
            _cached.popitem(last=False)
    return categorizer


def predict_frame(df):
    """Suggestions for a DataFrame with Description, Amount and Card, from current()."""
    return current().predict_frame(df) if len(df) else []


# What a new rule may relabel: uncategorized transactions, the categorizer's
# guesses and what older rules set. Categories you set or confirmed are left
# alone, and so are labels from the old CSV, since some were set by hand.
RULE_MAY_RELABEL = (*repo.GUESSED, "rule")


def rule_matches(rule, df=None):
    """
    The ids of past transactions `rule` (a Rule) would label: ones it matches
    that you haven't categorized yourself (see RULE_MAY_RELABEL).
    """
    df = repo.load_transactions() if df is None else df
    open_to_change = df[df["Category"].eq(repo.UNCATEGORIZED) | df["Source"].isin(RULE_MAY_RELABEL)]
    return [int(row.id) for row in open_to_change.itertuples()
            if rule.matches(row.Description, repo.to_cents(row.Amount), row.Card)]


def apply_rule(rule_id):
    """
    Label the past transactions one of your rules matches, except ones you
    categorized yourself.

    Returns:
        list[dict]: Those transactions as they were, for repo.restore().
    """
    rule = next((r for r in load_rules(repo.rules()) if r.id == int(rule_id)), None)
    if rule is None:
        return []
    return repo.set_category(rule_matches(rule), rule.category, source="rule", confidence=1.0,
                             reason=f"Your rule: {rule.describe()}")


def as_columns(predictions):
    """Predictions as Category, Source, Confidence, Reason and Suggestions columns."""
    return pd.DataFrame({
        "Category": [p.category for p in predictions],
        "Source": [p.source for p in predictions],
        "Confidence": [round(p.confidence, 4) for p in predictions],
        "Reason": [p.reason for p in predictions],
        "Suggestions": [p.suggestions for p in predictions],
    })
