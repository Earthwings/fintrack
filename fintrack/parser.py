"""FinTrack – ING CSV parser.

ING exports have a metadata header block (lines 1-12 roughly) followed by
a data section starting with a line whose first cell is "Buchung".

Two column variants exist:
  - Joint account ("Girokonto Dennis  Miri"): includes a "Notiz" column
  - Individual account ("Girokonto Dennis"):   no "Notiz" column

Encoding: latin-1 (ISO-8859-1)
Delimiter: ;
Amount format: German locale (1.234,56 → 1234.56)
Date format: DD.MM.YYYY
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


@dataclass
class RawTransaction:
    date: date
    recipient: str
    purpose: str
    raw_purpose: str
    amount: float
    currency: str
    account_type: str  # 'joint' | 'individual'
    source_file: str


def _parse_german_amount(value: str) -> float:
    """Convert German-locale number string to float. '-1.234,56' → -1234.56"""
    cleaned = value.strip().replace(".", "").replace(",", ".")
    return float(cleaned)


def _parse_date(value: str) -> date:
    return datetime.strptime(value.strip(), "%d.%m.%Y").date()


def _detect_account_type(kontoname: str) -> str:
    """Derive account_type from the Kontoname metadata line."""
    # Joint account contains both names (Dennis + Miri / Miriam)
    if re.search(r"miri", kontoname, re.IGNORECASE):
        return "joint"
    return "individual"


def parse_ing_csv(filepath: str | Path) -> list[RawTransaction]:
    """Parse an ING Girokonto CSV export and return normalized transactions."""
    filepath = Path(filepath)
    source_file = filepath.name

    with open(filepath, encoding="latin-1") as fh:
        lines = fh.readlines()

    # --- Extract metadata from header ---
    account_type = "individual"
    for line in lines[:15]:
        if line.startswith("Kontoname"):
            parts = line.split(";", 1)
            if len(parts) > 1:
                account_type = _detect_account_type(parts[1])
            break

    # --- Find the data header row ---
    data_start = None
    for i, line in enumerate(lines):
        if line.startswith("Buchung"):
            data_start = i
            break

    if data_start is None:
        raise ValueError(f"No data section found in {filepath}. Is this an ING CSV export?")

    data_lines = [line.rstrip("\n") for line in lines[data_start:]]

    reader = csv.DictReader(data_lines, delimiter=";")
    has_notiz = "Notiz" in (reader.fieldnames or [])

    transactions: list[RawTransaction] = []
    for row in reader:
        # Skip rows that look like group separators (ING sometimes inserts blank rows)
        buchung = row.get("Buchung", "").strip()
        if not buchung:
            continue

        raw_purpose = row.get("Verwendungszweck", "").strip()
        # For the display/matching purpose, prefer Notiz if present and non-empty
        notiz = row.get("Notiz", "").strip() if has_notiz else ""
        purpose = notiz if notiz else raw_purpose

        try:
            amount = _parse_german_amount(row.get("Betrag", "0"))
        except ValueError:
            continue  # Skip malformed rows

        try:
            tx_date = _parse_date(buchung)
        except ValueError:
            continue

        transactions.append(
            RawTransaction(
                date=tx_date,
                recipient=row.get("Auftraggeber/Empfänger", "").strip(),
                purpose=purpose,
                raw_purpose=raw_purpose,
                amount=amount,
                currency=row.get("Währung", "EUR").strip() or "EUR",
                account_type=account_type,
                source_file=source_file,
            )
        )

    return transactions
