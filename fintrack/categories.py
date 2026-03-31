"""FinTrack – predefined categories, sub-labels, and trip-tag helpers."""

from __future__ import annotations

CATEGORIES: list[str] = [
    "Income",
    "Rent",
    "Mortgage",
    "Utilities",
    "Groceries",
    "Drugstore",
    "Bakery",
    "Dining",
    "Transport",
    "Childcare",
    "Health",
    "Insurance",
    "Memberships",
    "Subscriptions",
    "Shopping",
    "Travel",
    "Media & Comms",
    "Clothing",
    "Hardware Store",
    "Taxes",
    "Savings & Investments",
    "Personal Care",
    "Transfers",
    "Cash",
    "Leisure",
    "Home & Garden",
    "Other",
]

# Sub-labels per category (empty list = no sub-labels offered)
SUB_LABELS: dict[str, list[str]] = {
    "Income": ["Child Benefits", "Tax Refund"],
    "Transfers": ["Household Allowance", "Own Account"],
}

CATEGORY_SET = set(CATEGORIES)

# Blacklists for specific recipients
AMAZON_BLACKLIST = [
    "Income",
    "Rent",
    "Mortgage",
    "Utilities",
    "Insurance",
    "Taxes",
    "Savings & Investments",
    "Transfers",
    "Cash",
]

PAYPAL_BLACKLIST = [
    "Income",
    "Mortgage",
    "Insurance",
    "Taxes",
    "Savings & Investments",
    "Transfers",
    "Cash",
]


def get_restricted_categories(recipient: str) -> list[str] | None:
    """Returns a list of allowed categories for a given recipient, if restricted."""
    r = recipient.lower()
    if "amazon" in r or "amzn" in r:
        blacklist = AMAZON_BLACKLIST
    elif "paypal" in r:
        blacklist = PAYPAL_BLACKLIST
    else:
        return None

    return [c for c in CATEGORIES if c not in blacklist]
