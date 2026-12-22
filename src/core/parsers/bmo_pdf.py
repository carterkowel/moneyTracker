"""
BMO CashBack Mastercard: PDF statements, in both the current layout and the
one used until early 2023. The transactions are checked against the
statement's subtotal before they are accepted.
"""
import math
import re
from datetime import datetime

import pandas as pd

from .common import StatementError, is_pdf, make_statement, pdf_text

CARD = "bmo_cashback"
FORMAT = "BMO CashBack PDF"

# Column headings that only BMO PDF statements print above their transactions
HEADERS = (
    re.compile(r"TRANS\s+DATE\s+POSTING\s+DATE\s+DESCRIPTION\s+AMOUNT", re.IGNORECASE),  # current layout
    re.compile(r"DATE\s+DESCRIPTION\s+REFERENCE NO\.\s+AMOUNT", re.IGNORECASE),  # layout up to early 2023
)

# e.g. "Nov. 3, 2025 - Dec. 2, 2025"
PERIOD = re.compile(r"([A-Za-z]+)\.?\s+(\d{1,2}),\s+(\d{4})\s*-\s*([A-Za-z]+)\.?\s+(\d{1,2}),\s+(\d{4})")

MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
         r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")

# A month and day at the start of a line, e.g. "Nov. 3", and whatever follows it on the line
DATE_AT_START = re.compile(MONTH + r"\.?\s+(\d{1,2})(?!\S)\s*(.*)", re.IGNORECASE)

# A line holding only a transaction's amount, e.g. "19.99", "1,234.56" or "450.00 CR"
AMOUNT_LINE = re.compile(r"\$?\s*-?\d{1,3}(?:,\d{3})*\.\d{2}(?:\s*CR)?")

# A dollar amount at the end of a line, e.g. "$1,234.56" or "+$58.17"
AMOUNT_AT_END = re.compile(r"([-+])?\$?\s*(\d{1,3}(?:,\d{3})*\.\d{2})\s*$")


def detect(raw, filename=""):
    return is_pdf(raw) and any(header.search(pdf_text(raw)) for header in HEADERS)


def parse(raw, filename=""):
    text = pdf_text(raw)
    lines = text.splitlines()
    if "Grocery Bonus" in text:
        # old format of statement
        info = extract_old_statement_info(lines)
        df = extract_old_statement_transactions(text, info["period"])
    else:
        info = extract_statement_info(lines)
        df = extract_statement_transactions(text, info["period"])

    subtotal_sanity_check(df, info["subtotal"])

    return make_statement(df, CARD, FORMAT, period=info["period"], matches_subtotal=True)


# Helper Functions:
def transaction_date(month, day, period):
    """
    The full date of a transaction the statement prints as a month and day.

    The year is the one that puts the date nearest the statement period: a
    purchase can be made a few days before the period starts and posted inside
    it (Oct. 31 on a Nov. 3 - Dec. 2 statement), and a period can run from
    December into January.

    Args:
        month (str): 3-letter month, e.g. 'Oct'.
        day (int): Day of the month.
        period (tuple): The statement's first and last day (pd.Timestamp).

    Raises:
        ValueError: If the month and day don't make a date.
    """
    start, end = period
    best = None
    for year in sorted({start.year - 1, start.year, end.year}):
        try:
            date = pd.Timestamp(datetime.strptime(f"{year} {month} {day}", "%Y %b %d"))
        except ValueError:
            continue  # e.g. Feb. 29 in a year without one
        gap = 0 if start <= date <= end else min(abs((date - start).days), abs((date - end).days))
        if best is None or gap < best[0]:
            best = (gap, date)
    if best is None:
        raise ValueError(f"'{month} {day}' isn't a date")
    return best[1]


def parse_period(text):
    """
    Read a statement period such as 'Nov. 3, 2025 - Dec. 2, 2025'.

    Returns:
        tuple or None: ({'Nov': 2025, 'Dec': 2025}, first day, last day), or None if the text isn't a period.
    """
    match = PERIOD.match(text)
    if not match:
        return None
    month1, day1, year1, month2, day2, year2 = match.groups()
    month1, month2 = month1[:3].capitalize(), month2[:3].capitalize()
    start = pd.Timestamp(datetime.strptime(f"{year1} {month1} {day1}", "%Y %b %d"))
    end = pd.Timestamp(datetime.strptime(f"{year2} {month2} {day2}", "%Y %b %d"))
    return {month1: int(year1), month2: int(year2)}, start, end


def extract_statement_info(lines):
    """
    Extract the subtotal and statement period from statement text.

    Args:
        lines (list of str): List of lines from the PDF statement.

    Returns:
        dict: Dictionary containing:
            - 'subtotal' (float): Total spending amount.
            - 'statement_period' (dict): Mapping of month abbreviations to years, e.g. {'Dec': 2023, 'Jan': 2024}.
            - 'period' (tuple): The statement's first and last day.

    Raises:
        StatementError: If any required field is missing in the statement.
    """
    subtotal = None
    period = None

    for i, line in enumerate(lines):
        stripped_line = line.strip()

        # Subtotal
        if subtotal is None and stripped_line.startswith("Subtotal for"):
            subtotal = subtotal_from(lines, i)

        # Statement Period (format: Month. Day, Year - Month. Day, Year)
        elif period is None and stripped_line == "Statement period" and i + 1 < len(lines):
            period = parse_period(lines[i + 1].strip())

    require_fields(subtotal=subtotal, statement_period=period)

    return {
        "subtotal": subtotal,
        "statement_period": period[0],
        "period": period[1:],
    }


def extract_old_statement_info(lines):
    """
    Extract the subtotal and statement period from the old style of statement
    text (BMO PDFs from January 2023 and earlier).

    Args:
        lines (list of str): List of lines from the PDF statement.

    Returns:
        dict: Dictionary containing:
            - 'subtotal' (float): Total spending amount.
            - 'statement_period' (dict): Mapping of month abbreviations to years, e.g. {'Dec': 2023, 'Jan': 2024}.
            - 'period' (tuple): The statement's first and last day.

    Raises:
        StatementError: If any required field is missing in the statement.
    """
    subtotal = None
    period = None

    for i, line in enumerate(lines):
        stripped_line = line.strip()

        # Subtotal
        if subtotal is None and stripped_line.startswith("Purchases and other charges"):
            subtotal = subtotal_from(lines, i)

        # Statement Period (format: Month. Day, Year - Month. Day, Year)
        elif period is None and stripped_line == "PERIOD COVERED BY THIS STATEMENT" and i + 1 < len(lines):
            period = parse_period(lines[i + 1].strip())

    require_fields(subtotal=subtotal, statement_period=period)

    return {
        "subtotal": subtotal,
        "statement_period": period[0],
        "period": period[1:],
    }


def amount_at_end(text):
    """The dollar amount a line ends with, such as '$1,234.56' or '+$58.17', or None if it doesn't end with one."""
    match = AMOUNT_AT_END.search(text)
    if not match:
        return None
    amount = float(match.group(2).replace(",", ""))
    return -amount if match.group(1) == "-" else amount


def subtotal_from(lines, i):
    """The amount printed beside the subtotal heading at lines[i], or on the line after it."""
    amount = amount_at_end(lines[i])
    if amount is None and i + 1 < len(lines):
        amount = amount_at_end(lines[i + 1].strip())
    return amount


def require_fields(**fields):
    """Raise a StatementError naming any field that wasn't found in the statement."""
    missing = [name.replace("_", " ") for name, value in fields.items() if value is None]
    if missing:
        raise StatementError(f"Couldn't find the {' and '.join(missing)} in this statement.")


def extract_statement_transactions(statement_text, period):
    """
    Extracts and parses all credit card transactions from the full statement text.

    This function:
    1. Extracts the relevant transaction sections from the raw PDF text.
    2. Parses each transaction into a structured DataFrame with date, amount, and description.
    3. Ensures all transaction records are correctly formatted or raises errors if parsing fails.

    Args:
        statement_text (str): Full text content extracted from the credit card statement PDF.
        period (tuple): The statement's first and last day, which give each transaction its year.

    Returns:
        pd.DataFrame: DataFrame of parsed transactions with fields: Date, Amount, Description.

    Raises:
        StatementError: If transaction sections cannot be extracted or any transaction is malformed.
    """

    def extract_transaction_sections(statement_text):
        """
        Extracts all blocks of transaction data from a credit card statement's full statement text.

        This function identifies transaction sections by locating known headers
        (e.g., "TRANS DATE POSTING DATE ...") and capturing all text between them
        and the next known end marker (e.g., "Subtotal for ...", "continued on next page",
        or "BMO CashBack Mastercard"). It supports statements that span multiple pages.

        Args:
            statement_text (str): The full extracted text from a PDF credit card statement.

        Returns:
            str: Combined text of all transaction sections extracted from the full statement.

        Raises:
            ValueError: If no transaction headers are found (start pattern not matched).
            ValueError: If an end pattern is not found after a start pattern.

        """
        # Normalize line endings
        statement_text = statement_text.replace("\r\n", "\n").replace("\r", "\n")

        # Start of each transaction section
        start_pattern = re.compile(
            r"TRANS\s+DATE\s+POSTING\s+DATE\s+DESCRIPTION\s+AMOUNT\s+\(\$\)\n"
            r"(Card number:.*?\n)?",
            re.IGNORECASE
        )

        # Possible end of a section (both continued or final totals)
        end_pattern = re.compile(
            r"(Subtotal for .+?|(?:\(\s*)?continued on next page)",
            re.IGNORECASE
        )

        transaction_sections = []
        starts = list(start_pattern.finditer(statement_text))

        if not starts:
            raise ValueError("No transaction headers found — unable to locate start of transaction section.")

        for k, start in enumerate(starts):
            is_last = k + 1 == len(starts)
            # A section ends at its end marker, or else where the next page's headings start
            after_start = statement_text[start.end():len(statement_text) if is_last else starts[k + 1].start()]
            end_match = end_pattern.search(after_start)

            if end_match:
                section = after_start[:end_match.start()].strip()
            elif not is_last:
                section = after_start.strip()
            else:
                raise ValueError("Unable to extract transaction section: end pattern not found after start.")

            transaction_sections.append(section)

        combined_text = "\n".join(transaction_sections)

        return combined_text

    def parse_transactions(transactions_text, period):
        """
        Parses individual transactions from extracted text blocks into structured data.

        Each transaction consists of:
        - The date it was made (month + day), then the date it was posted, on
          the same line or the next. Any text after them starts the description.
        - One or more description lines
        - A line containing the amount (may end in 'CR' for credits)

        Lines between one transaction's amount and the next one's date, such as
        a note under a purchase in another currency or a page's footer, are
        skipped. If one of them did belong to a transaction, the total won't
        match the statement's subtotal and the statement is refused.

        Args:
            transactions_text (str): Combined text block of all transactions.
            period (tuple): The statement's first and last day, used to complete each transaction's date.

        Returns:
            pd.DataFrame: DataFrame containing all parsed transaction records.

        Raises:
            ValueError: If any part of a transaction (date, amount, format) is invalid or missing.
        """
        lines = [line.strip() for line in transactions_text.splitlines() if line.strip()]
        transactions = []
        i = 0

        while i < len(lines):
            made = DATE_AT_START.fullmatch(lines[i])
            if not made:
                i += 1  # not the start of a transaction
                continue

            month, day, rest = made.groups()
            try:
                trans_date = transaction_date(month[:3].capitalize(), int(day), period)
            except ValueError:
                raise ValueError(f"Invalid date format: '{lines[i]}'")
            i += 1

            # The posting date: on the same line, or on its own line next
            posted = DATE_AT_START.fullmatch(rest)
            if posted:
                rest = posted.group(3)
            elif not rest and i < len(lines) and DATE_AT_START.fullmatch(lines[i]):
                rest = DATE_AT_START.fullmatch(lines[i]).group(3)
                i += 1

            desc_lines = [rest] if rest else []
            while i < len(lines) and not AMOUNT_LINE.fullmatch(lines[i]):
                desc_lines.append(lines[i])
                i += 1
            if i == len(lines):
                raise ValueError(f"Missing amount for the transaction dated '{month} {day}'")

            amount_line = lines[i]
            i += 1
            is_credit = amount_line.endswith("CR")
            amount = float(amount_line.replace("CR", "").replace(",", "").replace("$", "").replace(" ", ""))

            transactions.append({
                "Date": trans_date,
                "Amount": round(-amount if is_credit else amount, 2),
                "Description": " ".join(desc_lines),
            })

        df = pd.DataFrame(transactions, columns=["Date", "Amount", "Description"])
        df["Date"] = pd.to_datetime(df["Date"])
        return df

    try:
        transactions_text = extract_transaction_sections(statement_text)
        return parse_transactions(transactions_text, period)
    except ValueError as e:
        raise StatementError(f"Couldn't read the transactions in this BMO statement: {e}") from e


def extract_old_statement_transactions(statement_text, period):
    """
    Extracts and parses all credit card transactions from the full statement text.

    Args:
        statement_text (str): Full text content extracted from the credit card statement PDF.
        period (tuple): The statement's first and last day, which give each transaction its year.

    Returns:
        pd.DataFrame: DataFrame of parsed transactions with fields: Date, Amount, Description.

    Raises:
        StatementError: If transaction sections cannot be extracted or any transaction is malformed.
    """

    def extract_transaction_sections(statement_text):
        """
        Extracts all blocks of transaction data from a credit card statement's full statement text.

        Returns:
            str: Combined text of all transaction sections extracted from the full statement.
        """
        # Normalize line endings
        text = statement_text.replace("\r\n", "\n").replace("\r", "\n")

        # Find all start headers
        start_pattern = re.compile(
            r"DATE\s+DESCRIPTION\s+REFERENCE NO\.\s+AMOUNT\s+\(\$\)\n(?:Card Number:\s*\d{4}\s\d{4}\s\d{4}\s\d{4})?",
            re.IGNORECASE
        )

        end_pattern = re.compile(
            r"(\d{16}\s+\d{13,}\s+\d{13,}|Bonus reward\(s\) this statement)",
            re.IGNORECASE
        )

        transaction_sections = []

        for match in start_pattern.finditer(text):
            start_pos = match.end()
            after_start = text[start_pos:]

            end_match = end_pattern.search(after_start)
            if end_match:
                section = after_start[:end_match.start()].strip()
            else:
                section = after_start.strip()  # fallback: take until end of doc

            transaction_sections.append(section)

        if not transaction_sections:
            raise ValueError("No transaction sections found.")

        return "\n".join(transaction_sections)

    def parse_transactions(transactions_text, period):
        """
        Parses transactions from text into a DataFrame.

        Args:
            transactions_text (str): Full raw text of all transactions.
            period (tuple): The statement's first and last day.

        Returns:
            pd.DataFrame: Parsed transactions
        """

        def is_date_line(line):
            made = DATE_AT_START.fullmatch(line.strip())
            return bool(made) and not made.group(3)

        def is_amount_line(line):
            return bool(re.match(r"^\$?\d[\d,]*\.\d{2}( CR)?$", line.strip()) or re.match(r"^\d+\.\d{2}( CR)?$", line.strip()))

        lines = [line.strip() for line in transactions_text.splitlines() if line.strip()]
        transactions = []
        i = 0

        while i < len(lines):
            # Detect date line
            if not is_date_line(lines[i]):
                i += 1
                continue

            # Parse transaction date
            try:
                month, day, _ = DATE_AT_START.fullmatch(lines[i]).groups()
                trans_date = transaction_date(month[:3].capitalize(), int(day), period).strftime("%Y%m%d")
            except Exception as e:
                raise ValueError(f"Invalid transaction date at line {i}: {lines[i]} — {e}")

            i += 1  # skip posting date (line i+1)
            if i >= len(lines):
                break
            i += 1

            # Collect description lines until amount is found
            desc_lines = []
            while i < len(lines) and not is_amount_line(lines[i]):
                desc_lines.append(lines[i])
                i += 1

            if i >= len(lines):
                break  # amount line not found; possibly malformed at end

            # Last desc line is the reference, remove it
            if desc_lines:
                desc_lines = desc_lines[:-1]

            amount_line = lines[i]
            i += 1

            is_credit = amount_line.endswith("CR")
            amount_str = amount_line.replace("CR", "").replace(",", "").replace("$", "").strip()

            try:
                amount = float(amount_str)
                if is_credit:
                    amount = -amount
            except ValueError:
                raise ValueError(f"Invalid amount format: '{amount_line}'")

            transactions.append({
                "Date": trans_date,
                "Amount": round(amount, 2),
                "Description": " ".join(desc_lines),
            })

        return pd.DataFrame(transactions, columns=["Date", "Amount", "Description"])

    # Main extraction flow
    try:
        transactions_text = extract_transaction_sections(statement_text)
        df = parse_transactions(transactions_text, period)
    except ValueError as e:
        raise StatementError(f"Couldn't read the transactions in this BMO statement: {e}") from e

    df["Date"] = pd.to_datetime(df["Date"], format='%Y%m%d')

    return df


def subtotal_sanity_check(df_transactions, expected_subtotal):
    """
    Check the charges read from a statement add up to its printed subtotal,
    within 10 cents.

    Args:
        df_transactions (pd.DataFrame): All transactions extracted.
        expected_subtotal (float): Subtotal printed on the statement.

    Raises:
        StatementError: If there is a mismatch between the subtotal and the sum of transactions.
    """
    transaction_total = df_transactions.loc[df_transactions["Amount"] > 0, "Amount"].sum()

    # Identify cashback and refund credits
    refunds_mask = (
        (df_transactions["Amount"] < 0) &
        (~df_transactions["Description"].str.contains("PAYMENT RECEIVED - THANK YOU", case=False, na=False))
    )

    refunds_total = df_transactions.loc[refunds_mask, "Amount"].sum()

    # Raise error if totals differ by more than 10 cents
    if not (math.isclose(transaction_total, expected_subtotal, abs_tol=0.1) or math.isclose(transaction_total, expected_subtotal-refunds_total, abs_tol=0.1)):
        raise StatementError(
            f"The transactions read from this statement add up to ${transaction_total:,.2f}, "
            f"but its subtotal is ${expected_subtotal:,.2f}, so nothing from it was imported."
        )
