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
            tx_date = datetime.strptime(buchung, "%d.%m.%Y").date()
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


def parse_dkb_csv(filepath: str | Path) -> list[RawTransaction]:
    """Parse a DKB CSV export.

    Headers are at line 5. Date format: DD.MM.YY.
    """
    filepath = Path(filepath)
    source_file = filepath.name

    with open(filepath, encoding="utf-8") as fh:
        lines = fh.readlines()

    # Detect account type from first line
    account_type = "individual"
    if len(lines) > 0:
        first_line = lines[0].lower()
        if "girokonto" in first_line:
            account_type = "individual"
        elif "tagesgeld" in first_line:
            account_type = "individual"  # DKB Tagesgeld is also individual usually

    data_start = None
    for i, line in enumerate(lines):
        if "Buchungsdatum" in line:
            data_start = i
            break

    if data_start is None:
        raise ValueError(f"No data section found in {filepath}. Is this a DKB CSV export?")

    data_lines = [line.rstrip("\n").replace("\ufeff", "") for line in lines[data_start:]]
    reader = csv.DictReader(data_lines, delimiter=";")

    transactions: list[RawTransaction] = []
    for row in reader:
        buchung = row.get("Buchungsdatum", "").strip()
        if not buchung:
            continue

        amount_str = row.get("Betrag (€)", "0") or row.get("Betrag", "0")
        try:
            amount = _parse_german_amount(amount_str)
        except ValueError:
            continue

        try:
            # DKB uses DD.MM.YY
            tx_date = datetime.strptime(buchung, "%d.%m.%y").date()
        except ValueError:
            continue

        recipient = row.get("Zahlungsempfänger*in", "").strip() or row.get("Zahlungspflichtige*r", "").strip()
        raw_purpose = row.get("Verwendungszweck", "").strip()

        transactions.append(
            RawTransaction(
                date=tx_date,
                recipient=recipient,
                purpose=raw_purpose,
                raw_purpose=raw_purpose,
                amount=amount,
                currency="EUR",
                account_type=account_type,
                source_file=source_file,
            )
        )
    return transactions

def parse_comdirect_csv(filepath: str | Path) -> list[RawTransaction]:
    """Parse a comdirect CSV export."""
    filepath = Path(filepath)
    source_file = filepath.name

    # Comdirect usually uses latin-1 or cp1252
    with open(filepath, encoding="latin-1") as fh:
        lines = fh.readlines()

    # Find the data header row (Buchungstag;Wertstellung (Valuta);...)
    data_start = None
    for i, line in enumerate(lines):
        if "Buchungstag" in line and ";" in line:
            data_start = i
            break

    if data_start is None:
        raise ValueError(f"No data section found in {filepath}. Is this a comdirect CSV export?")

    data_lines = [line.rstrip("\n") for line in lines[data_start:]]
    reader = csv.DictReader(data_lines, delimiter=";")
    
    # Clean quotes from fieldnames
    if reader.fieldnames:
        reader.fieldnames = [f.strip('"') for f in reader.fieldnames]

    transactions: list[RawTransaction] = []
    for row in reader:
        # csv.DictReader might return None for missing columns if restval is None
        def get_val(key, default=""):
            val = row.get(key)
            if val is None:
                # Key might be quoted in the row? No, DictReader handles that if fieldnames are right.
                # But it might be missing if the row is short.
                return default
            return val.strip().strip('"')

        buchung = get_val("Buchungstag")
        if not buchung or buchung == "offen":
            continue

        amount_str = get_val("Umsatz in EUR", "0")
        try:
            amount = _parse_german_amount(amount_str)
        except ValueError:
            continue

        try:
            tx_date = datetime.strptime(buchung, "%d.%m.%Y").date()
        except ValueError:
            continue

        text = get_val("Buchungstext")
        recipient = "Unknown"
        purpose = text

        # Attempt to split comdirect's unified "Buchungstext"
        # Format often: "Empfänger: [Name]Kto/IBAN: ... Buchungstext: [Purpose]"
        # Or: "Auftraggeber: [Name] Buchungstext: [Purpose]"
        
        if "Empfänger: " in text:
            parts = text.split("Empfänger: ", 1)[1]
            if "Kto/IBAN:" in parts:
                recipient = parts.split("Kto/IBAN:", 1)[0].strip()
            elif " Buchungstext:" in parts:
                recipient = parts.split(" Buchungstext:", 1)[0].strip()
            else:
                recipient = parts[:70].strip()
        elif "Auftraggeber: " in text:
            parts = text.split("Auftraggeber: ", 1)[1]
            if " Buchungstext:" in parts:
                recipient = parts.split(" Buchungstext:", 1)[0].strip()
            else:
                recipient = parts[:70].strip()

        if " Buchungstext: " in text:
            purpose = text.split(" Buchungstext: ", 1)[1].strip()

        transactions.append(
            RawTransaction(
                date=tx_date,
                recipient=recipient,
                purpose=purpose,
                raw_purpose=text,
                amount=amount,
                currency="EUR",
                account_type="individual",
                source_file=source_file,
            )
        )

    return transactions
