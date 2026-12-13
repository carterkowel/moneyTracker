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


def detect(raw, filename=""):
    return is_pdf(raw) and any(header.search(pdf_text(raw)) for header in HEADERS)


def parse(raw, filename=""):
    text = pdf_text(raw)
    lines = text.splitlines()
    if "Grocery Bonus" in text:
        # old format of statement
        info = extract_old_statement_info(lines)
        df = extract_old_statement_transactions(text, info["statement_period"])
    else:
        info = extract_statement_info(lines)
        df = extract_statement_transactions(text, info["statement_period"])

    subtotal_sanity_check(df, info["subtotal"])

    return make_statement(df, CARD, FORMAT, period=info["period"], matches_subtotal=True)


# Helper Functions:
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
        if subtotal is None and stripped_line.startswith("Subtotal for") and i + 1 < len(lines):
            subtotal = float(lines[i + 1].strip().replace(",", "").replace("$", ""))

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
        if subtotal is None and stripped_line.startswith("Purchases and other charges") and i + 1 < len(lines):
            subtotal = float(lines[i + 1].strip().replace(",", "").replace("+", "").replace("$", ""))

        # Statement Period (format: Month. Day, Year - Month. Day, Year)
        elif period is None and stripped_line == "PERIOD COVERED BY THIS STATEMENT" and i + 1 < len(lines):
            period = parse_period(lines[i + 1].strip())

    require_fields(subtotal=subtotal, statement_period=period)

    return {
        "subtotal": subtotal,
        "statement_period": period[0],
        "period": period[1:],
    }


def require_fields(**fields):
    """Raise a StatementError naming any field that wasn't found in the statement."""
    missing = [name.replace("_", " ") for name, value in fields.items() if value is None]
    if missing:
        raise StatementError(f"Couldn't find the {' and '.join(missing)} in this statement.")


def extract_statement_transactions(statement_text, statement_period):
    """
    Extracts and parses all credit card transactions from the full statement text.

    This function:
    1. Extracts the relevant transaction sections from the raw PDF text.
    2. Parses each transaction into a structured DataFrame with date, amount, and description.
    3. Ensures all transaction records are correctly formatted or raises errors if parsing fails.

    Args:
        statement_text (str): Full text content extracted from the credit card statement PDF.
        statement_period (dict): Mapping of 3-letter month names to corresponding years
                                 (e.g., {'Dec': 2023, 'Jan': 2024}).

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
        start_positions = [m.end() for m in start_pattern.finditer(statement_text)]

        if not start_positions:
            raise ValueError("No transaction headers found — unable to locate start of transaction section.")

        for start_pos in start_positions:
            after_start = statement_text[start_pos:]
            end_match = end_pattern.search(after_start)

            if end_match:
                section = after_start[:end_match.start()].strip()
            else:
                raise ValueError("Unable to extract transaction section: end pattern not found after start.")

            transaction_sections.append(section)

        combined_text = "\n".join(transaction_sections)

        return combined_text

    def parse_transactions(transactions_text, statement_period):
        """
        Parses individual transactions from extracted text blocks into structured data.

        Each transaction consists of:
        - A date line (month + day)
        - One or more description lines
        - A line containing the amount (may end in 'CR' for credits)

        Args:
            transactions_text (str): Combined text block of all transactions.
            statement_period (dict): Dictionary of {month_abbr: year} used to complete the full transaction date.

        Returns:
            pd.DataFrame: DataFrame containing all parsed transaction records.

        Raises:
            ValueError: If any part of a transaction (date, amount, format) is invalid or missing.
        """

        def is_amount_line(line):
            """Returns True if the line is a properly formatted amount line (e.g., 19.99 or 450.00 CR)."""
            return re.match(r"^\$?\s*-?\d{1,3}(?:,\d{3})*\.\d{2}(?:\s*CR)?$", line.strip())

        lines = transactions_text.splitlines()
        transactions = []
        i = 0

        while i < len(lines) - 1:
            date_line = lines[i].strip()
            parts = date_line.split()

            # Handle split dates across two lines (e.g., 'Jul. 1' then 'Jul. 3')
            if len(parts) == 2 and i + 1 < len(lines):
                next_line = lines[i + 1].strip()
                date_line = f"{date_line} {next_line}"
                parts = date_line.split()
                i += 1  # Skip the extra date line we just consumed

            if len(parts) >= 2:
                trans_month_raw = parts[0]
                trans_day = parts[1]
                trans_month = trans_month_raw.replace(".", "")[:3].capitalize()

                try:
                    trans_day = int(trans_day)
                except ValueError:
                    raise ValueError(f"Invalid transaction day: '{trans_day}' in line '{date_line}'")

                year = statement_period.get(trans_month)
                if not year:
                    raise ValueError(f"Unknown month '{trans_month}' in line: '{date_line}'")

                try:
                    date_obj = datetime.strptime(f"{year} {trans_month} {trans_day}", "%Y %b %d")
                    trans_date = date_obj.strftime("%Y%m%d")
                except ValueError:
                    raise ValueError(f"Invalid date format: '{date_line}'")

                desc_lines = []
                j = i + 1
                while j < len(lines):
                    candidate = lines[j].strip()
                    if is_amount_line(candidate):
                        amount_line = candidate
                        break
                    desc_lines.append(candidate)
                    j += 1
                else:
                    raise ValueError(f"Missing amount for transaction starting at line {i}: '{date_line}'")

                description = ' '.join(desc_lines)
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
                    "Description": description,
                })

                i = j + 1
            else:
                i += 1

        df = pd.DataFrame(transactions, columns=["Date", "Amount", "Description"])
        df["Date"] = pd.to_datetime(df["Date"], format='%Y%m%d')
        return df

    try:
        transactions_text = extract_transaction_sections(statement_text)
        return parse_transactions(transactions_text, statement_period)
    except ValueError as e:
        raise StatementError(f"Couldn't read the transactions in this BMO statement: {e}") from e


def extract_old_statement_transactions(statement_text, statement_period):
    """
    Extracts and parses all credit card transactions from the full statement text.

    Args:
        statement_text (str): Full text content extracted from the credit card statement PDF.
        statement_period (dict): Mapping of 3-letter month names to corresponding years
                                 (e.g., {'Dec': 2023, 'Jan': 2024}).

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

    def parse_transactions(transactions_text, statement_period):
        """
        Parses transactions from text into a DataFrame.

        Args:
            transactions_text (str): Full raw text of all transactions.
            statement_period (dict): e.g. {'Apr': 2024, 'May': 2024}

        Returns:
            pd.DataFrame: Parsed transactions
        """

        def is_date_line(line):
            return bool(re.match(r"^[A-Z][a-z]{2}\.?\s+\d{1,2}$", line.strip()))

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
                month_abbr, day = lines[i].replace(".", "").split()
                year = statement_period.get(month_abbr)
                if not year:
                    raise ValueError(f"Month '{month_abbr}' not found in statement_period.")
                trans_date = datetime.strptime(f"{year} {month_abbr} {day}", "%Y %b %d").strftime("%Y%m%d")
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
        df = parse_transactions(transactions_text, statement_period)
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
