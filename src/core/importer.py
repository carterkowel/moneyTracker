"""
From uploaded files to transactions ready to import: decode each upload, read
the statement, set aside payments and reward credits, then check for
duplicates and suggest categories for the preview.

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
from core import categorize, fmt, repo
from core.parsers import CARD_NAMES, ParsedStatement, StatementError, demobank_csv, parse_statement, scotia_csv

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # per file; real statements are well under 1 MB
SCOTIA_CARD_SETTING = "scotia_csv_card"  # the card last chosen for a Scotia CSV
REFUND_HINT = ("If a line kept as a refund is really a payment, add a phrase from its description "
               "to src/config/statement_rules.json and upload the file again.")


@dataclass
class ReadUpload:
    """One uploaded file after reading."""
    name: str
    sha256: str
    statement: ParsedStatement
    kept: pd.DataFrame     # purchases and refunds, to import
    skipped: pd.DataFrame  # payments and reward credits, left out
    card_choices: tuple = ()  # cards to choose from, when the file doesn't say which card it's from
    card_from: str = None     # how the card was worked out, when there was a choice: 'file name' or 'last time'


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
    card_choices, card_from = (), None
    if statement.format_name == scotia_csv.FORMAT:
        card_choices = scotia_csv.CARDS
        if statement.card is not None:
            card_from = "file name"
        else:
            remembered = repo.get_setting(SCOTIA_CARD_SETTING)
            if remembered in scotia_csv.CARDS:
                statement.card, card_from = remembered, "last time"
            statement.transactions["Card"] = statement.card

    df = statement.transactions
    skip_phrases = load_skip_phrases()
    skipped = ((df["Amount"] < 0) & df["Description"].map(lambda d: is_payment_or_reward(d, skip_phrases))).astype(bool)
    return ReadUpload(
        name=name,
        sha256=hashlib.sha256(raw).hexdigest(),
        statement=statement,
        kept=df[~skipped].reset_index(drop=True),
        skipped=df[skipped].reset_index(drop=True),
        card_choices=card_choices,
        card_from=card_from,
    )


def summarize(upload):
    """
    What was found in one file, for the import page.

    Returns:
        dict: name, format, card (None if unknown), card_choices, card_from,
        period_start and period_end (YYYY-MM-DD or None), count, purchases
        (dollars), refunds (list of {date, description, amount}), skipped
        (count) and skipped_total (dollars), matches_subtotal (True, False
        or None if the format has no subtotal), imported_before (date or None).
    """
    statement, df, skipped = upload.statement, upload.kept, upload.skipped
    refunds = df[df["Amount"] < 0]
    previous = repo.imported_before(upload.sha256)
    return {
        "name": upload.name,
        "format": statement.format_name,
        "card": statement.card,
        "card_choices": list(upload.card_choices),
        "card_from": upload.card_from,
        "period_start": _iso(statement.period_start),
        "period_end": _iso(statement.period_end),
        "count": len(df),
        "purchases": float(df.loc[df["Amount"] > 0, "Amount"].sum()),
        "refunds": [{"date": f"{row.Date:%Y-%m-%d}", "description": row.Description, "amount": float(row.Amount)}
                    for row in refunds.itertuples()],
        "skipped": len(skipped),
        "skipped_total": float(-skipped["Amount"].sum()),
        "matches_subtotal": statement.matches_subtotal,
        "imported_before": previous[:10] if previous else None,
    }


def describe(upload):
    """A short plain-text summary of one read file."""
    s = summarize(upload)
    if s["period_start"] is not None:
        start, end = pd.Timestamp(s["period_start"]), pd.Timestamp(s["period_end"])
        period = f"{start:%b %d, %Y} to {end:%b %d, %Y}"
    else:
        period = "no dates"
    card = CARD_NAMES.get(s["card"], s["card"]) if s["card"] else "card not chosen yet"

    lines = [f"{s['name']}: {card}, {period}, {s['count']} transactions, ${s['purchases']:,.2f} in purchases."]
    if s["matches_subtotal"]:
        lines.append("  The transactions add up to the statement's subtotal.")
    if s["imported_before"]:
        lines.append(f"  You imported this exact file on {s['imported_before']}; "
                     "anything already in your data will be skipped.")
    if s["refunds"]:
        lines.append(f"  Kept {len(s['refunds'])} refund(s), which lower your spending:")
        lines += [f"    {r['date']}  {r['description']}  -${-r['amount']:,.2f}" for r in s["refunds"]]
        lines.append(f"  {REFUND_HINT}")
    if s["skipped"]:
        lines.append(f"  Left out {s['skipped']} payment(s) and reward credit(s) totaling ${s['skipped_total']:,.2f}.")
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
            - list[str]: A message for each file that couldn't be read.
    """
    uploads, problems = [], []
    for content, name in zip(contents or [], names or []):
        name = str(name or "file")[:120]  # for messages only
        try:
            upload = read_upload(content, name)
        except StatementError as e:
            problems.append(f"{name}: skipped. {e}")
            continue
        except Exception as e:  # a bug, not a bad file: still report it instead of failing the whole upload
            problems.append(f"{name}: skipped. Unexpected error while reading it ({type(e).__name__}: {e}).")
            continue
        uploads.append(upload)
    return uploads, problems


def _iso(day):
    return None if day is None or pd.isna(day) else f"{day:%Y-%m-%d}"


def _true_categories(upload):
    """For a Demo Bank statement, the category each transaction was made with; otherwise None."""
    statement = upload.statement
    if statement.format_name != demobank_csv.FORMAT or statement.period_start is None:
        return None
    from core.demo import bank
    start, through = statement.period_start.date(), statement.period_end.date()
    return bank.true_categories(statement.card, bank.Period(start, through, through))


def to_store(uploads):
    """
    The read files as JSON-safe data for a dcc.Store, until the user imports
    them. A Demo Bank statement's transactions carry their true category
    (Truth), so the preview can say how many the categorizer got right.
    """
    files = []
    for u in uploads:
        summary = summarize(u)
        files.append({**{k: summary[k] for k in ("format", "refunds", "skipped", "skipped_total",
                                                  "matches_subtotal", "imported_before")},
                      "name": u.name, "sha256": u.sha256, "card": u.statement.card,
                      "card_choices": list(u.card_choices), "card_from": u.card_from,
                      "period_start": _iso(u.statement.period_start), "period_end": _iso(u.statement.period_end)})
    rows = []
    for index, upload in enumerate(uploads):
        truth = _true_categories(upload)
        for row in upload.kept.itertuples():
            item = {"Date": f"{row.Date:%Y-%m-%d}", "Amount": float(row.Amount),
                    "Description": row.Description, "Card": row.Card, "File": index}
            if truth is not None:
                item["Truth"] = truth.get((item["Date"], row.Description, int(round(row.Amount * 100))))
            rows.append(item)
    return {"files": files, "transactions": rows}


def from_store(data):
    """
    Undo to_store (and prepare).

    Returns:
        tuple: (files, pd.DataFrame of the transactions)
    """
    columns = ["Date", "Amount", "Description", "Card", "File"]
    df = pd.DataFrame(data["transactions"])
    if df.empty:
        df = pd.DataFrame(columns=columns)
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    return data["files"], df


def set_card(data, file_index, card):
    """
    The store with one file's card chosen (a Scotia CSV that doesn't say which
    card it's from). The choice is remembered for next time. Call prepare() again after.
    """
    files = [dict(f) for f in data["files"]]
    if not 0 <= file_index < len(files) or card not in files[file_index]["card_choices"]:
        raise ValueError("Choose one of the cards offered.")
    files[file_index].update(card=card, card_from="you")
    rows = [dict(row, Card=card) if row["File"] == file_index else row for row in data["transactions"]]
    if repo.writable():
        repo.set_setting(SCOTIA_CARD_SETTING, card)
    return {**data, "files": files, "transactions": rows}


def prepare(data):
    """
    Get the read files ready for the preview: mark the transactions already in
    your data, and suggest a category for the others.

    Returns:
        dict: The store, each transaction now with Duplicate, Category, Source,
        Confidence, Reason and Suggestions.
    """
    files, df = from_store(data)
    if df.empty:
        return {**data, "transactions": []}
    df["Card"] = df["Card"].fillna("")
    duplicate = repo.find_duplicates(df)
    predictions = categorize.predict_frame(df)
    columns = categorize.as_columns(predictions)

    rows = []
    for (row, is_duplicate, (_, guess)) in zip(data["transactions"], duplicate, columns.iterrows()):
        rows.append({
            **{k: row[k] for k in ("Date", "Amount", "Description", "Card", "File", "Truth") if k in row},
            "Duplicate": bool(is_duplicate),
            "Category": guess["Category"],
            "Source": guess["Source"],
            "Confidence": float(guess["Confidence"]),
            "Reason": guess["Reason"],
            "Suggestions": list(guess["Suggestions"]),
        })
    return {**data, "transactions": rows}


def ready_to_import(data):
    """Whether every file's card is known, so the transactions can be imported."""
    return bool(data) and all(f["card"] for f in data["files"])


def to_import(data):
    """
    The files and transactions of a prepared store, for repo.import_transactions,
    which checks for duplicates again as it imports.
    """
    files, df = from_store(data)
    return files, df.drop(columns=[c for c in ("Duplicate", "Suggestions", "Truth") if c in df])


def describe_import(result):
    """A plain-text summary of repo.import_transactions' result."""
    if not result["added"]:
        return f"No new transactions found. Skipped {result['duplicates']} already in your data."
    refunds = f", ${result['refunds']:,.2f} in refunds" if result["refunds"] else ""
    lines = [f"Added {fmt.plural(result['added'], 'new transaction')}: ${result['purchases']:,.2f} in purchases{refunds}."]
    if result["duplicates"]:
        lines.append(f"Skipped {result['duplicates']} already in your data.")
    return "\n".join(lines)
