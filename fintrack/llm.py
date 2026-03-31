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
        lines.append("Here are similar past transactions and their categories:\n")
        for ex in examples[-5:]:  # max 5 examples
            lines.append(
                f"Recipient: {ex.recipient}\nPurpose: {ex.raw_purpose or ex.purpose}\n"
                f"→ Category: {ex.category}\n"
            )
        lines.append("---\n")

    lines.append("Now categorize this transaction:")
    lines.append(f"Recipient: {recipient}")
    lines.append(f"Purpose: {purpose}")
    if amazon_context:
        lines.append(f"\nNote: This is an Amazon order matching these items:\n{amazon_context}")

    lines.append("\nRespond with only the category name.")
    return "\n".join(lines)


def _fetch_similar(session: Session, recipient: str, purpose: str) -> list[Transaction]:
    """RAG: retrieve past transactions with the same recipient (or similar purpose)."""
    # For Amazon, we want to find examples that were categorized more specifically than just "Shopping"
    is_amazon = "amazon" in recipient.lower() or "amzn" in recipient.lower()

    query = session.query(Transaction).filter(
        Transaction.category.isnot(None),
        Transaction.recipient.ilike(f"%{recipient[:20]}%"),
    )

    if is_amazon:
        # ONLY use examples that were categorized more specifically than "Shopping"
        # If none exist, return zero examples so the LLM relies on rules + context
        rows = (
            query.filter(Transaction.category != "Shopping")
            .order_by(
                Transaction.status.desc(),
                Transaction.date.desc(),
            )
            .limit(5)
            .all()
        )
    else:
        rows = (
            query.order_by(
                Transaction.status.desc(),
                Transaction.date.desc(),
            )
            .limit(5)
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
    examples = _fetch_similar(session, recipient, purpose)
    prompt = _build_prompt(recipient, raw_purpose or purpose, examples, amazon_context)

    # Use restricted categories if provided, otherwise full list
    cats_to_use = allowed_categories if allowed_categories else CATEGORIES
    system_prompt = """\
You are a personal finance categorization assistant.
Your task is to assign exactly one category to a bank transaction.

Available categories:
{categories}

Rules:
- Respond with ONLY the category name, nothing else.
- Do not explain your reasoning.
- Do not add punctuation or quotes.
- If order details are provided (e.g. for Amazon), use them to find the most specific category.
- Only use 'Shopping' if no other specific category fits.
- If unsure, respond with: Other
""".format(categories="\n".join(f"- {c}" for c in cats_to_use))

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
