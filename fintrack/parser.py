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
from typing import Any, Dict, List, Optional

import yaml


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
    account: str | None = None


@dataclass
class ParsedStatement:
    account: str
    bank: str
    iban: str | None
    start_date: date
    end_date: date
    transactions: list[RawTransaction]


def load_accounts(accounts_path: str | Path = "accounts.yaml") -> List[Dict[str, Any]]:
    """Load account metadata from YAML."""
    path = Path(accounts_path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
        return data.get("accounts", []) if data else []


def identify_account(
    accounts: List[Dict[str, Any]],
    iban: Optional[str] = None,
    filename: Optional[str] = None,
    text: Optional[str] = None,
) -> Dict[str, Any] | None:
    """Identify account metadata from IBAN, filename or text patterns."""
    if not accounts:
        return None
        
    # 1. Match by IBAN (exact or suffix)
    if iban:
        clean_iban = iban.replace(" ", "")
        for acc in accounts:
            acc_iban = acc.get("iban", "").replace(" ", "")
            if acc_iban:
                # If acc_iban is a suffix pattern like "...5620", check endswith
                suffix = acc_iban.replace("...", "")
                if clean_iban == acc_iban or clean_iban.endswith(suffix):
                    return acc
                
    # 2. Match by patterns in filename or text
    for acc in accounts:
        patterns = acc.get("patterns", [])
        for p in patterns:
            p_str = str(p).lower()
            if filename and p_str in filename.lower():
                return acc
            if text and p_str in text.lower():
                return acc
                
    return None


def format_account_name(name: str | None, bank: str, iban: str | None, account_type: str) -> str:
    """Format account name as requested: [Name] [AccountType] [Bank] <short-iban>"""
    short_iban = ""
    if iban and len(iban) >= 4:
        short_iban = f"...{iban[-4:]}"
    
    parts = []
    if name:
        parts.append(name)
    
    # Map internal account types to user-friendly strings
    type_map = {
        "joint": "Gemeinschaftskonto",
        "individual": "Girokonto",
        "savings": "Extra-Konto",
        "child": "Sparkonto",
    }
    parts.append(type_map.get(account_type, account_type.capitalize()))
    parts.append(bank)
    if short_iban:
        parts.append(short_iban)
    
    return " ".join(parts)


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


def parse_ing_csv(filepath: str | Path) -> ParsedStatement:
    """Parse an ING Girokonto CSV export and return normalized transactions."""
    filepath = Path(filepath)
    source_file = filepath.name

    with open(filepath, encoding="latin-1") as fh:
        lines = fh.readlines()

    # --- Extract metadata from header ---
    bank = "ING"
    iban = None
    start_date = None
    end_date = None
    kontoname = ""

    for line in lines[:20]:
        if line.startswith("IBAN"):
            parts = line.split(";", 1)
            if len(parts) > 1:
                iban = parts[1].strip().replace(" ", "")
        elif line.startswith("Kontoname"):
            parts = line.split(";", 1)
            if len(parts) > 1:
                kontoname = parts[1].strip()
        elif line.startswith("Zeitraum"):
            parts = line.split(";", 1)
            if len(parts) > 1:
                period = parts[1].strip()
                # Format: 27.03.2025 - 27.03.2026
                match = re.search(r"(\d{2}\.\d{2}\.\d{4})\s*-\s*(\d{2}\.\d{2}\.\d{4})", period)
                if match:
                    start_date = datetime.strptime(match.group(1), "%d.%m.%Y").date()
                    end_date = datetime.strptime(match.group(2), "%d.%m.%Y").date()

    # --- Identification ---
    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file, text=kontoname)
    
    if acc_meta:
        owner = acc_meta["owner"]
        bank = acc_meta["bank"]
        if not iban or len(iban) < 10:
             iban = acc_meta.get("iban")
        account_type = acc_meta["type"]
    else:
        account_type = _detect_account_type(kontoname)
        # Simplify owner name (e.g. "Girokonto Dennis Miri" -> "Dennis Miri")
        owner = kontoname.replace("Girokonto", "").replace("Extra-Konto", "").strip()
        
    formatted_account = format_account_name(owner, bank, iban, account_type)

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
                account=formatted_account,
            )
        )

    return ParsedStatement(
        account=formatted_account,
        bank=bank,
        iban=iban,
        start_date=start_date or (transactions[0].date if transactions else date.today()),
        end_date=end_date or (transactions[-1].date if transactions else date.today()),
        transactions=transactions,
    )


def parse_dkb_csv(filepath: str | Path) -> ParsedStatement:
    """Parse a DKB CSV export.

    Headers are at line 5. Date format: DD.MM.YY.
    """
    filepath = Path(filepath)
    source_file = filepath.name

    with open(filepath, encoding="utf-8") as fh:
        lines = fh.readlines()

    # --- Extract metadata ---
    bank = "DKB"
    iban = None
    start_date = None
    end_date = None
    account_type = "individual"
    owner = "Dennis" # Default fallback for DKB

    if len(lines) > 0:
        first_line = lines[0].strip().replace("\ufeff", "")
        # Format: "Girokonto";"DE56120300001035729720"
        parts = first_line.split(";")
        if len(parts) > 1:
            iban = parts[1].strip().strip('"')
            if "girokonto" in parts[0].lower():
                account_type = "individual"
            elif "tagesgeld" in parts[0].lower():
                account_type = "individual"

    for line in lines[:10]:
        if "Zeitraum:" in line:
            # "Zeitraum:";"01.01.2024 - 29.03.2026"
            parts = line.split(";")
            if len(parts) > 1:
                period = parts[1].strip().strip('"')
                match = re.search(r"(\d{2}\.\d{2}\.\d{4})\s*-\s*(\d{2}\.\d{2}\.\d{4})", period)
                if match:
                    start_date = datetime.strptime(match.group(1), "%d.%m.%Y").date()
                    end_date = datetime.strptime(match.group(2), "%d.%m.%Y").date()

    # --- Identification ---
    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file)
    
    if acc_meta:
        owner = acc_meta["owner"]
        bank = acc_meta["bank"]
        if not iban or len(iban) < 10:
             iban = acc_meta.get("iban")
        account_type = acc_meta["type"]
    
    formatted_account = format_account_name(owner, bank, iban, account_type)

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
                account=formatted_account,
            )
        )

    return ParsedStatement(
        account=formatted_account,
        bank=bank,
        iban=iban,
        start_date=start_date or (transactions[0].date if transactions else date.today()),
        end_date=end_date or (transactions[-1].date if transactions else date.today()),
        transactions=transactions,
    )


def parse_comdirect_csv(filepath: str | Path) -> ParsedStatement:
    """Parse a comdirect CSV export."""
    filepath = Path(filepath)
    source_file = filepath.name

    # Comdirect usually uses latin-1 or cp1252
    with open(filepath, encoding="latin-1") as fh:
        lines = fh.readlines()

    # --- Extract metadata ---
    bank = "comdirect"
    iban = None
    start_date = None
    end_date = None
    account_type = "individual"
    owner = "Dennis"

    for line in lines[:10]:
        if "Zeitraum:" in line:
            # "Umsätze Girokonto";"Zeitraum: 29.03.2024 - 29.03.2026";
            match = re.search(r"Zeitraum:\s*(\d{2}\.\d{2}\.\d{4})\s*-\s*(\d{2}\.\d{2}\.\d{4})", line)
            if match:
                start_date = datetime.strptime(match.group(1), "%d.%m.%Y").date()
                end_date = datetime.strptime(match.group(2), "%d.%m.%Y").date()

    # Comdirect IBAN often in filename: umsaetze_9777029424_...
    match = re.search(r"_(\d{10,})_", source_file)
    if match:
        iban = match.group(1)

    # --- Identification ---
    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file)
    
    if acc_meta:
        owner = acc_meta["owner"]
        bank = acc_meta["bank"]
        if not iban or len(iban) < 10:
             iban = acc_meta.get("iban")
        account_type = acc_meta["type"]

    formatted_account = format_account_name(owner, bank, iban, account_type)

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
                return default
            return val.strip().strip('"')

        buchung = get_val("Buchungstag")
        if not buchung or buchung == "offen":
            # Potentially extract IBAN from "offen" row if not found yet
            if buchung == "offen" and not iban:
                text = get_val("Buchungstext")
                if "IBAN: " in text:
                    iban = text.split("IBAN: ", 1)[1].split(" ", 1)[0].strip()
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
                account_type=account_type,
                source_file=source_file,
                account=formatted_account,
            )
        )

    # Re-format if iban was found later
    if not iban: # fallback to empty if still not found
         formatted_account = format_account_name(owner, bank, iban, account_type)
         for tx in transactions:
             tx.account = formatted_account

    return ParsedStatement(
        account=formatted_account,
        bank=bank,
        iban=iban,
        start_date=start_date or (transactions[0].date if transactions else date.today()),
        end_date=end_date or (transactions[-1].date if transactions else date.today()),
        transactions=transactions,
    )
