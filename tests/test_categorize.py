"""The categorizer: your rules, merchant memory, the model and the seed keywords, and the backtest."""
import sys

import pandas as pd
import pytest

from core import categorize, db, merchant, repo
from core.categorize import backtest
from core.categorize.categorizer import REVIEW_THRESHOLD, SEED_CONFIDENCE, Categorizer, trusted
from core.categorize.memory import YOURS_CONFIDENCE, MerchantMemory
from core.categorize.rules import Rule, Seeds, phrase_pattern
from support import write_root_csv

HISTORY_COLUMNS = ["id", "date", "cents", "description", "merchant", "card", "category", "source", "confidence"]
CARD = "bmo_cashback"


def history(rows):
    """Labeled transactions, as repo.labeled_history() returns them, from (date, description, category, source[, confidence]) rows."""
    records = []
    for i, (date, description, category, source, *confidence) in enumerate(rows):
        records.append({"id": i + 1, "date": date, "cents": 1000, "description": description,
                        "merchant": merchant.clean(description), "card": CARD, "category": category,
                        "source": source, "confidence": confidence[0] if confidence else None})
    return pd.DataFrame(records, columns=HISTORY_COLUMNS)


def predict(categorizer, *descriptions):
    return categorizer.predict(list(descriptions), [1000] * len(descriptions), [CARD] * len(descriptions))


def rule(pattern, category="Restaurants", is_regex=False, card=None, min_cents=None, max_cents=None):
    return Rule.from_row({"id": 1, "pattern": pattern, "is_regex": is_regex, "category": category, "card": card,
                          "min_cents": min_cents, "max_cents": max_cents})


@pytest.fixture
def seeds(data_dir):
    """The seed keywords in config/rule_mapping.json, for the categories a new database starts with."""
    return Seeds.load(repo.category_names())


# ---------- Seed keywords ----------

@pytest.mark.parametrize("description, category", [
    # Part of a word isn't a match: these were mislabeled before whole-word matching
    ("SINGAPORE AIR", None),           # "gap"
    ("ROGERS PHONE", None),            # "pho"
    ("ESPRESSO BAR", None),            # "esso"
    ("FIDO MOBILE", None),             # "mobi"
    ("PUROLATOR DELIVERY", None),      # "deli"
    # A whole word is
    ("PHO HOA 123 VANCOUVER BC", "Restaurants"),
    ("ESSO 1234 VANCOUVER BC", "Transit"),
    ("GAP #123 VANCOUVER BC", "Shopping"),
    # The longest keyword wins
    ("UBER* EATS", "Restaurants"),     # "uber eats" over "uber"
    ("UBER* TRIP", "Rides"),
    ("PARKING TICKET", "Transit"),  # "parking" over "ticket"
    # A phrase matches run together or hyphenated too
    ("SAVEONFOODS #2231", "Groceries"),
    ("Save-On-Foods", "Groceries"),
])
def test_seed_keywords_match_whole_words(seeds, description, category):
    match = seeds.match(description)
    assert (match.category if match else None) == category


def test_seed_keywords_follow_your_categories():
    seeds = Seeds({"GROCERIES ": ["corner market"], "Gone": ["anything"]}, ["Groceries", "Shopping"])
    assert len(seeds) == 1, "a category you've removed is skipped"
    assert seeds.match("THE CORNER MARKET").category == "Groceries", "spelled the way you spell it"


def test_phrase_pattern():
    pattern = phrase_pattern("JJ Bean")
    assert pattern.search(merchant.words("SQ *JJ BEAN #23"))
    assert pattern.search(merchant.words("JJBEAN COFFEE"))
    assert not pattern.search(merchant.words("JJ BEANS"))
    assert phrase_pattern(" & ") is None


# ---------- Your rules ----------

def test_rules_match_words_or_a_regex_with_limits():
    jj = rule("jj bean")
    assert jj.matches("SQ *JJ BEAN #23 VANCOUVER BC", 500, CARD)
    assert not jj.matches("JJ BEANS", 500, CARD)
    assert jj.describe() == 'description has "jj bean"'

    amazon = rule("^amzn", "Shopping", is_regex=True, card="scotia_scene", min_cents=1000, max_cents=5000)
    assert amazon.matches("AMZN MKTP CA*2K3L45", 2000, "scotia_scene")
    assert not amazon.matches("AMZN MKTP CA*2K3L45", 2000, CARD)
    assert not amazon.matches("AMZN MKTP CA*2K3L45", 999, "scotia_scene")
    assert not amazon.matches("AMZN MKTP CA*2K3L45", 5001, "scotia_scene")
    assert not amazon.matches("PAYPAL *AMZN", 2000, "scotia_scene")
    assert amazon.describe() == "description matches /^amzn/, on Scotia Scene, $10.00 to $50.00"

    assert rule("(", is_regex=True) is None, "a regex that doesn't compile"
    assert rule("&") is None, "no words to match"


@pytest.mark.parametrize("description", [
    "SQ *JJ BEAN #23 VANCOUVER BC", "TST* MEAT & BREAD VANCOUVER BC", "PAYPAL *NETFLIX", "UBER* EATS",
    "AMZN MKTP CA*2K3L45ABC", "7-ELEVEN STORE 12345 VANCOUVER BC", "A&W #1234 NORTH VANCOUVER BC",
    "MCDONALD'S #400 BURNABY BC", "PETRO-CANADA 4412", "NETFLIX.COM", "Café Artigiano", "CITY OF VANCOUVER BC",
])
def test_a_rule_for_a_merchant_matches_its_own_transactions(description):
    """Ticking "Always use it for <merchant>" in the review list makes this rule."""
    assert rule(merchant.clean(description)).matches(description, 1000, CARD)


# ---------- Merchant memory ----------

def test_memory_goes_by_the_majority():
    memory = MerchantMemory(history([
        ("2025-01-03", "JJ BEAN #23", "Groceries", "legacy"),
        ("2025-02-03", "JJ BEAN #8", "Groceries", "legacy"),
        ("2025-03-03", "JJ BEAN #23", "Groceries", "legacy"),
        ("2025-04-03", "SQ *JJ BEAN", "Restaurants", "legacy"),
    ]))
    recall = memory.recall("JJ BEAN")
    assert recall.category == "Groceries"
    assert recall.confidence == pytest.approx(0.75 * (1 - 0.1 / 4))
    assert recall.reason == "3 of 4 past JJ BEAN transactions were Groceries"
    assert memory.recall("SOMEONE ELSE") is None


def test_your_own_labels_outweigh_older_ones():
    memory = MerchantMemory(history([
        ("2025-01-03", "JJ BEAN #23", "Groceries", "legacy"),
        ("2025-02-03", "JJ BEAN #23", "Groceries", "legacy"),
        ("2025-03-03", "JJ BEAN #23", "Groceries", "legacy"),
        ("2025-04-03", "JJ BEAN #23", "Restaurants", "manual"),
    ]))
    recall = memory.recall("JJ BEAN")
    assert (recall.category, recall.confidence) == ("Restaurants", YOURS_CONFIDENCE)
    assert recall.reason == "You labeled JJ BEAN as Restaurants on Apr 3, 2025"


# ---------- Putting them together ----------

def test_your_rules_win(seeds):
    categorizer = Categorizer(history([("2025-01-03", "JJ BEAN", "Groceries", "manual")]),
                              rules=[rule("jj bean")], seeds=seeds, use_model=False)
    [p] = predict(categorizer, "SQ *JJ BEAN #23")
    assert (p.category, p.source, p.confidence) == ("Restaurants", "rule", 1.0)
    assert p.reason == 'Your rule: description has "jj bean"'


def test_past_labels_win_over_keywords(seeds):
    categorizer = Categorizer(history([("2025-01-03", "STARBUCKS 0123", "Groceries", "manual")]), seeds=seeds,
                              use_model=False)
    [p] = predict(categorizer, "STARBUCKS 0999 VANCOUVER BC")
    assert (p.category, p.source) == ("Groceries", "memory")
    assert p.suggestions == ["Groceries", "Restaurants"], "the keyword's category is still suggested"


def test_keywords_label_merchants_you_havent_labeled(seeds):
    categorizer = Categorizer(history([]), seeds=seeds, use_model=False)
    [known, unknown] = predict(categorizer, "SAVE ON FOODS #2231", "KINTSUGI CERAMICS")
    assert (known.category, known.source, known.confidence) == ("Groceries", "seed", SEED_CONFIDENCE)
    assert known.reason == 'The keyword "save on foods" (rule_mapping.json)'
    assert (unknown.category, unknown.source, unknown.suggestions) == (None, None, [])
    assert unknown.reason == "A merchant it hasn't seen, with no keyword it knows"


def test_unsure_guesses_are_left_uncategorized_with_suggestions(seeds):
    categorizer = Categorizer(history([
        ("2025-01-03", "ZORBAS", "Groceries", "legacy"),
        ("2025-02-03", "ZORBAS", "Restaurants", "legacy"),
        ("2025-03-03", "ZORBAS", "Shopping", "legacy"),
    ]), seeds=seeds, use_model=False)
    [p] = predict(categorizer, "ZORBAS")
    assert p.confidence < REVIEW_THRESHOLD
    assert (p.category, p.source) == (None, None)
    assert p.reason == "Not sure. Best guess: Shopping (32%)"
    assert sorted(p.suggestions) == ["Groceries", "Restaurants", "Shopping"]


def test_it_learns_only_from_labels_you_set():
    """Its own guesses, however sure, aren't learned from: a wrong one would only get surer."""
    labeled = history([
        ("2025-01-03", "JJ BEAN", "Groceries", "model", 0.6),
        ("2025-01-04", "SAVE ON FOODS", "Groceries", "seed", 0.9),
        ("2025-01-05", "PHO HOA", "Groceries", "memory", 0.99),
        ("2025-01-06", "IKEA", "Shopping", "manual"),
        ("2025-01-07", "COMPASS", "Transportation", "rule"),
        ("2025-01-08", "SAFEWAY", "Groceries", "legacy"),
    ])
    assert trusted(labeled)["description"].tolist() == ["IKEA", "COMPASS", "SAFEWAY"]

    categorizer = Categorizer(labeled, use_model=False)
    assert categorizer.learned_from == 3
    [p] = predict(categorizer, "PHO HOA")
    assert p.source != "memory", "its own sure guess about Pho Hoa didn't teach it anything"


# ---------- The model ----------

MODEL_MERCHANTS = {
    "Restaurants": ["PIZZERIA NAPOLI", "PIZZA GARDEN", "SUSHI KAZU", "SUSHI MIYABI", "RAMEN DANBO", "TACOFINO",
                    "NOODLE BOX", "BURGER SHACK"],
    "Groceries": ["FRESH MARKET", "FARM MARKET", "GREENGROCER LANE", "BUTCHER BLOCK", "BAKERY MAISON",
                  "FISH MONGER", "FRUITICANA", "PRODUCE STAND"],
    "Transportation": ["PETRO GAS BAR", "CHEVRON GAS", "HUSKY GAS", "PARKADE ONE", "IMPARK LOT", "EVO CARSHARE",
                       "MODO CARSHARE", "TRANSIT FARE"],
}


def model_history():
    rows = [(f"2025-0{month}-{day + 1:02d}", name, category, "manual")
            for category, names in MODEL_MERCHANTS.items() for day, name in enumerate(names) for month in (1, 2)]
    return history(rows)


def test_the_model_recognizes_merchants_it_hasnt_seen():
    categorizer = Categorizer(model_history(), use_model=True)
    assert categorizer.summary()["model_examples"] == 48
    predictions = predict(categorizer, "PIZZA PALACE", "SUSHI HOUSE", "GAS BAR 24", "MARKET ON MAIN")
    assert [(p.category, p.source) for p in predictions] == [
        ("Restaurants", "model"), ("Restaurants", "model"), ("Transportation", "model"), ("Groceries", "model")]
    assert predictions[0].reason == "Similar to PIZZA GARDEN (Restaurants)"
    # From so few examples it's sure enough to suggest, but not to label without asking you
    assert all(REVIEW_THRESHOLD <= p.confidence < categorize.AUTO_THRESHOLD for p in predictions)


def test_the_model_needs_enough_examples():
    categorizer = Categorizer(history([("2025-01-03", "PIZZA GARDEN", "Restaurants", "manual"),
                                       ("2025-01-04", "FRESH MARKET", "Groceries", "manual")]))
    assert categorizer.model is None and categorizer.summary()["model"] is False


def test_without_scikit_learn_the_rest_still_works(seeds, monkeypatch):
    monkeypatch.setitem(sys.modules, "sklearn", None)
    monkeypatch.setitem(sys.modules, "sklearn.feature_extraction.text", None)
    assert not categorize.model_available()

    categorizer = Categorizer(model_history(), seeds=seeds)
    assert categorizer.model is None
    [known, keyword] = predict(categorizer, "PIZZA GARDEN", "SAVE ON FOODS")
    assert (known.category, known.source) == ("Restaurants", "memory")
    assert (keyword.category, keyword.source) == ("Groceries", "seed")


# ---------- Rules and your past transactions ----------

def test_a_new_rule_relabels_guesses_but_not_your_labels(data_dir):
    write_root_csv(data_dir, [
        ["2025-01-01", 5.0, "JJ BEAN COFFEE", CARD, "Groceries", "Needs"],   # from the old CSV
        *[[f"2025-0{month}-01", 5.0, "JJ BEAN COFFEE", CARD, "Uncategorized", "Unknown"] for month in range(2, 7)],
    ])
    db.init_db()
    jan, feb, mar, apr, may, jun = repo.load_transactions().sort_values("Date")["id"].tolist()
    repo.set_category([mar], "Groceries")  # yours
    repo.set_category([apr], "Groceries", source="seed", confidence=0.9)
    repo.set_category([may], "Groceries", source="model", confidence=0.6)
    repo.set_category([jun], "Groceries", source="rule", confidence=1.0)

    rule_id = repo.add_rule("jj bean", "Restaurants")
    [new_rule] = [categorize.Rule.from_row(row) for _, row in repo.rules().iterrows()]
    assert sorted(categorize.rule_matches(new_rule)) == sorted([feb, apr, may, jun])

    before = categorize.apply_rule(rule_id)
    assert sorted(row["id"] for row in before) == sorted([feb, apr, may, jun])
    df = repo.load_transactions().set_index("id")
    assert df.loc[[jan, feb, mar, apr, may, jun], "Category"].tolist() == [
        "Groceries", "Restaurants", "Groceries", "Restaurants", "Restaurants", "Restaurants"]
    assert df.loc[feb, "Source"] == "rule" and df.loc[feb, "Reason"] == 'Your rule: description has "jj bean"'

    repo.restore(before)
    assert repo.load_transactions().set_index("id").loc[feb, "Category"] == "Uncategorized"


# ---------- The backtest ----------

def test_the_backtest_needs_two_months(data_dir):
    assert backtest.run(history=history([("2025-01-03", "IKEA", "Shopping", "manual")]), threshold=0.85) is None
    assert "Not enough history yet" in backtest.report(None)


def test_the_backtest_replays_each_month_with_what_came_before(data_dir):
    new_each_month = ["KINTSUGI CERAMICS", "ZORBAS", "HARBOUR KAYAKS", "GREENLEAF NURSERY", "BIRDHOUSE"]
    rows = []
    for month in range(1, 7):
        rows += [(f"2025-0{month}-05", "SAVE ON FOODS #2231", "Groceries", "legacy"),
                 (f"2025-0{month}-06", "IKEA RICHMOND BC", "Shopping", "manual")]
        if month > 1:
            rows.append((f"2025-0{month}-07", new_each_month[month - 2], "Recreation/entertainment", "manual"))

    result = backtest.run(history=history(rows), months=12, threshold=0.85, use_model=False)
    assert result["months"] == ["2025-02", "2025-03", "2025-04", "2025-05", "2025-06"]
    assert result["tested"] == 15
    assert result["top1"] == pytest.approx(10 / 15), "the merchants it hasn't seen get no suggestion"
    at_85 = next(row for row in result["by_threshold"] if row["threshold"] == 0.85)
    assert (at_85["count"], at_85["accuracy"]) == (10, 1.0)
    assert result["by_source"]["memory"]["count"] == 10

    assert backtest.run(history=history(rows), months=2, threshold=0.85, use_model=False)["months"] == [
        "2025-05", "2025-06"]
    assert backtest.report(result).startswith("Replayed 5 months (2025-02 to 2025-06), 15 transactions.")
