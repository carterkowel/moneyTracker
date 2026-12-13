"""The merchant-name cleaner, on descriptions written the way banks print them."""
import pytest

from core import merchant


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
