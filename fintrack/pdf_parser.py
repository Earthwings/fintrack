"""FinTrack – ING PDF statement parser.

Uses `pdftotext -layout` to extract text and parse transaction blocks.
"""

from __future__ import annotations

import logging
import re
import subprocess
from datetime import date, datetime
from pathlib import Path

from fintrack.parser import (
    ParsedStatement, 
    RawTransaction, 
    format_account_name, 
    load_accounts, 
    identify_account
)

logger = logging.getLogger(__name__)


def _parse_german_amount(value: str) -> float:
    """Convert German-locale number string to float. '-1.234,56' → -1234.56"""
    cleaned = value.strip().replace(".", "").replace(",", ".")
    return float(cleaned)


def _parse_date(value: str) -> date:
    return datetime.strptime(value.strip(), "%d.%m.%Y").date()


def _detect_account_type(text: str) -> str:
    """Derive account_type from the PDF header text."""
    text_lower = text.lower()
    if "extra-konto" in text_lower:
        return "savings"
    if "scalable-konto" in text_lower or "smart-konto" in text_lower:
        return "smart"
    if "sparkonten" in text_lower or "jahres-kontoauszug" in text_lower:
        return "child"
    
    # Joint account usually has both names or specifically "Girokonto Dennis Miri"
    if "miri" in text_lower:
        return "joint"
    return "individual"


def parse_ing_pdf(filepath: str | Path) -> ParsedStatement:
    """Parse an ING PDF statement and return normalized transactions."""
    filepath = Path(filepath)
    source_file = filepath.name

    try:
        text = subprocess.check_output(["pdftotext", "-layout", str(filepath), "-"], encoding="utf-8")
    except subprocess.CalledProcessError as e:
        # Some PDFs might be encrypted or corrupted
        logger.error(f"Failed to run pdftotext on {filepath}: {e}")
        return ParsedStatement(
            account="Unknown", bank="ING", iban=None, 
            start_date=date.today(), end_date=date.today(), transactions=[]
        )

    lines = text.splitlines()

    # --- Extract metadata ---
    header_section = "\n".join(lines[:30])
    
    bank = "ING"
    iban = None
    start_date = None
    end_date = None
    
    # Extract IBAN
    match = re.search(r"IBAN\s+([A-Z]{2}\d{2}\s*(?:\d{4}\s*){4}\d{2})", header_section)
    if match:
        iban = match.group(1).replace(" ", "")
        
    # Extract End Date from "Datum  DD.MM.YYYY" or "Stichtag"
    match = re.search(r"Datum\s+(\d{2}\.\d{2}\.\d{4})", header_section)
    if match:
        end_date = datetime.strptime(match.group(1), "%d.%m.%Y").date()

    # --- Identification ---
    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file, text=header_section)
    
    if acc_meta:
        owner = acc_meta["owner"]
        bank = acc_meta["bank"]
        if not iban or len(iban) < 10:
             iban = acc_meta.get("iban")
        account_type = acc_meta["type"]
    else:
        # Fallback to heuristics
        account_type = _detect_account_type(header_section)
        
        if account_type == "smart":
            logger.info(f"Ignoring Smart/Scalable account statement: {source_file}")
            return ParsedStatement(
                account="Scalable Smart", bank="ING", iban=None, 
                start_date=date.today(), end_date=date.today(), transactions=[]
            )

        # Owner name inference - look for "Girokonto [Name]" or "Extra-Konto [Name]"
        owner = "Unknown"
        if "Girokonto" in header_section:
            match = re.search(r"Girokonto\s+([A-Za-z\s]+)", header_section)
            if match:
                owner = match.group(1).split("\n")[0].strip()
        elif "Extra-Konto" in header_section:
            match = re.search(r"Extra-Konto\s+([A-Za-z\s]+)", header_section)
            if match:
                owner = match.group(1).split("\n")[0].strip()
        
        # Clean owner name from common keywords
        owner = owner.replace("Girokonto", "").replace("Extra-Konto", "").strip()
        # Fallback to filename owner if "Unknown"
        if owner == "Unknown" or not owner:
            if "Mattis" in source_file: owner = "Mattis"
            elif "Lucas" in source_file: owner = "Lucas"
            elif "Miri" in source_file: owner = "Miri"
            else: owner = "Dennis"

    formatted_account = format_account_name(owner, bank, iban, account_type)

    transactions: list[RawTransaction] = []
    
    # regex for date at start of line
    date_re = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{4})")
    # regex for amount at end of line (at least 20 spaces after text normally due to -layout)
    amount_re = re.compile(r"\s+([-+]?\d{1,3}(?:\.\d{3})*,\d{2})\s*$")

    footer_keys = ["Saldo", "IBAN", "Seite", "Abschluss", "ING-DiBa AG", "Theodor-Heuss", "AG Frankfurt", "Internet: www.ing.de"]
    current_tx_data: dict | None = None

    for line in lines:
        line_content = line.strip()
        if not line_content:
            continue

        # Check for footer/saldo lines early
        if any(k in line for k in footer_keys):
            if current_tx_data:
                transactions.append(_finalize_tx(current_tx_data, account_type, source_file, formatted_account))
                current_tx_data = None
            continue

        # Check for start of a new transaction
        date_match = date_re.search(line)
        if date_match:
            amount_match = amount_re.search(line)
            
            if amount_match:
                # Save previous transaction if exists
                if current_tx_data:
                    transactions.append(_finalize_tx(current_tx_data, account_type, source_file, formatted_account))

                tx_date_str = date_match.group(1)
                amount_str = amount_match.group(1)
                
                # Extract text between date and amount
                start_pos = date_match.end()
                end_pos = amount_match.start()
                middle_text = line[start_pos:end_pos].strip()

                current_tx_data = {
                    "date": _parse_date(tx_date_str),
                    "amount": _parse_german_amount(amount_str),
                    "lines": [middle_text] if middle_text else []
                }
            else:
                # Line starts with date but has no amount. 
                # This belongs to the current transaction.
                if current_tx_data:
                    # Strip the date from the line as it's repetitive
                    remaining = line[date_match.end():].strip()
                    if remaining:
                        current_tx_data["lines"].append(remaining)
        elif current_tx_data:
            # Append line to purpose/recipient
            current_tx_data["lines"].append(line_content)

    # Final wrap up
    if current_tx_data:
        transactions.append(_finalize_tx(current_tx_data, account_type, source_file, formatted_account))

    # Final filter: ensure we have something meaningful
    valid_transactions = [t for t in transactions if abs(t.amount) > 0]
    
    # If no start date found, use first tx date
    if not start_date and valid_transactions:
        # PDF transactions are usually ordered, but let's be safe
        start_date = min(t.date for t in valid_transactions)
    if not end_date and valid_transactions:
        end_date = max(t.date for t in valid_transactions)

    return ParsedStatement(
        account=formatted_account,
        bank=bank,
        iban=iban,
        start_date=start_date or date.today(),
        end_date=end_date or date.today(),
        transactions=valid_transactions
    )


def _finalize_tx(tx_dict: dict, account_type: str, source_file: str, formatted_account: str) -> RawTransaction:
    """Combined line list into recipient and purpose."""
    lines = [L.strip() for L in tx_dict["lines"] if L.strip()]
    full_text = " ".join(lines).strip()
    
    # Normalization: replace multi-spaces with single spaces
    full_text = re.sub(r"\s+", " ", full_text)
    
    types = ["Lastschrift", "Dauerauftrag", "Gutschrift", "Echtzeitüberweisung", "Ueberweisung", "Entgelt"]
    
    recipient = "Unknown"
    
    # Try to find recipient
    for t in types:
        if full_text.startswith(t):
            remaining = full_text[len(t):].strip()
            # In the PDF, there's often a clear separation between recipient and purpose
            # But it's not always consistent. We take the first block.
            parts = remaining.split("  ")  # Looking for gap in -layout
            if not parts or not parts[0].strip():
                recipient = remaining
            else:
                recipient = parts[0].strip()
            break
    else:
        # Fallback
        recipient = full_text

    # Final limit for recipient to avoid capturing footer if marker missed
    if len(recipient) > 120:
        recipient = recipient[:120].strip()

    return RawTransaction(
        date=tx_dict["date"],
        recipient=recipient,
        purpose=full_text,
        raw_purpose=full_text,
        amount=tx_dict["amount"],
        currency="EUR",
        account_type=account_type,
        source_file=source_file,
        account=formatted_account
    )
