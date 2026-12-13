import pandas as pd
from rapidfuzz import fuzz

from utils.data_io import read_root_csv, write_root_csv


def update_root_csv(df_transactions, amount_precision=2, description_threshold=90):
    """
    Adds newly parsed transactions to root.csv, skipping ones it already has.

    A new transaction is a duplicate when an existing one has the same date,
    amount and card, and a description at least `description_threshold`
    similar (rapidfuzz partial ratio), so overlapping statements can be
    imported safely.

    Args:
        df_transactions (pd.DataFrame): DataFrame containing newly parsed transactions.
        amount_precision (int): Decimal places to round Amount for duplicate checking.
        description_threshold (int): Similarity ratio (0–100) above which descriptions are considered duplicates.

    Returns:
        str: A short report: transactions added, categorized vs. uncategorized, and duplicates skipped.

    Raises:
        PermissionError: In demo mode, which is read-only.
    """
    df_new = df_transactions.copy()
    df_new["Date"] = pd.to_datetime(df_new["Date"])
    df_new["Amount"] = pd.to_numeric(df_new["Amount"], errors="coerce").round(amount_precision)

    df_root = read_root_csv()
    if df_root.empty:
        df_root = pd.DataFrame(columns=df_new.columns)
    df_root["Date"] = pd.to_datetime(df_root["Date"])
    df_root["Amount"] = pd.to_numeric(df_root["Amount"], errors="coerce").round(amount_precision)

    # Normalize whitespace in Descriptions
    for df in [df_root, df_new]:
        df["Description"] = df["Description"].fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()

    # Duplicate detection
    new_rows = []
    duplicate_count = 0
    for _, new_row in df_new.iterrows():
        candidates = df_root[
            (df_root["Date"] == new_row["Date"])
            & (df_root["Amount"] == new_row["Amount"])
            & (df_root["Card"] == new_row["Card"])
        ]

        is_duplicate = any(
            fuzz.partial_ratio(new_row["Description"], existing_desc) >= description_threshold
            for existing_desc in candidates["Description"]
        )

        if is_duplicate:
            duplicate_count += 1
        else:
            new_rows.append(new_row)

    if not new_rows:
        return f"No new transactions found. Skipped {duplicate_count} already in your data."

    # Append and save
    added_df = pd.DataFrame(new_rows, columns=df_new.columns)
    combined_df = added_df if df_root.empty else pd.concat([df_root, added_df], ignore_index=True)
    combined_df = combined_df.sort_values(by="Date", ascending=False)
    write_root_csv(combined_df)

    # Reporting
    purchases = added_df.loc[added_df["Amount"] > 0, "Amount"].sum()
    refunds = -added_df.loc[added_df["Amount"] < 0, "Amount"].sum()
    is_uncategorized = added_df["Category"].fillna("Uncategorized").str.lower() == "uncategorized"
    categorized_df = added_df[~is_uncategorized]
    uncategorized_df = added_df[is_uncategorized]

    lines = [f"Added {len(added_df)} new transactions: ${purchases:,.2f} in purchases"
             + (f", ${refunds:,.2f} in refunds." if refunds else ".")]
    lines.append(f"Categorized: {len(categorized_df)} (${categorized_df['Amount'].sum():,.2f})")
    lines.append(f"Uncategorized: {len(uncategorized_df)} (${uncategorized_df['Amount'].sum():,.2f})")
    lines.append(f"Skipped {duplicate_count} already in your data.")
    return "\n".join(lines)
