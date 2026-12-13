"""
Statement readers, one module per format. Each module has:

- FORMAT: a name to show the user.
- detect(raw, filename) -> bool: recognizes the format from the file's contents.
- parse(raw, filename) -> ParsedStatement.

To support another statement, add a module and list it in PARSERS.
"""
from . import bmo_csv, bmo_pdf, scotia_csv, scotia_pdf
from .common import CARD_NAMES, COLUMNS, ParsedStatement, StatementError, card_label, is_pdf

# Checked in order; the first that recognizes a file reads it. BMO PDFs come
# before Scotia PDFs, because a BMO statement can mention Scotiabank.
PARSERS = (bmo_pdf, scotia_pdf, bmo_csv, scotia_csv)


def parse_statement(raw, filename=""):
    """
    Recognize a statement and read its transactions.

    Args:
        raw (bytes): The file's contents.
        filename (str): The name the browser sent. Only used as a hint, by
            formats that can't tell their card from their contents.

    Returns:
        ParsedStatement

    Raises:
        StatementError: If the file isn't a supported statement or can't be read.
    """
    for parser in PARSERS:
        if parser.detect(raw, filename):
            try:
                return parser.parse(raw, filename)
            except StatementError:
                raise
            except (ValueError, KeyError) as e:
                raise StatementError(f"Couldn't read this {parser.FORMAT} file: {e}") from e

    if is_pdf(raw):
        raise StatementError("This PDF doesn't look like a BMO CashBack statement, the only PDF supported so far.")
    raise StatementError("Unrecognized file. Upload a BMO or Scotia CSV export, or a BMO PDF statement.")


__all__ = ["CARD_NAMES", "COLUMNS", "PARSERS", "ParsedStatement", "StatementError", "card_label", "parse_statement"]
