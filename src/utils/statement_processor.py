"""
Read uploaded credit card statements into a standard table of transactions.

Supported formats: BMO CashBack CSV exports and PDF statements, and Scotia
(Momentum, Scene) CSV exports.

Uploads are parsed in memory and never written to disk. The file name the
browser sends is only shown in messages and used as a hint for which Scotia
card a CSV belongs to; it is never used to build a path.
"""
import base64
import binascii
import io
import json
import math
import os
import re
from datetime import datetime

import fitz as pymupdf
import pandas as pd

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # per file; real statements are well under 1 MB

COLUMNS = ["Date", "Amount", "Description", "Card", "Category", "Necessity"]

CARD_NAMES = {
    "bmo_cashback": "BMO CashBack",
    "scotia_momentum": "Scotia Momentum",
    "scotia_scene": "Scotia Scene",
}

STATEMENT_RULES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "statement_rules.json"
)

# Column headings that only BMO PDF statements print above their transactions
BMO_PDF_HEADERS = (
    re.compile(r"TRANS\s+DATE\s+POSTING\s+DATE\s+DESCRIPTION\s+AMOUNT", re.IGNORECASE),  # current layout
    re.compile(r"DATE\s+DESCRIPTION\s+REFERENCE NO\.\s+AMOUNT", re.IGNORECASE),  # layout up to early 2023
)


class StatementError(ValueError):
    """A statement couldn't be read. The message is shown to the user as is."""


# Core Functions:
def decode_upload(content):
    """
    Turn the data URL that dcc.Upload sends into the file's bytes.

    Args:
        content (str): A data URL, "data:<type>;base64,<data>".

    Returns:
        bytes: The file's contents.

    Raises:
        StatementError: If the upload is malformed or over MAX_UPLOAD_BYTES.
    """
    try:
        _, encoded = content.split(",", 1)
    except (AttributeError, ValueError):
        raise StatementError("The upload was empty or malformed.") from None

    too_big = f"The file is over the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."

    # A rough check before decoding, so a huge upload isn't decoded at all
    if len(encoded) > (MAX_UPLOAD_BYTES * 4) // 3 + 4:
        raise StatementError(too_big)

    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise StatementError("The upload couldn't be decoded.") from None

    if len(raw) > MAX_UPLOAD_BYTES:
        raise StatementError(too_big)
    return raw


def detect_statement(raw, filename=""):
    """
    Work out which kind of statement a file is from its contents.

    Args:
        raw (bytes): The file's contents.
        filename (str): The name the browser sent. Only used to tell Scotia
            Momentum and Scene CSVs apart, because those files don't say.

    Returns:
        tuple: (file_type, card_type), e.g. ("pdf", "bmo_cashback").

    Raises:
        StatementError: If the file isn't a supported statement.
    """
    if b"%PDF-" in raw[:1024]:
        text, _ = read_pdf(raw)
        if any(header.search(text) for header in BMO_PDF_HEADERS):
            return "pdf", "bmo_cashback"
        if re.search(r"scotia", text, re.IGNORECASE):
            raise StatementError(
                "Scotia PDF statements aren't supported yet. "
                "Upload the CSV export from Scotia online banking instead."
            )
        raise StatementError("This PDF doesn't look like a BMO CashBack statement, the only PDF supported so far.")

    text = decode_text(raw)
    if "Transaction Amount" in text and "Card #" in text:
        return "csv", "bmo_cashback"

    if {"Date", "Amount", "Description"} <= csv_columns(text):
        name = (filename or "").lower()
        if "momentum" in name:
            return "csv", "scotia_momentum"
        if "scene" in name:
            return "csv", "scotia_scene"
        raise StatementError(
            "This looks like a Scotia CSV, but the file doesn't say which card it's from. "
            "Put Momentum or Scene in the file name and upload it again."
        )

    raise StatementError("Unrecognized file. Upload a BMO or Scotia CSV export, or a BMO PDF statement.")


def process_statement(raw, file_type, card_type):
    """
    Parse one statement into a standardized DataFrame of transactions.

    Credits (negative amounts) are kept as refunds, which lower spending,
    except payments and reward redemptions, which are returned separately.

    Args:
        raw (bytes): The file's contents.
        file_type (str): 'csv' or 'pdf', from detect_statement.
        card_type (str): 'bmo_cashback', 'scotia_momentum' or 'scotia_scene'.

    Returns:
        tuple:
            - pd.DataFrame: Transactions with columns COLUMNS.
            - pd.DataFrame: Payments and reward credits that were left out.

    Raises:
        StatementError: If the statement can't be read.
    """
    try:
        if file_type == "csv" and card_type == "bmo_cashback":
            df = process_bmo_csv(raw)
        elif file_type == "csv" and card_type in ("scotia_momentum", "scotia_scene"):
            df = process_scotia_csv(raw, card_type)
        elif file_type == "pdf" and card_type == "bmo_cashback":
            df = process_bmo_pdf(raw)
        else:
            raise StatementError(f"There's no reader for {file_type} statements from {card_type}.")
    except StatementError:
        raise
    except (ValueError, KeyError) as e:
        raise StatementError(f"Couldn't read this statement: {e}") from e

    df["Amount"] = pd.to_numeric(df["Amount"], errors="coerce").round(2)
    df = df.dropna(subset=["Date", "Amount"])

    skip_phrases = load_skip_phrases()
    skipped = (df["Amount"] < 0) & df["Description"].map(lambda d: is_payment_or_reward(d, skip_phrases))
    return df[~skipped].reset_index(drop=True), df[skipped].reset_index(drop=True)


# Card Specific Functions:
def process_bmo_csv(raw):
    """
    Process a BMO CSV export into a standardized DataFrame.

    Args:
        raw (bytes): The CSV file's contents.

    Returns:
        pd.DataFrame: Transactions with columns COLUMNS.
    """
    df_raw = pd.read_csv(io.StringIO(decode_text(raw)), skiprows=1)  # skip timestamp row

    df = df_raw.rename(columns={
        "Transaction Date": "Date",
        "Transaction Amount": "Amount",
    })[["Date", "Amount", "Description"]].copy()
    df["Date"] = pd.to_datetime(df["Date"], format="%Y%m%d")

    return standardize(df, "bmo_cashback")


def process_scotia_csv(raw, card_type):
    """
    Process a Scotia CSV export into a standardized DataFrame.

    Args:
        raw (bytes): The CSV file's contents.
        card_type (str): 'scotia_momentum' or 'scotia_scene'.

    Returns:
        pd.DataFrame: Transactions with columns COLUMNS.
    """
    df_raw = pd.read_csv(io.StringIO(decode_text(raw)))

    df = df_raw[["Date", "Amount", "Description"]].copy()
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    df["Amount"] = df["Amount"].astype(float)

    return standardize(df, card_type)


def process_bmo_pdf(raw):
    """
    Process a BMO PDF statement into a standardized DataFrame, and check the
    transactions add up to the statement's subtotal.

    Args:
        raw (bytes): The PDF file's contents.

    Returns:
        pd.DataFrame: Transactions with columns COLUMNS.
    """
    text, lines = read_pdf(raw)
    if "Grocery Bonus" in text:
        # old format of statement
        info = extract_old_statement_info(lines)
        df = extract_old_statement_transactions(text, info["statement_period"])
    else:
        info = extract_statement_info(lines)
        df = extract_statement_transactions(text, info["statement_period"])

    subtotal_sanity_check(df, info["subtotal"])

    return df


# Helper Functions:
def standardize(df, card_type):
    """Add the Card, Category and Necessity columns and put the columns in order."""
    df["Card"] = card_type
    df["Category"] = pd.NA
    df["Necessity"] = pd.NA
    return df[COLUMNS]


def decode_text(raw):
    """Decode a CSV's bytes, allowing for a byte order mark and non-UTF-8 exports."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def csv_columns(text):
    """The column names in a CSV's first row, or an empty set if it isn't a readable CSV."""
    try:
        return {str(c).strip() for c in pd.read_csv(io.StringIO(text), nrows=0).columns}
    except (ValueError, pd.errors.ParserError):
        return set()


def load_skip_phrases():
    """
    Phrases from config/statement_rules.json that mark a credit as a payment
    or reward redemption rather than a refund. Read on every import, so edits
    take effect without a restart.
    """
    try:
        with open(STATEMENT_RULES_PATH, "r", encoding="utf-8") as f:
            phrases = json.load(f).get("skip_credits_containing", [])
    except FileNotFoundError:
        phrases = []
    return [" ".join(p.split()).upper() for p in phrases if p.strip()]


def is_payment_or_reward(description, skip_phrases):
    """True if a credit's description contains one of the skip phrases, ignoring case and spacing."""
    text = " ".join(str(description).split()).upper()
    return any(phrase in text for phrase in skip_phrases)


def read_pdf(raw):
    """
    Extract text content from a PDF for analysis.

    Args:
        raw (bytes): The PDF file's contents.

    Returns:
        tuple:
            - text (str): Full text content of the PDF.
            - lines (list of str): List of individual lines extracted from the text.

    Raises:
        StatementError: If the file can't be opened as a PDF.
    """
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            text = "".join(page.get_text() + "\n" for page in doc)
    except Exception as e:
        raise StatementError(f"Couldn't open this PDF ({e}).") from e
    return text, text.splitlines()


def extract_statement_info(lines):
    """
    Extract the subtotal and statement period from statement text.

    Args:
        lines (list of str): List of lines from the PDF statement.

    Returns:
        dict: Dictionary containing:
            - 'subtotal' (float): Total spending amount.
            - 'statement_period' (dict): Mapping of month abbreviations to years, e.g. {'Dec': 2023, 'Jan': 2024}.

    Raises:
        StatementError: If any required field is missing in the statement.
    """
    subtotal = None
    statement_period = None

    for i, line in enumerate(lines):
        stripped_line = line.strip()

        # Subtotal
        if subtotal is None and stripped_line.startswith("Subtotal for") and i + 1 < len(lines):
            subtotal = float(lines[i + 1].strip().replace(",", "").replace("$", ""))

        # Statement Period
        elif statement_period is None and stripped_line == "Statement period" and i + 1 < len(lines):
            statement_period_text = lines[i + 1].strip()
            date_match = re.match(
                r"([A-Za-z]+)\.?\s+\d{1,2},\s+(\d{4})\s*-\s*([A-Za-z]+)\.?\s+\d{1,2},\s+(\d{4})",
                statement_period_text
            )  # Note: Statement period format: (format: Month. Day, Year - Month. Day, Year )
            if date_match:
                month1, year1, month2, year2 = date_match.groups()
                month1 = month1[:3].capitalize()
                month2 = month2[:3].capitalize()
                statement_period = {
                    month1: int(year1),
                    month2: int(year2)
                }

    require_fields(subtotal=subtotal, statement_period=statement_period)

    return {
        "subtotal": subtotal,
        "statement_period": statement_period,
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

    Raises:
        StatementError: If any required field is missing in the statement.
    """
    subtotal = None
    statement_period = None

    for i, line in enumerate(lines):
        stripped_line = line.strip()

        # Subtotal
        if subtotal is None and stripped_line.startswith("Purchases and other charges") and i + 1 < len(lines):
            subtotal = float(lines[i + 1].strip().replace(",", "").replace("+", "").replace("$", ""))

        # Statement Period
        elif statement_period is None and stripped_line == "PERIOD COVERED BY THIS STATEMENT" and i + 1 < len(lines):
            statement_period_text = lines[i + 1].strip()
            date_match = re.match(
                r"([A-Za-z]+)\.?\s+\d{1,2},\s+(\d{4})\s*-\s*([A-Za-z]+)\.?\s+\d{1,2},\s+(\d{4})",
                statement_period_text
            )  # Note: Statement period format: (format: Month. Day, Year - Month. Day, Year )
            if date_match:
                month1, year1, month2, year2 = date_match.groups()
                month1 = month1[:3].capitalize()
                month2 = month2[:3].capitalize()
                statement_period = {
                    month1: int(year1),
                    month2: int(year2)
                }

    require_fields(subtotal=subtotal, statement_period=statement_period)

    return {
        "subtotal": subtotal,
        "statement_period": statement_period,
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
        pd.DataFrame: DataFrame of parsed transactions with fields: Date, Amount, Description, Card, Category, Necessity.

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
                    "Card": "bmo_cashback",
                    "Category": pd.NA,
                    "Necessity": pd.NA
                })

                i = j + 1
            else:
                i += 1

        if not transactions:
            return pd.DataFrame(columns=COLUMNS)
        df = pd.DataFrame(transactions)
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
        pd.DataFrame: DataFrame of parsed transactions with fields: Date, Amount, Description, Card, Category, Necessity.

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
                "Card": "bmo_cashback",
                "Category": pd.NA,
                "Necessity": pd.NA
            })

        return pd.DataFrame(transactions, columns=COLUMNS)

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


def describe_statement(name, card_type, df, skipped):
    """A short plain-text summary of one parsed statement for the upload report."""
    purchases = df.loc[df["Amount"] > 0, "Amount"].sum()
    refunds = df[df["Amount"] < 0]
    lines = [f"{name}: {CARD_NAMES.get(card_type, card_type)}, {len(df)} transactions, ${purchases:,.2f} in purchases."]
    if not refunds.empty:
        lines.append(f"  Kept {len(refunds)} refund(s), which lower your spending:")
        lines += [
            f"    {row.Date:%Y-%m-%d}  {row.Description}  -${-row.Amount:,.2f}"
            for row in refunds.itertuples()
        ]
    if not skipped.empty:
        lines.append(f"  Left out {len(skipped)} payment(s) and reward credit(s) totaling ${-skipped['Amount'].sum():,.2f}.")
    return "\n".join(lines)


# Main Function:
def process_uploaded_statements(list_of_contents, list_of_names):
    """
    Parse every file from a dcc.Upload component.

    Args:
        list_of_contents (list of str): The files as data URLs.
        list_of_names (list of str): The file names the browser sent.

    Returns:
        tuple:
            - pd.DataFrame or None: All transactions read, or None if no file could be read.
            - str: A plain-text report for the user, one entry per file.
    """
    all_transactions = []
    report = []
    kept_refunds = False

    for content, name in zip(list_of_contents or [], list_of_names or []):
        name = str(name or "file")[:120]  # for messages only
        try:
            raw = decode_upload(content)
            file_type, card_type = detect_statement(raw, name)
            df_transactions, skipped = process_statement(raw, file_type, card_type)
        except StatementError as e:
            report.append(f"{name}: skipped. {e}")
            continue
        except Exception as e:  # a bug, not a bad file: still report it instead of failing the whole upload
            report.append(f"{name}: skipped. Unexpected error while reading it ({type(e).__name__}: {e}).")
            continue

        all_transactions.append(df_transactions)
        report.append(describe_statement(name, card_type, df_transactions, skipped))
        kept_refunds = kept_refunds or bool((df_transactions["Amount"] < 0).any())

    if kept_refunds:
        report.append(
            "If a line kept as a refund is really a payment, add a phrase from its description "
            "to src/config/statement_rules.json and upload the file again."
        )

    if not all_transactions:
        return None, "\n".join(report)

    return pd.concat(all_transactions, ignore_index=True), "\n".join(report)
