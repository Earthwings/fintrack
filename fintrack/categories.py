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
