"""FinTrack – anomaly detection (Phase 4)."""

from __future__ import annotations

import logging
from typing import Optional

import ollama
from sqlalchemy.orm import Session

from fintrack.models import Transaction

logger = logging.getLogger(__name__)

# Categories that are "normal" on the joint account and should not trigger the threshold heuristic
JOINT_NORMAL_CATEGORIES = {"Rent", "Utilities", "Groceries", "Bakery", "Transfers", "Income"}

_ANOMALY_PROMPT = """\
You are a personal finance anomaly detector.
Analyze whether this transaction is unusual or suspicious given the context.

Transaction:
  Date: {date}
  Recipient: {recipient}
  Purpose: {purpose}
  Amount: {amount} EUR
  Account: {account_type}
  Category: {category}

Historical context (similar past transactions):
{history}

Is this transaction anomalous? Consider: unexpected amount, wrong account, unusual merchant.
Respond with exactly two lines:
  Line 1: YES or NO
  Line 2: One-sentence reason (max 120 characters)
"""


def _build_history_text(similar: list[Transaction]) -> str:
    if not similar:
        return "  (no similar past transactions found)"
    lines = []
    for tx in similar[:5]:
        lines.append(f"  {tx.date} · {tx.recipient} · {tx.amount} EUR · {tx.category}")
    return "\n".join(lines)


def detect_anomaly(
    tx: Transaction,
    session: Session,
    threshold_eur: float = 200.0,
    model: str = "llama3.2:3b",
    base_url: str = "http://localhost:11434",
) -> tuple[bool, Optional[str]]:
    """
    Check whether a transaction is anomalous.
    Returns (is_anomaly, reason_string_or_None).
    """
    # --- Heuristic 1: large expense on joint account in unexpected category ---
    is_expense = tx.amount < 0
    is_large = abs(tx.amount) > threshold_eur
    category = tx.category or "Other"

    heuristic_triggered = (
        is_expense
        and is_large
        and tx.account_type == "joint"
        and category not in JOINT_NORMAL_CATEGORIES
    )

    if not heuristic_triggered:
        return False, None

    # --- Fetch historical context ---
    similar = (
        session.query(Transaction)
        .filter(
            Transaction.recipient.ilike(f"%{tx.recipient[:20]}%"),
            Transaction.id != tx.id,
        )
        .order_by(Transaction.date.desc())
        .limit(5)
        .all()
    )

    history_text = _build_history_text(similar)
    prompt = _ANOMALY_PROMPT.format(
        date=tx.date,
        recipient=tx.recipient,
        purpose=tx.raw_purpose or tx.purpose,
        amount=tx.amount,
        account_type=tx.account_type,
        category=category,
        history=history_text,
    )

    try:
        client = ollama.Client(host=base_url)
        response = client.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            options={"temperature": 0},
        )
        raw = response.message.content.strip()
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        verdict = lines[0].upper() if lines else "NO"
        reason = lines[1] if len(lines) > 1 else None
        return verdict.startswith("YES"), reason
    except Exception as exc:
        logger.error("Anomaly detection LLM call failed: %s", exc)
        # Fall back to heuristic-only: flag it without a reason
        return True, f"Large {category} expense on joint account (heuristic, LLM unavailable)"
