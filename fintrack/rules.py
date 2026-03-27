"""FinTrack – deterministic rule engine.

Rules are loaded from rules.yaml (one-time at startup).
Each rule has:
  - match: dict with optional keys 'recipient' and 'purpose' (regex patterns)
  - category: str
  - sub_label: str (optional)

Example rules.yaml:
  - match:
      recipient: "REWE|ALDI|EDEKA|LIDL|CAP MARKT|SPAR"
    category: Groceries

  - match:
      recipient: "TROELSCH|SEHNE BACKWAREN|BAECKEREI|BAECKERHAUS|KONDITOREI"
    category: Bakery
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

from fintrack.categories import CATEGORY_SET


@dataclass
class Rule:
    recipient_pattern: re.Pattern | None
    purpose_pattern: re.Pattern | None
    category: str
    sub_label: str | None


def load_rules(rules_path: str | Path = "rules.yaml") -> list[Rule]:
    path = Path(rules_path)
    if not path.exists():
        return []

    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or []

    rules: list[Rule] = []
    for entry in raw:
        match = entry.get("match", {})
        category = entry.get("category", "Other")
        if category not in CATEGORY_SET:
            raise ValueError(f"Unknown category '{category}' in rules.yaml")

        recipient_pat = (
            re.compile(match["recipient"], re.IGNORECASE) if "recipient" in match else None
        )
        purpose_pat = (
            re.compile(match["purpose"], re.IGNORECASE) if "purpose" in match else None
        )

        rules.append(
            Rule(
                recipient_pattern=recipient_pat,
                purpose_pattern=purpose_pat,
                category=category,
                sub_label=entry.get("sub_label"),
            )
        )
    return rules


def apply_rules(
    recipient: str,
    purpose: str,
    rules: list[Rule],
) -> Optional[tuple[str, str | None]]:
    """
    Try to match against all rules in order.
    Returns (category, sub_label) on first match, or None if no rule matches.
    """
    for rule in rules:
        recipient_ok = rule.recipient_pattern is None or rule.recipient_pattern.search(recipient)
        purpose_ok = rule.purpose_pattern is None or rule.purpose_pattern.search(purpose)

        if recipient_ok and purpose_ok:
            return rule.category, rule.sub_label

    return None
