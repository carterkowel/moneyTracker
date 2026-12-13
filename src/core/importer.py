"""
From uploaded files to transactions ready to import: decode each upload, read
the statement, and set aside payments and reward credits.

Uploads are read in memory and never written to disk. The file name the
browser sends is only shown in messages and used as a hint for which Scotia
card a CSV belongs to; it is never used to build a path.
"""
import base64
import binascii
import hashlib
import json
import os
from dataclasses import dataclass

import pandas as pd

from config import settings
from core import repo
from core.parsers import CARD_NAMES, ParsedStatement, StatementError, parse_statement

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # per file; real statements are well under 1 MB


@dataclass
class ReadUpload:
    """One uploaded file after reading."""
    name: str
    sha256: str
    statement: ParsedStatement
    kept: pd.DataFrame     # purchases and refunds, to import
    skipped: pd.DataFrame  # payments and reward credits, left out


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


def load_skip_phrases():
    """
    Phrases from config/statement_rules.json that mark a credit as a payment
    or reward redemption rather than a refund. Read on every import, so edits
    take effect without a restart.
    """
    try:
        with open(os.path.join(settings.CONFIG_DIR, "statement_rules.json"), "r", encoding="utf-8") as f:
            phrases = json.load(f).get("skip_credits_containing", [])
    except FileNotFoundError:
        phrases = []
    return [" ".join(p.split()).upper() for p in phrases if p.strip()]


def is_payment_or_reward(description, skip_phrases):
    """True if a credit's description contains one of the skip phrases, ignoring case and spacing."""
    text = " ".join(str(description).split()).upper()
    return any(phrase in text for phrase in skip_phrases)


def read_upload(content, name):
    """
    Read one uploaded file.

    Returns:
        ReadUpload

    Raises:
        StatementError: If the file can't be read.
    """
    raw = decode_upload(content)
    statement = parse_statement(raw, name)
    df = statement.transactions
    skip_phrases = load_skip_phrases()
    skipped = ((df["Amount"] < 0) & df["Description"].map(lambda d: is_payment_or_reward(d, skip_phrases))).astype(bool)
    return ReadUpload(
        name=name,
        sha256=hashlib.sha256(raw).hexdigest(),
        statement=statement,
        kept=df[~skipped].reset_index(drop=True),
        skipped=df[skipped].reset_index(drop=True),
    )


def describe(upload):
    """A short plain-text summary of one read file, for the upload report."""
    statement, df, skipped = upload.statement, upload.kept, upload.skipped
    purchases = df.loc[df["Amount"] > 0, "Amount"].sum()
    if statement.period_start is not None:
        period = f"{statement.period_start:%b %d, %Y} to {statement.period_end:%b %d, %Y}"
    else:
        period = "no dates"

    lines = [f"{upload.name}: {CARD_NAMES.get(statement.card, statement.card)}, {period}, "
             f"{len(df)} transactions, ${purchases:,.2f} in purchases."]
    if statement.matches_subtotal:
        lines.append("  The transactions add up to the statement's subtotal.")

    previous = repo.imported_before(upload.sha256)
    if previous:
        lines.append(f"  You imported this exact file on {previous[:10]}; anything already in your data will be skipped.")

    refunds = df[df["Amount"] < 0]
    if not refunds.empty:
        lines.append(f"  Kept {len(refunds)} refund(s), which lower your spending:")
        lines += [
            f"    {row.Date:%Y-%m-%d}  {row.Description}  -${-row.Amount:,.2f}"
            for row in refunds.itertuples()
        ]
    if not skipped.empty:
        lines.append(f"  Left out {len(skipped)} payment(s) and reward credit(s) totaling ${-skipped['Amount'].sum():,.2f}.")
    return "\n".join(lines)


def read_uploads(contents, names):
    """
    Read every file from a dcc.Upload component. A file that can't be read is
    reported and skipped; the others are still read.

    Args:
        contents (list of str): The files as data URLs.
        names (list of str): The file names the browser sent.

    Returns:
        tuple:
            - list[ReadUpload]: The files that were read.
            - str: A plain-text report for the user, one entry per file.
    """
    uploads, report = [], []
    for content, name in zip(contents or [], names or []):
        name = str(name or "file")[:120]  # for messages only
        try:
            upload = read_upload(content, name)
        except StatementError as e:
            report.append(f"{name}: skipped. {e}")
            continue
        except Exception as e:  # a bug, not a bad file: still report it instead of failing the whole upload
            report.append(f"{name}: skipped. Unexpected error while reading it ({type(e).__name__}: {e}).")
            continue
        uploads.append(upload)
        report.append(describe(upload))

    if any((u.kept["Amount"] < 0).any() for u in uploads):
        report.append(
            "If a line kept as a refund is really a payment, add a phrase from its description "
            "to src/config/statement_rules.json and upload the file again."
        )
    return uploads, "\n".join(report)


def to_store(uploads):
    """The read files as JSON-safe data for a dcc.Store, until the user imports them."""
    def iso(day):
        return None if day is None or pd.isna(day) else f"{day:%Y-%m-%d}"

    files = [
        {"name": u.name, "sha256": u.sha256, "card": u.statement.card,
         "period_start": iso(u.statement.period_start), "period_end": iso(u.statement.period_end)}
        for u in uploads
    ]
    rows = []
    for index, upload in enumerate(uploads):
        for row in upload.kept.itertuples():
            rows.append({"Date": f"{row.Date:%Y-%m-%d}", "Amount": float(row.Amount),
                         "Description": row.Description, "Card": row.Card, "File": index})
    return {"files": files, "transactions": rows}


def from_store(data):
    """
    Undo to_store.

    Returns:
        tuple: (files, pd.DataFrame of the transactions)
    """
    df = pd.DataFrame(data["transactions"], columns=["Date", "Amount", "Description", "Card", "File"])
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    return data["files"], df


def describe_import(result):
    """A plain-text summary of repo.import_transactions' result."""
    if not result["added"]:
        return f"No new transactions found. Skipped {result['duplicates']} already in your data."
    refunds = f", ${result['refunds']:,.2f} in refunds" if result["refunds"] else ""
    lines = [
        f"Added {result['added']} new transactions: ${result['purchases']:,.2f} in purchases{refunds}.",
        f"Categorized automatically: {result['categorized']}. "
        f"Uncategorized: {result['uncategorized']} (listed first in the table below).",
        f"Skipped {result['duplicates']} already in your data.",
    ]
    return "\n".join(lines)
