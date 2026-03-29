"""FinTrack – UI Translation Dictionary."""

from __future__ import annotations

TRANSLATIONS: dict[str, str] = {
    # Categories
    "Income": "Einkommen",
    "Rent": "Miete",
    "Mortgage": "Hauskredit",
    "Utilities": "Nebenkosten",
    "Groceries": "Lebensmittel",
    "Drugstore": "Drogerie",
    "Bakery": "Bäcker",
    "Dining": "Auswärts Essen",
    "Transport": "Transport & Auto",
    "Childcare": "Kinderbetreuung",
    "Health": "Gesundheit",
    "Insurance": "Versicherungen",
    "Hardware Store": "Baumarkt",
    "Clothing": "Kleidung",
    "Memberships": "Mitgliedschaften",
    "Subscriptions": "Abos",
    "Shopping": "Shopping",
    "Media & Comms": "Medien & Internet",
    "Travel": "Urlaub & Reisen",
    "Taxes": "Steuern",
    "Savings & Investments": "Sparen & Investieren",
    "Personal Care": "Körperpflege",
    "Cash": "Bargeld",
    "Transfers": "Umbuchungen",
    "Leisure": "Freizeit & Hobby",
    "Home & Garden": "Haus & Garten",
    "Other": "Sonstiges",
    # Sub-labels
    "Child Benefits": "Kindergeld",
    "Tax Refund": "Steuererstattung",
    "Household Allowance": "Haushaltsgeld",
    "Own Account": "Eigenes Konto",
}

CATEGORY_ICONS: dict[str, str] = {
    "Income": "💰",
    "Rent": "🏠",
    "Mortgage": "🏛️",
    "Utilities": "⚡",
    "Groceries": "🛒",
    "Drugstore": "🫧",
    "Bakery": "🥐",
    "Dining": "🍽️",
    "Transport": "🚗",
    "Childcare": "🧸",
    "Health": "💊",
    "Insurance": "🛡️",
    "Hardware Store": "🔨",
    "Clothing": "👕",
    "Memberships": "🎟️",
    "Subscriptions": "📱",
    "Shopping": "🛍️",
    "Media & Comms": "📡",
    "Travel": "🏖️",
    "Taxes": "🏛️",
    "Savings & Investments": "📈",
    "Personal Care": "🧴",
    "Cash": "💵",
    "Transfers": "🔄",
    "Leisure": "🎨",
    "Home & Garden": "🏡",
    "Other": "📦",
}

CATEGORY_COLORS: dict[str, str] = {
    "Income": "#34d399",
    "Rent": "#8b5cf6",
    "Mortgage": "#8b5cf6",
    "Utilities": "#fbbf24",
    "Groceries": "#10b981",
    "Drugstore": "#f472b6",
    "Bakery": "#f59e0b",
    "Dining": "#f43f5e",
    "Transport": "#3b82f6",
    "Childcare": "#ec4899",
    "Health": "#ef4444",
    "Insurance": "#6366f1",
    "Hardware Store": "#f97316",
    "Clothing": "#d946ef",
    "Memberships": "#8b5cf6",
    "Subscriptions": "#06b6d4",
    "Shopping": "#ec4899",
    "Media & Comms": "#0ea5e9",
    "Travel": "#14b8a6",
    "Taxes": "#64748b",
    "Savings & Investments": "#22c55e",
    "Personal Care": "#f472b6",
    "Cash": "#84cc16",
    "Transfers": "#94a3b8",
    "Leisure": "#f59e0b",
    "Home & Garden": "#14b8a6",
    "Other": "#cbd5e1",
}


def translate(text: str | None) -> str:
    """Translate an internal ENUM string to German UI string."""
    if not text:
        return ""
    return TRANSLATIONS.get(text, text)


def get_icon(text: str | None) -> str:
    if not text:
        return "📦"
    return CATEGORY_ICONS.get(text, "📦")


def get_color(text: str | None) -> str:
    if not text:
        return "var(--accent)"
    return CATEGORY_COLORS.get(text, "var(--accent)")
