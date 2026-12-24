"""Addresses of pages that several pages link to."""
from urllib.parse import urlencode

MERCHANT_PAGE = "/merchant"
WHAT_IF_PAGE = "/tools/whatif"
REVIEW_PAGE = "/review"


def merchant_href(name):
    """The merchant page for a cleaned merchant name, such as 'UBER EATS'."""
    return f"{MERCHANT_PAGE}?{urlencode({'name': name})}"


def review_href(month):
    """The month in review for a month (a pd.Period or 'YYYY-MM')."""
    return f"{REVIEW_PAGE}?{urlencode({'month': str(month)})}"


def transactions_href(search):
    """The Transactions page with its search box filled in."""
    return f"/transactions?{urlencode({'q': search})}"
