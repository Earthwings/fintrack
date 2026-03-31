"""FinTrack – LLM categorization via Ollama (RAG + few-shot)."""

from __future__ import annotations

import logging
from typing import Optional

import ollama
from sqlalchemy.orm import Session

from fintrack.categories import CATEGORIES, CATEGORY_SET
from fintrack.models import Transaction

logger = logging.getLogger(__name__)

# System prompt template logic is now inside llm_categorize


def _build_prompt(
    recipient: str, purpose: str, examples: list[Transaction], amazon_context: Optional[str] = None
) -> str:
    lines = []

    if examples:
        lines.append("Hier sind ähnliche vergangene Buchungen und ihre Kategorien:\n")
        for ex in examples[-5:]:  # max 5 examples
            lines.append(
                f"Empfänger: {ex.recipient}\nZweck: {ex.raw_purpose or ex.purpose}\n"
                f"→ Kategorie: {ex.category}\n"
            )
        lines.append("---\n")

    lines.append("Kategorisiere nun diese Buchung:")
    lines.append(f"Empfänger: {recipient}")
    lines.append(f"Zweck: {purpose}")
    if amazon_context:
        lines.append(f"\nHinweis: Dies ist eine Amazon-Bestellung mit folgenden Artikeln:\n{amazon_context}")

    lines.append("\nAntworte nur mit dem Namen der Kategorie (englisches Schlagwort).")
    return "\n".join(lines)


def _fetch_similar(
    session: Session, recipient: str, purpose: str, allowed_categories: Optional[list[str]] = None
) -> list[Transaction]:
    """RAG: retrieve past transactions with the same recipient (or similar purpose)."""
    # For Amazon, we want to find examples that were categorized more specifically than just "Shopping"
    is_amazon = "amazon" in recipient.lower() or "amzn" in recipient.lower()

    if is_amazon and allowed_categories:
        # User requested: find high-quality examples from DIFFERENT categories
        # We try to get the 1 most recent manual/auto correction per allowed category
        examples = []
        for cat in allowed_categories:
            if cat == "Shopping":
                continue
            ex = (
                session.query(Transaction)
                .filter(
                    Transaction.recipient.ilike(f"%{recipient[:20]}%"),
                    Transaction.category == cat,
                    Transaction.status.in_(["manual_correction", "auto_categorized"]),
                )
                .order_by(Transaction.date.desc())
                .first()
            )
            if ex:
                examples.append(ex)
            if len(examples) >= 10:
                break
        if len(examples) >= 3:
            return examples

    # Fallback to standard latest logic
    query = session.query(Transaction).filter(
        Transaction.category.isnot(None),
        Transaction.recipient.ilike(f"%{recipient[:20]}%"),
    )

    if allowed_categories:
        query = query.filter(Transaction.category.in_(allowed_categories))

    if is_amazon:
        # ONLY use examples that were categorized more specifically than "Shopping"
        query = query.filter(Transaction.category != "Shopping")

    # Prioritize manual_correction status
    from sqlalchemy import case

    status_order = case(
        {
            "manual_correction": 1,
            "auto_categorized": 2,
            "llm_categorized": 3,
        },
        else_=4,
    )

    rows = (
        query.order_by(
            status_order.asc(),
            Transaction.date.desc(),
        )
        .limit(10 if is_amazon else 5)
        .all()
    )
    return rows


def llm_categorize(
    recipient: str,
    purpose: str,
    raw_purpose: str,
    session: Session,
    model: str = "llama3.2:3b",
    base_url: str = "http://localhost:11434",
    amazon_context: Optional[str] = None,
    allowed_categories: Optional[list[str]] = None,
) -> Optional[str]:
    """
    Ask the LLM to categorize a transaction.
    Returns a valid category string, or None on failure.
    """
    examples = _fetch_similar(session, recipient, purpose, allowed_categories)
    prompt = _build_prompt(recipient, raw_purpose or purpose, examples, amazon_context)

    # Use restricted categories if provided, otherwise full list
    cats_to_use = allowed_categories if allowed_categories else CATEGORIES

    from fintrack.i18n import TRANSLATIONS

    cat_list_str = "\n".join(
        f"- {c} ({TRANSLATIONS.get(c, '')})" for c in cats_to_use if c != "Other"
    )

    system_prompt = f"""\
Du bist ein Assistent zur Kategorisierung von persönlichen Finanzen.
Deine Aufgabe ist es, einer Bankbuchung genau eine Kategorie zuzuweisen.

Verfügbare Kategorien (bitte antworte mit dem ENGLISCHEN Schlagwort links):
{cat_list_str}
- Other (Sonstiges)

Regeln:
- Antworte NUR mit dem Namen der Kategorie (dem englischen Wort), sonst nichts.
- Keine Erklärungen, keine Satzzeichen, keine Anführungszeichen.
- Wenn Bestelldetails vorhanden sind (z.B. von Amazon), nutze diese für eine möglichst spezifische Zuordnung.
- Nutze 'Shopping' (Shopping) NUR dann, wenn absolut keine spezifischere Kategorie passt.
- Bevorzuge spezifische Kategorien gegenüber 'Shopping':
  - Waschmittel, Hygieneartikel, Windeln, Kosmetik, Parfüm -> 'Drugstore' (Drogerie)
  - Werkzeug, Schrauben, Glühbirnen, Farben, Dichtstoffe, Kleber -> 'Hardware Store' (Baumarkt)
  - Haushaltshilfe, Küchengeräte, Handtücher, Möbel, Bodenpflege/Holzseife -> 'Home & Garden' (Haus & Garten)
  - Lebensmittel, Getränke, Kaffeebohnen, Snacks -> 'Groceries' (Lebensmittel)
  - Bücher, Apps, IT-Zubehör, Kabel, Software -> 'Media & Comms' (Medien & IT)
  - Spielzeug, Lernspiele, Experimentierkästen, Geschenke für Kinder -> 'Childcare' (Kinderbetreuung)
  - T-Shirts, Schuhe, Sportbekleidung -> 'Clothing' (Kleidung)
- Wenn du unsicher bist oder absolut nichts passt, antworte mit: Other
"""

    try:
        client = ollama.Client(host=base_url)
        response = client.chat(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            options={"temperature": 0},
        )
        raw = response.message.content.strip()

        # Validate against allowed categories
        valid_set = set(cats_to_use)
        if raw in valid_set:
            return raw

        # Try case-insensitive match
        for cat in cats_to_use:
            if cat.lower() == raw.lower():
                return cat

        logger.warning("LLM returned unknown or restricted category: %r", raw)
        return "Other" if "Other" in valid_set else None
    except Exception as exc:
        logger.error("Ollama call failed: %s", exc)
        return None
