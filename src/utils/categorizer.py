"""
Keyword categorizer: a transaction gets the first category whose keyword
appears in its description. Keywords are in config/rule_mapping.json.
Phase 2 of the plan replaces this with whole-word rules, merchant memory and
a small model.
"""
import json
import os
import re

from config import settings


def load_categories():
    """
    Load the category names, spelled as in necessity_mapping.json.

    Returns:
        list[str]: Category names in file order, e.g. ['Groceries', ..., 'Wellbeing/Health Care'].
    """
    with open(os.path.join(settings.CONFIG_DIR, "necessity_mapping.json"), "r", encoding="utf-8") as f:
        necessity_data = json.load(f)
    return [cat for categories in necessity_data.values() for cat in categories]


def category_spellings():
    """
    Map each category name, lowercased, to its spelling in the config.

    Returns:
        dict[str, str]: e.g. {'wellbeing/health care': 'Wellbeing/Health Care'}.
    """
    return {cat.lower(): cat for cat in load_categories()}


def normalize(text):
    """
    Normalize input text by lowercasing and removing non-alphanumeric characters.

    Args:
        text (str): The input string.

    Returns:
        str: Normalized string.
    """
    return re.sub(r'\W+', '', (text or "").lower())


def load_rules():
    """
    Load and normalize the keyword rules from rule_mapping.json.

    Returns:
        dict[str, list[str]]: Mapping of category, spelled as in necessity_mapping.json, -> list of normalized keywords.
    """
    with open(os.path.join(settings.CONFIG_DIR, "rule_mapping.json"), "r", encoding="utf-8") as f:
        raw_rules = json.load(f)
    spellings = category_spellings()
    return {
        spellings.get(category.lower(), category.capitalize()): [normalize(keyword) for keyword in keywords]
        for category, keywords in raw_rules.items()
    }


def assign_category(description, rules):
    """
    Assign a category to a transaction based on keyword matching.

    Args:
        description (str): The transaction description.
        rules (dict[str, list[str]]): Category keyword rules, from load_rules.

    Returns:
        str: Assigned category or 'Uncategorized'.
    """
    desc_norm = normalize(description)
    for category, keywords in rules.items():
        if any(kw in desc_norm for kw in keywords):
            return category
    return "Uncategorized"


def assign_categories(df):
    """
    Add a 'Category' column from the keyword rules.

    Args:
        df (pd.DataFrame): Transactions with a 'Description' column.

    Returns:
        pd.DataFrame: A copy with 'Category' set.
    """
    if "Description" not in df.columns:
        raise KeyError("'Description' column not found in input DataFrame")

    rules = load_rules()
    df = df.copy()
    df["Category"] = df["Description"].apply(lambda x: assign_category(x, rules))
    return df
