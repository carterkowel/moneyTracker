"""
A small model that recognizes merchants it hasn't seen before, from the
letters in their names: "PIZZ", "SUSHI" or "PHARM" carry over from one shop
to the next.

The merchant's name, cut into overlapping pieces of 2 to 5 letters (weighted
by TF-IDF), plus the amount's size and the card, go into a logistic
regression. It trains in well under a second on a few thousand transactions.

It needs scikit-learn. Without it, train() returns None and the categorizer
works from your rules, merchant memory and the seed keywords alone.
"""
import inspect

import numpy as np
import pandas as pd

MIN_EXAMPLES = 20           # labeled transactions needed before the model is used
AMOUNT_EDGES = [1000, 3000, 10000, 30000]  # cents: refunds, under $10, $30, $100, $300, and more
EXTRA_WEIGHT = 0.5          # amount and card features count less than the name
# How much the model trusts its training data. Higher makes it surer of
# itself; on the demo data 5 was overconfident ("ESPRESSO BAR" became
# Transportation at 85% because of "ESSO"), 2 sent such guesses to review.
REGULARIZATION_C = 2.0


def _classifier():
    from sklearn.linear_model import LogisticRegression
    if "alpha" in inspect.signature(LogisticRegression).parameters:  # scikit-learn 1.10 renamed C to alpha = 1/C
        return LogisticRegression(alpha=1 / REGULARIZATION_C, max_iter=2000)
    return LogisticRegression(C=REGULARIZATION_C, max_iter=2000)


def available():
    """Whether scikit-learn is installed."""
    try:
        import sklearn  # noqa: F401
    except ImportError:
        return False
    return True


def amount_bucket(cents):
    return 0 if cents < 0 else 1 + int(np.searchsorted(AMOUNT_EDGES, cents, side="right"))


class Model:
    def __init__(self, vectorizer, classifier, cards, example_texts, example_categories, example_matrix, trained_on):
        self.vectorizer = vectorizer
        self.classifier = classifier
        self.classes = list(classifier.classes_)
        self.cards = cards
        self.example_texts = example_texts
        self.example_categories = np.asarray(example_categories)
        self.example_matrix = example_matrix
        self.trained_on = trained_on

    @staticmethod
    def _extras(buckets, cards, card_list):
        """One-hot amount buckets and cards, as a sparse matrix."""
        from scipy import sparse
        n = len(buckets)
        columns = list(buckets)
        card_index = {card: i for i, card in enumerate(card_list)}
        rows, cols = list(range(n)), columns
        rows2 = [i for i, card in enumerate(cards) if card in card_index]
        cols2 = [len(AMOUNT_EDGES) + 2 + card_index[cards[i]] for i in rows2]
        data = np.full(len(rows) + len(rows2), EXTRA_WEIGHT)
        return sparse.csr_matrix((data, (rows + rows2, cols + cols2)), shape=(n, len(AMOUNT_EDGES) + 2 + len(card_list)))

    @classmethod
    def train(cls, texts, cents, cards, categories):
        """
        Train on labeled transactions, or return None if scikit-learn is missing
        or there's too little to learn from.

        Args:
            texts (list[str]): Merchant names (or descriptions).
            cents (list[int]): Amounts in cents.
            cards (list[str]): Card ids.
            categories (list[str]): Their categories.
        """
        try:
            from scipy import sparse
            from sklearn.feature_extraction.text import TfidfVectorizer
        except ImportError:
            return None

        df = pd.DataFrame({"text": list(texts), "bucket": [amount_bucket(c) for c in cents],
                           "card": [str(c) for c in cards], "category": list(categories)})
        df = df[df["text"].str.strip() != ""]
        if len(df) < MIN_EXAMPLES or df["category"].nunique() < 2:
            return None

        # Repeats of the same merchant count, but with diminishing weight, so a
        # daily coffee doesn't drown out everything else
        groups = df.groupby(["text", "bucket", "card", "category"], sort=False).size().reset_index(name="n")
        vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, lowercase=True)
        text_matrix = vectorizer.fit_transform(groups["text"])
        card_list = sorted(groups["card"].unique())
        features = sparse.hstack([text_matrix, cls._extras(groups["bucket"], list(groups["card"]), card_list)]).tocsr()

        classifier = _classifier()
        classifier.fit(features, groups["category"], sample_weight=np.sqrt(groups["n"].to_numpy(dtype=float)))

        examples = groups.drop_duplicates(["text", "category"])
        return cls(vectorizer, classifier, card_list, examples["text"].tolist(), examples["category"].tolist(),
                   vectorizer.transform(examples["text"]), trained_on=len(df))

    def probabilities(self, texts, cents, cards):
        """An array of shape (len(texts), len(self.classes)): how likely each category is."""
        from scipy import sparse
        text_matrix = self.vectorizer.transform(list(texts))
        extras = self._extras([amount_bucket(c) for c in cents], [str(c) for c in cards], self.cards)
        return self.classifier.predict_proba(sparse.hstack([text_matrix, extras]).tocsr())

    def most_similar(self, texts, categories):
        """
        For each text, the most similar merchant the model learned from among
        those with the given category: (name, similarity from 0 to 1), or None.
        """
        similarity = (self.vectorizer.transform(list(texts)) @ self.example_matrix.T).toarray()
        found = []
        for i, category in enumerate(categories):
            mask = self.example_categories == category
            if not mask.any():
                found.append(None)
                continue
            scores = np.where(mask, similarity[i], -1.0)
            best = int(scores.argmax())
            found.append((self.example_texts[best], float(scores[best])))
        return found
