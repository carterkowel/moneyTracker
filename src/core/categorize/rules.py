"""
Matching descriptions against your rules and the seed keywords in
config/rule_mapping.json.

Words match whole, ignoring case and punctuation: "pho" finds "PHO HOA 123"
but not "ROGERS PHONE", and "gap" no longer finds "SINGAPORE AIR". A phrase of
several words also matches them run together: "save on foods" finds
"SAVEONFOODS".
"""
import json
import os
import re
from dataclasses import dataclass

from config import settings
from core.merchant import words


def phrase_pattern(phrase):
    """A regex that finds `phrase` as whole words in text passed through words(), or None if it has no words."""
    normalized = words(phrase)
    if not normalized:
        return None
    alternatives = [re.escape(normalized)]
    if " " in normalized:
        alternatives.append(re.escape(normalized.replace(" ", "")))
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(alternatives) + r")(?![a-z0-9])")


@dataclass
class Rule:
    """One of your rules (the rules table)."""
    id: int
    pattern: str
    is_regex: bool
    category: str
    card: str = None
    min_cents: int = None
    max_cents: int = None
    regex: re.Pattern = None

    @classmethod
    def from_row(cls, row):
        """A Rule from a row of repo.rules(), or None if its pattern can't be used."""
        is_regex = bool(row["is_regex"])
        try:
            regex = re.compile(row["pattern"], re.IGNORECASE) if is_regex else phrase_pattern(row["pattern"])
        except re.error:
            regex = None
        if regex is None:
            return None

        def number(value):
            return None if value is None or value != value else int(value)  # NaN from pandas -> None

        card = row["card"] if isinstance(row["card"], str) and row["card"] else None
        return cls(int(row["id"]), row["pattern"], is_regex, row["category"], card,
                   number(row["min_cents"]), number(row["max_cents"]), regex)

    def matches(self, description, cents, card):
        if self.card and card != self.card:
            return False
        if self.min_cents is not None and cents < self.min_cents:
            return False
        if self.max_cents is not None and cents > self.max_cents:
            return False
        return bool(self.regex.search(description if self.is_regex else words(description)))

    def describe(self):
        """The rule in words, e.g. 'description has "jj bean", over $20.00'."""
        text = f'description matches /{self.pattern}/' if self.is_regex else f'description has "{self.pattern}"'
        if self.card:
            from core.parsers import card_label  # here to keep core.categorize light to import
            text += f", on {card_label(self.card)}"
        if self.min_cents is not None and self.max_cents is not None:
            text += f", ${self.min_cents / 100:,.2f} to ${self.max_cents / 100:,.2f}"
        elif self.min_cents is not None:
            text += f", ${self.min_cents / 100:,.2f} or more"
        elif self.max_cents is not None:
            text += f", up to ${self.max_cents / 100:,.2f}"
        return text


def load_rules(df):
    """Rules from repo.rules(), in the order they're tried: newest first."""
    return [rule for rule in (Rule.from_row(row) for _, row in df.iterrows()) if rule is not None]


def first_match(rules, description, cents, card):
    return next((rule for rule in rules if rule.matches(description, cents, card)), None)


@dataclass
class SeedMatch:
    category: str
    keyword: str


class Seeds:
    """
    The keywords in config/rule_mapping.json. When several match, the longest
    wins: "uber eats" (Restaurants) beats "uber" (Transportation).
    """

    def __init__(self, mapping, category_names):
        spelled = {name.lower(): name for name in category_names}
        self.entries = []  # (category, keyword, pattern, length)
        for category, keywords in mapping.items():
            name = spelled.get(category.strip().lower())
            if name is None:  # a category you've since removed or renamed
                continue
            for keyword in keywords:
                pattern = phrase_pattern(keyword)
                if pattern is not None:
                    self.entries.append((name, keyword, pattern, len(words(keyword))))

    @classmethod
    def load(cls, category_names):
        try:
            with open(os.path.join(settings.CONFIG_DIR, "rule_mapping.json"), encoding="utf-8") as f:
                mapping = json.load(f)
        except FileNotFoundError:
            mapping = {}
        return cls(mapping, category_names)

    def __len__(self):
        return len(self.entries)

    def match(self, description):
        text = words(description)
        best = None
        for category, keyword, pattern, length in self.entries:
            if (best is None or length > best[2]) and pattern.search(text):
                best = (category, keyword, length)
        return SeedMatch(best[0], best[1]) if best else None
