"""Numbers, months and counts written the same way on every page."""
import pandas as pd


def money(amount, cents=True):
    """
    An amount of money: '$1,234.56', or '$1,235' with cents=False.
    Negative amounts read '-$12.00'. None reads as ''.
    """
    if amount is None or pd.isna(amount):
        return ""
    digits = 2 if cents else 0
    amount = round(float(amount), digits)
    text = f"${abs(amount):,.{digits}f}"
    return "-" + text if amount < 0 else text


def percent(fraction, signed=False):
    """0.4123 -> '41%'; with signed=True, '+41%' or '−41%' (a true minus sign)."""
    value = round(fraction * 100)
    if not signed or value == 0:
        return f"{abs(value) if signed else value}%"
    return f"{'+' if value > 0 else '−'}{abs(value)}%"


def month_name(month, short=False):
    """A pd.Period or timestamp -> 'November 2026', or 'Nov 2026' with short=True."""
    return pd.Period(month, freq="M").strftime("%b %Y" if short else "%B %Y")


def month_range(months):
    """'December 2025 – November 2026' for a run of months, or one month's name."""
    if len(months) == 0:
        return ""
    first, last = months[0], months[-1]
    if first == last:
        return month_name(first)
    return f"{month_name(first)} – {month_name(last)}"


def plural(n, word, plural_word=None):
    """'1 transaction', '3 transactions'; thousands get a comma."""
    return f"{n:,} {word if n == 1 else (plural_word or word + 's')}"
