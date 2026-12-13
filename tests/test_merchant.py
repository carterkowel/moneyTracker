"""The merchant-name cleaner, on descriptions written the way banks print them."""
import json

import pytest

from config import settings
from core import db, merchant


@pytest.mark.parametrize("description, name", [
    # Payment processors' prefixes
    ("SQ *JJ BEAN #23 VANCOUVER BC", "JJ BEAN"),
    ("TST* MEAT & BREAD VANCOUVER BC", "MEAT & BREAD"),
    ("PAYPAL *NETFLIX", "NETFLIX"),
    ("DD *DOORDASH PIZZAHUT", "DOORDASH PIZZAHUT"),
    # A star inside the name, or before a reference code
    ("UBER* EATS", "UBER EATS"),
    ("AMZN MKTP CA*2K3L45ABC", "AMZN MKTP CA"),
    # Store numbers, reference numbers and what follows them
    ("SAVE ON FOODS #2231 VANCOUVER BC", "SAVE ON FOODS"),
    ("STARBUCKS 0123 VANCOUVER BC", "STARBUCKS"),
    ("7-ELEVEN STORE 12345 VANCOUVER BC", "7-ELEVEN"),
    ("A&W #1234 NORTH VANCOUVER BC", "A&W"),
    ("MCDONALD'S #400 BURNABY BC", "MCDONALD'S"),
    ("AIR CANADA 0142345678901", "AIR CANADA"),
    ("SPOTIFY P1A2B3C4D5", "SPOTIFY"),
    ("BEST BUY #00954 SEATTLE WA", "BEST BUY"),
    # The city and province at the end
    ("IKEA RICHMOND BC", "IKEA"),
    ("THE KEG STEAKHOUSE NORTH VANCOUVER BC", "THE KEG STEAKHOUSE"),
    ("COMPASS ACCOUNT VANCOUVER BC", "COMPASS ACCOUNT"),
    # ...except when the city is part of the name
    ("CITY OF VANCOUVER BC", "CITY OF VANCOUVER"),
    # Words that only look like a province or a code stay
    ("BC FERRIES", "BC FERRIES"),
    ("PETRO-CANADA 4412", "PETRO-CANADA"),
    ("NETFLIX.COM", "NETFLIX.COM"),
    # Accents and lowercase
    ("Café Artigiano", "CAFE ARTIGIANO"),
    # Purchases in another currency, as BMO prints them
    ("USD 12.50@1.3650 UBER TRIP 8005928996 CA", "UBER TRIP"),
    ("EUR7.25@1.3406 UBER *LIME HELP.UBER.C Amsterdam NLD", "UBER LIME"),
    # Processors as Scotiabank prints them, without a star
    ("ls blue fern cafe", "BLUE FERN CAFE"),
    ("tst-copper kettle bistro", "COPPER KETTLE BISTRO"),
    ("dd/doordashpizzaplace", "DOORDASHPIZZAPLACE"),
    # Store numbers in front, or glued to the name
    ("#412 sport chek", "SPORT CHEK"),
    ("# 412 sport chek", "SPORT CHEK"),
    ("SQ *#5990 HARBOUR POKE Vancouver BC", "HARBOUR POKE"),
    ("SHOPPERSDRUGMART1234 VANCOUVER BC", "SHOPPERSDRUGMART"),
    ("CAMPUS FOOD-12345 BURNABY BC", "CAMPUS FOOD"),
    # ...but a number that's part of the name stays
    ("12th street noodle", "12TH STREET NOODLE"),
    ("cafe88", "CAFE88"),
    # "STORE" goes only when a store number follows it
    ("your dollar store", "YOUR DOLLAR STORE"),
    ("A&W STORE# 0751 VANCOUVER BC", "A&W"),
])
def test_clean(description, name):
    assert merchant.clean(description) == name


def test_clean_keeps_words_when_unsure():
    assert merchant.clean("SINGAPORE AIR") == "SINGAPORE AIR"
    assert merchant.clean("ROGERS PHONE") == "ROGERS PHONE"
    assert merchant.clean("") == "" and merchant.clean(None) == ""


def test_key_compares_names_whatever_their_punctuation():
    assert merchant.key("MCDONALD'S") == merchant.key("McDonalds") == "MCDONALDS"
    assert merchant.key("A&W") == "AW"
    assert merchant.key("NETFLIX.COM") == "NETFLIX COM"
    assert merchant.key("  Café   Artigiano ") == "CAFE ARTIGIANO"
    assert merchant.key("") == "" and merchant.key(None) == ""


def test_words_are_for_whole_word_matching():
    assert merchant.words("SQ *JJ BEAN #23") == "sq jj bean 23"
    assert merchant.words("MCDONALD'S") == "mcdonalds"
    assert merchant.words("A&W") == "aw"
    assert merchant.words("PETRO-CANADA") == "petro canada"
    assert merchant.words("Café") == "cafe"


# ---------- Names one merchant goes by (config/merchant_aliases.json, and yours) ----------

@pytest.fixture
def own_folder(tmp_path, monkeypatch):
    """A data folder with no alias file of yours yet."""
    monkeypatch.setattr(settings, "PERSONAL_DIR", str(tmp_path))
    return tmp_path


def write_aliases(folder, names):
    (folder / merchant.PERSONAL_ALIASES).write_text(json.dumps({"names": names}), encoding="utf-8")


@pytest.mark.parametrize("description, name", [
    ("AMZN MKTP CA*2K3L45ABC", "AMAZON"),
    ("COMPASS WEB BURNABY BC", "COMPASS CARD"),
    ("UBER CANADA/UBEREATS TORONTO", "UBER EATS"),
    ("UBER CANADA/UBERTRIP TORONTO", "UBER TRIP"),
    ("EVOCARSHARE BURNABY BC", "EVO CAR SHARE"),
    ("MCDONALDS #123 VANCOUVER BC", "MCDONALD'S"),
    ("EVOLVE STRENGTH POST", "EVOLVE STRENGTH POST"),  # a gym, not Evo
    ("COMPASS COFFEE", "COMPASS COFFEE"),  # another business that starts the same way
    ("SAVE ON FOODS #2231 VANCOUVER BC", "SAVE ON FOODS"),
])
def test_name_puts_one_merchants_names_together(own_folder, description, name):
    assert merchant.name(description) == name


def test_your_own_names_win_and_stay_out_of_the_demo(own_folder, monkeypatch):
    before = merchant.version()
    write_aliases(own_folder, {"KIN'S FARM MARKET": ["KINS FARM*"], "AMAZON SHOP": ["AMZN"]})
    assert merchant.name("KIN'S FARM KER VANCOUVER BC") == "KIN'S FARM MARKET"
    assert merchant.name("AMZN") == "AMAZON SHOP"
    assert merchant.version() != before, "stored names are worked out again"
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    assert merchant.name("KIN'S FARM KER VANCOUVER BC") == "KIN'S FARM KER"


def test_a_file_that_cant_be_read_is_skipped(own_folder, capsys):
    (own_folder / merchant.PERSONAL_ALIASES).write_text("{not json", encoding="utf-8")
    assert merchant.name("AMZN MKTP CA*X1") == "AMAZON"
    assert "Couldn't read the merchant names" in capsys.readouterr().out


def test_stored_names_follow_your_alias_file(data_dir):
    with db.connect() as conn:
        conn.execute("INSERT INTO transactions (date, amount_cents, description_raw, merchant, card, category, "
                     "category_source) VALUES ('2025-01-02', 299, 'KINS FARM KER VANCOUVER BC', 'KINS FARM KER', "
                     "'bmo_cashback', 'Groceries', 'legacy')")
        assert db.fill_merchants(conn) == 0
    write_aliases(data_dir, {"KIN'S FARM MARKET": ["KINS FARM*"]})
    with db.connect() as conn:
        before = db.get_meta(conn, "labels_version", 0)
        assert db.fill_merchants(conn) == 1
        assert conn.execute("SELECT merchant FROM transactions").fetchone()[0] == "KIN'S FARM MARKET"
        assert db.get_meta(conn, "labels_version", 0) == before + 1, "the categorizer learns the new names"
