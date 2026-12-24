"""Statement readers (core/parsers/). Every statement here is made up."""
import pandas as pd
import pytest

from core.parsers import StatementError, card_label, parse_statement
from support import (
    BMO_CSV, BMO_CSV_EMPTY, BMO_OLD_PDF_LINES, BMO_PDF_LINES, SCOTIA_CSV, SCOTIA_PDF_LINES, make_pdf,
)


def test_bmo_csv():
    statement = parse_statement(BMO_CSV, "anything.csv")
    df = statement.transactions

    assert (statement.card, statement.format_name) == ("bmo_cashback", "BMO CashBack CSV")
    assert list(df.columns) == ["Date", "Amount", "Description", "Card"]
    assert df["Amount"].tolist() == [45.67, -20.00, -500.00, 12.50, -25.00]  # credits are negative
    assert str(df["Date"].dtype).startswith("datetime64")
    assert (statement.period_start, statement.period_end) == (pd.Timestamp("2025-11-03"), pd.Timestamp("2025-11-15"))
    assert statement.matches_subtotal is None, "a CSV has no subtotal to check against"


def test_empty_bmo_csv():
    statement = parse_statement(BMO_CSV_EMPTY, "bmo.csv")
    assert statement.transactions.empty and statement.period_start is None


def test_scotia_csv_card_comes_from_the_file_name():
    for name, card in [("Scene_Nov2025.csv", "scotia_scene"), ("MOMENTUM.csv", "scotia_momentum")]:
        statement = parse_statement(SCOTIA_CSV, name)
        assert set(statement.transactions["Card"]) == {card}
        assert statement.transactions["Amount"].tolist() == [54.32, 18.20, -310.00, -200.00, -15.00]

    # Without a hint the card is left for you to choose when importing
    statement = parse_statement(SCOTIA_CSV, "statement.csv")
    assert statement.card is None and statement.transactions["Card"].isna().all()


def test_csv_that_isnt_utf8():
    raw = SCOTIA_CSV.replace(b"LOBLAWS 1234", "CAFÉ DÉPÔT".encode("latin-1"))
    statement = parse_statement(raw, "scene.csv")
    assert statement.transactions["Description"].iloc[0] == "CAFÉ DÉPÔT"


def test_bmo_pdf_current_layout():
    statement = parse_statement(make_pdf(BMO_PDF_LINES), "anything.pdf")
    df = statement.transactions

    assert statement.format_name == "BMO CashBack PDF" and statement.matches_subtotal is True
    assert sorted(df["Amount"]) == [-500.00, -20.00, 12.50, 45.67]
    assert (statement.period_start, statement.period_end) == (pd.Timestamp("2025-11-03"), pd.Timestamp("2025-12-02"))


def test_bmo_pdf_old_layout_across_new_year():
    df = parse_statement(make_pdf(BMO_OLD_PDF_LINES), "x.pdf").transactions.sort_values("Date")
    assert df["Amount"].tolist() == [45.67, 12.50, -500.00]
    assert df["Date"].dt.year.tolist() == [2022, 2022, 2023]


def test_bmo_pdf_purchase_made_before_the_period():
    # Bought Oct. 31 and posted Nov. 3, the first day of a Nov. 3 - Dec. 2 statement
    lines = (BMO_PDF_LINES[:5] + ["Oct. 31", "Nov. 3", "SHOPPERS DRUG MART #0123 VANCOUVER BC", "10.00"]
             + BMO_PDF_LINES[5:-1] + ["$68.17"])
    statement = parse_statement(make_pdf(lines), "bmo.pdf")
    df = statement.transactions
    assert statement.matches_subtotal is True
    assert df.loc[df["Amount"] == 10.00, "Date"].tolist() == [pd.Timestamp("2025-10-31")]


def test_bmo_pdf_across_new_year_with_a_purchase_from_before_the_period():
    lines = ["BMO CashBack Mastercard", "Statement period", "Dec. 3, 2025 - Jan. 2, 2026",
             "TRANS DATE POSTING DATE DESCRIPTION AMOUNT ($)", "Card number: XXXX XXXX XXXX 1234",
             "Nov. 30", "Dec. 3", "SHOPPERS DRUG MART #0123 VANCOUVER BC", "10.00",
             "Dec. 31", "Jan. 1", "SAVE ON FOODS #2231 VANCOUVER BC", "45.67",
             "Jan. 1", "Jan. 2", "STARBUCKS 0123 VANCOUVER BC", "12.50",
             "Subtotal for card number XXXX XXXX XXXX 1234", "$68.17"]
    df = parse_statement(make_pdf(lines), "bmo.pdf").transactions.sort_values("Date")
    assert df["Date"].dt.strftime("%Y-%m-%d").tolist() == ["2025-11-30", "2025-12-31", "2026-01-01"]


def test_bmo_pdf_old_layout_purchase_made_before_the_period():
    lines = list(BMO_OLD_PDF_LINES)
    lines[lines.index("+$58.17")] = "+$63.17"
    at = lines.index("Card Number: 5191 2300 0000 1234") + 1
    lines[at:at] = ["Nov. 30", "Dec. 3", "LONDON DRUGS 12 VANCOUVER BC", "1234567890120", "5.00"]
    df = parse_statement(make_pdf(lines), "bmo.pdf").transactions
    assert df.loc[df["Amount"] == 5.00, "Date"].tolist() == [pd.Timestamp("2022-11-30")]


@pytest.mark.parametrize("month, day, start, end, expected", [
    ("Oct", 31, "2025-11-03", "2025-12-02", "2025-10-31"),  # bought before the period, posted in it
    ("Nov", 15, "2025-11-03", "2025-12-02", "2025-11-15"),
    ("Nov", 30, "2025-12-03", "2026-01-02", "2025-11-30"),  # a period that runs into the new year
    ("Jan", 1, "2025-12-03", "2026-01-02", "2026-01-01"),
    ("Dec", 30, "2026-01-03", "2026-02-02", "2025-12-30"),  # bought last year, on January's statement
    ("Feb", 29, "2024-02-03", "2024-03-02", "2024-02-29"),
])
def test_bmo_pdf_transaction_years(month, day, start, end, expected):
    from core.parsers.bmo_pdf import transaction_date
    period = (pd.Timestamp(start), pd.Timestamp(end))
    assert transaction_date(month, day, period) == pd.Timestamp(expected)


def test_bmo_pdf_impossible_date():
    from core.parsers.bmo_pdf import transaction_date
    with pytest.raises(ValueError):
        transaction_date("Feb", 30, (pd.Timestamp("2025-02-03"), pd.Timestamp("2025-03-02")))


# Pieces of a current-layout statement, for the variations below
BMO_TOP = BMO_PDF_LINES[:5]  # the card's name, the period, the column headings and the card number
SAVE_ON = ["Nov. 3", "Nov. 4", "SAVE ON FOODS #2231 VANCOUVER BC", "45.67"]
STARBUCKS = ["Nov. 12", "Nov. 13", "STARBUCKS 0123 VANCOUVER BC", "12.50"]


def bmo_subtotal(amount):
    return ["Subtotal for card number XXXX XXXX XXXX 1234", amount]


def read_bmo(*pages):
    """(date, amount, description) for each transaction read from a made-up statement, in date order."""
    df = parse_statement(make_pdf(*pages), "bmo.pdf").transactions.sort_values("Date")
    return list(zip(df["Date"].dt.strftime("%m-%d"), df["Amount"], df["Description"]))


def test_bmo_pdf_over_two_pages():
    page_2 = ["BMO CashBack Mastercard", "Page 2 of 2", BMO_TOP[3], BMO_TOP[4]] + STARBUCKS + bmo_subtotal("$58.17")
    expected = [("11-03", 45.67, "SAVE ON FOODS #2231 VANCOUVER BC"), ("11-12", 12.50, "STARBUCKS 0123 VANCOUVER BC")]
    assert read_bmo(BMO_TOP + SAVE_ON + ["(continued on next page)", "Page 1 of 2"], page_2) == expected
    # Without the "continued" line, the next page's column headings end the first page's list
    assert read_bmo(BMO_TOP + SAVE_ON + ["Page 1 of 2"], page_2) == expected


def test_bmo_pdf_skips_lines_between_transactions():
    """Such as a note under a purchase in another currency, or a page's footer."""
    lines = (BMO_TOP + ["Nov. 5", "Nov. 6", "NETFLIX.COM LOS GATOS CA", "21.60", "USD 15.49 @ 1.394448"]
             + ["Page 1 of 1"] + SAVE_ON + bmo_subtotal("$67.27"))
    assert read_bmo(lines) == [("11-03", 45.67, "SAVE ON FOODS #2231 VANCOUVER BC"),
                               ("11-05", 21.60, "NETFLIX.COM LOS GATOS CA")]


@pytest.mark.parametrize("printed", [
    ["Nov. 3", "Nov. 4", "AMAZON.CA*AB12C3", "AMAZON.CA ON"],  # a description over two lines
    ["Nov. 3 Nov. 4", "AMAZON.CA*AB12C3 AMAZON.CA ON"],  # both dates on one line
    ["Nov. 3 Nov. 4 AMAZON.CA*AB12C3", "AMAZON.CA ON"],  # the description starting beside them
    ["Nov. 3", "Nov. 4 AMAZON.CA*AB12C3 AMAZON.CA ON"],
])
def test_bmo_pdf_keeps_every_part_of_a_description(printed):
    lines = BMO_TOP + printed + ["1,234.56"] + bmo_subtotal("$1,234.56")
    assert read_bmo(lines) == [("11-03", 1234.56, "AMAZON.CA*AB12C3 AMAZON.CA ON")]


def test_bmo_pdf_subtotal_beside_its_heading():
    lines = BMO_TOP + SAVE_ON + STARBUCKS + ["Subtotal for card number XXXX XXXX XXXX 1234 $58.17"]
    assert [amount for _, amount, _ in read_bmo(lines)] == [45.67, 12.50]


def test_bmo_pdf_with_an_amount_it_cant_place_is_refused():
    """A purchase in US dollars with its USD amount on a line of its own: refused, not imported at the wrong amount."""
    lines = BMO_TOP + ["Nov. 5", "Nov. 6", "NETFLIX.COM LOS GATOS CA", "15.49", "21.60"] + SAVE_ON + bmo_subtotal("$67.27")
    with pytest.raises(StatementError, match=r"add up to \$61\.16, but its subtotal is \$67\.27"):
        parse_statement(make_pdf(lines), "bmo.pdf")


@pytest.mark.parametrize("line, is_date", [
    ("Nov. 3", True), ("NOV 3", True), ("Sept. 5", True), ("Sep 5", True), ("June 30", True),
    ("Nov. 3 Nov. 4", True), ("Nov. 3 SAVE ON FOODS", True),
    ("USD 15.49 @ 1.394448", False), ("MARKET 12", False), ("Mayfair 24", False), ("Dec. 2, 2025", False),
    ("Card number: XXXX XXXX XXXX 1234", False), ("Nov.3", False),
])
def test_bmo_pdf_what_starts_a_transaction(line, is_date):
    from core.parsers.bmo_pdf import DATE_AT_START
    assert bool(DATE_AT_START.fullmatch(line)) is is_date


def test_bmo_pdf_old_layout_spells_september_sept():
    lines = list(BMO_OLD_PDF_LINES)
    lines[lines.index("Dec. 3, 2022 - Jan. 2, 2023")] = "Aug. 17, 2022 - Sept. 16, 2022"
    lines[lines.index("Dec. 5"):lines.index("Dec. 5") + 2] = ["Sept. 5", "Sept. 6"]
    lines[lines.index("Dec. 28"):lines.index("Dec. 28") + 2] = ["Aug. 28", "Aug. 29"]
    lines[lines.index("Jan. 1"):lines.index("Jan. 1") + 2] = ["Sept. 1", "Sept. 2"]
    df = parse_statement(make_pdf(lines), "bmo.pdf").transactions.sort_values("Date")
    assert df["Date"].dt.strftime("%Y-%m-%d").tolist() == ["2022-08-28", "2022-09-01", "2022-09-05"]


def test_bmo_pdf_that_doesnt_add_up_is_refused():
    lines = BMO_PDF_LINES[:-1] + ["$99.99"]
    with pytest.raises(StatementError, match=r"add up to \$58\.17, but its subtotal is \$99\.99"):
        parse_statement(make_pdf(lines), "bmo.pdf")


def test_bmo_pdf_without_a_period_says_what_is_missing():
    lines = [line for line in BMO_PDF_LINES if line not in ("Statement period", "Nov. 3, 2025 - Dec. 2, 2025")]
    with pytest.raises(StatementError, match="Couldn't find the statement period in this statement."):
        parse_statement(make_pdf(lines), "bmo.pdf")


@pytest.mark.parametrize("raw, message", [
    (make_pdf(SCOTIA_PDF_LINES), "Scotia PDF statements aren't supported yet"),
    (make_pdf(["Hello", "Some other bank"]), "doesn't look like a BMO CashBack statement"),
    (b"%PDF-1.4\nthis is not really a pdf", "Couldn't open this PDF"),
    (b"hello", "Unrecognized file"),
    (b"a,b,c\n1,2,3\n", "Unrecognized file"),
])
def test_other_files_get_clear_errors(raw, message):
    with pytest.raises(StatementError, match=message):
        parse_statement(raw, "statement")


def test_card_labels():
    assert card_label("bmo_cashback") == "BMO CashBack"
    assert card_label("some_new_card") == "some_new_card"
    assert card_label("") == "No card"
