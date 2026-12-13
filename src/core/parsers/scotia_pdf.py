"""
Scotiabank PDF statements: recognized, but not read yet. A reader needs the
layout of a real statement, so this waits until one is available locally.
"""
import re

from .common import StatementError, is_pdf, pdf_text

FORMAT = "Scotia PDF"


def detect(raw, filename=""):
    return is_pdf(raw) and re.search(r"scotia", pdf_text(raw), re.IGNORECASE) is not None


def parse(raw, filename=""):
    raise StatementError(
        "Scotia PDF statements aren't supported yet. Upload the CSV export from Scotia online banking instead."
    )
