# Import Packages
import json
import os
import re

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config")
NECESSITY_PATH = os.path.join(CONFIG_DIR, "necessity_mapping.json")
RULE_PATH = os.path.join(CONFIG_DIR, "rule_mapping.json")

# Helper Functions
def load_categories():
    """
    Load the category names, spelled as in necessity_mapping.json.

    Returns:
        list[str]: Category names in file order, e.g. ['Groceries', ..., 'Wellbeing/Health Care'].
    """
    with open(NECESSITY_PATH, "r", encoding="utf-8") as f:
        necessity_data = json.load(f)
    return [cat for categories in necessity_data.values() for cat in categories]

def category_spellings():
    """
    Map each category name, lowercased, to its spelling in the config.

    Returns:
        dict[str, str]: e.g. {'wellbeing/health care': 'Wellbeing/Health Care', 'uncategorized': 'Uncategorized'}.
    """
    spellings = {cat.lower(): cat for cat in load_categories()}
    spellings["uncategorized"] = "Uncategorized"
    return spellings

def normalize_category_names(df):
    """
    Respell categories that differ from the config only in case, such as
    'Wellbeing/health care', so each category groups as one.

    Args:
        df (pd.DataFrame): DataFrame that may have a 'Category' column.

    Returns:
        pd.DataFrame: The same DataFrame, with 'Category' respelled in place.
    """
    if "Category" in df.columns:
        spellings = category_spellings()
        df["Category"] = df["Category"].map(
            lambda cat: spellings.get(cat.strip().lower(), cat) if isinstance(cat, str) else cat
        )
    return df

def normalize(text):
    """
    Normalize input text by lowercasing and removing non-alphanumeric characters.

    Args:
        text (str): The input string.

    Returns:
        str: Normalized string.
    """
    return re.sub(r'\W+', '', (text or "").lower())

def load_rules(rule_path):
    """
    Load and normalize rule mappings from JSON file.

    Args:
        rule_path (str): Path to the rule_mapping.json file.

    Returns:
        dict[str, list[str]]: Mapping of category, spelled as in necessity_mapping.json, -> list of normalized keywords.
    """
    with open(rule_path, "r", encoding="utf-8") as f:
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

def load_necessity_map(json_path):
    """
    Load necessity mapping and invert it to category -> necessity.

    Args:
        json_path (str): Path to the necessity_mapping.json file.

    Returns:
        dict[str, str]: Mapping of category -> 'Need' or 'Want'.
    """
    with open(json_path, "r", encoding="utf-8") as f:
        necessity_data = json.load(f)
    cat_to_nec = {}
    for necessity, categories in necessity_data.items():
        for cat in categories:
            cat_to_nec[cat.strip().lower()] = necessity
    return cat_to_nec

# Main Functions
def assign_necessities(df):
    """
    Categorizes and labels transactions with 'Necessity'.

    This function:
    - Applies necessity labels based on the category.
    - Returns a modified DataFrame.

    Args:
        df (pd.DataFrame): Input DataFrame.

    Returns:
        pd.DataFrame: Categorized DataFrame with new 'Necessity' column.
    """
    necessity_map = load_necessity_map(NECESSITY_PATH)

    df = df.copy()

    if "Category" not in df.columns:
        raise KeyError("'Category' column not found in input DataFrame")

    # Assign category and necessity
    df["Necessity"] = df["Category"].apply(
        lambda cat: necessity_map.get(str(cat).strip().lower(), "Unknown")
    )

    return df

def assign_categories(df):
    """
    Categorizes and labels transactions with 'Category'.

    This function:
    - Applies category rules based on keywords in transaction descriptions.
    - Applies necessity labels based on the category.
    - Returns a modified DataFrame.

    Args:
        df (pd.DataFrame): Input DataFrame with at least a 'Description' and 'Amount' column.

    Returns:
        pd.DataFrame: Categorized DataFrame with new 'Category' and 'Necessity' columns.
    """
    rules = load_rules(RULE_PATH)

    df = df.copy()

    if "Description" not in df.columns:
        raise KeyError("'Description' column not found in input DataFrame")

    # Assign category and necessity
    df["Category"] = df["Description"].apply(lambda x: assign_category(x, rules))

    return df
