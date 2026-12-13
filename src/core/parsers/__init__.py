"""
Statement readers, one module per format. Each module has:

- FORMAT: a name to show the user.
- detect(raw, filename) -> bool: recognizes the format from the file's contents.
- parse(raw, filename) -> ParsedStatement.

To support another statement, add a module and list it in PARSERS.

In demo mode only Demo Bank statements are read, so a visitor's own files
are never opened on the demo's server.
"""
from config import settings
from . import bmo_csv, bmo_pdf, demobank_csv, scotia_csv, scotia_pdf
from .common import CARD_NAMES, COLUMNS, ParsedStatement, StatementError, card_label, is_pdf

# Checked in order; the first that recognizes a file reads it. BMO PDFs come
# before Scotia PDFs, because a BMO statement can mention Scotiabank.
PARSERS = (bmo_pdf, scotia_pdf, bmo_csv, scotia_csv, demobank_csv)
DEMO_PARSERS = (demobank_csv,)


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
    for parser in DEMO_PARSERS if settings.DEMO_MODE else PARSERS:
        if parser.detect(raw, filename):
            try:
                return parser.parse(raw, filename)
            except StatementError:
                raise
            except (ValueError, KeyError) as e:
                raise StatementError(f"Couldn't read this {parser.FORMAT} file: {e}") from e

    if settings.DEMO_MODE:
        raise StatementError("The demo only takes statements from Demo Bank, its made-up bank. "
                             "Get one below, then drop it here.")
    if is_pdf(raw):
        raise StatementError("This PDF doesn't look like a BMO CashBack statement, the only PDF supported so far.")
    raise StatementError("Unrecognized file. Upload a BMO or Scotia CSV export, or a BMO PDF statement.")


__all__ = ["CARD_NAMES", "COLUMNS", "PARSERS", "ParsedStatement", "StatementError", "card_label", "parse_statement"]
