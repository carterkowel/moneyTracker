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
