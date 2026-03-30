"""FinTrack – PDF statement parser for ING, DKB, and Comdirect.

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
    # Handle optional sign prefix like +404,00
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    return float(cleaned)


def _parse_date(value: str) -> date:
    return datetime.strptime(value.strip(), "%d.%m.%Y").date()


def _extract_fallback_date(filename: str) -> date:
    """Extract date from filename (DKB/Comdirect formats) if no transactions found."""
    # DKB format: ...per_DD.MM.YYYY.pdf or ...per_YYYY_MM_DD.pdf
    match = re.search(r"per_(\d{2}\.\d{2}\.\d{4})", filename)
    if match:
        return datetime.strptime(match.group(1), "%d.%m.%Y").date()
    
    match = re.search(r"per_(\d{4}_\d{2}_\d{2})", filename)
    if match:
        return datetime.strptime(match.group(1), "%Y_%m_%d").date()

    # Comdirect/ING format: YYYY-MM-DD_...
    match = re.search(r"(\d{4}-\d{2}-\d{2})", filename)
    if match:
        return datetime.strptime(match.group(1), "%Y-%m-%d").date()
        
    return date.today()


def _detect_ing_account_type(text: str) -> str:
    """Derive ING account_type from the PDF header text."""
    text_lower = text.lower()
    if "extra-konto" in text_lower:
        return "savings"
    if "scalable-konto" in text_lower or "smart-konto" in text_lower:
        return "smart"
    if "sparkonten" in text_lower or "jahres-kontoauszug" in text_lower:
        return "child"
    if "miri" in text_lower:
        return "joint"
    return "individual"


def parse_pdf(filepath: str | Path) -> ParsedStatement:
    """Unified entry point for PDF statements. Detects bank and routes to specific parser."""
    filepath = Path(filepath)
    try:
        text = subprocess.check_output(["pdftotext", "-layout", str(filepath), "-"], encoding="utf-8")
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to run pdftotext on {filepath}: {e}")
        return ParsedStatement(
            account="Unknown", bank="Unknown", iban=None, 
            start_date=date.today(), end_date=date.today(), transactions=[]
        )

    if "Deutsche Kreditbank AG" in text or "DKB" in text:
        return parse_dkb_pdf(text, filepath)
    elif "comdirect" in text.lower():
        return parse_comdirect_pdf(text, filepath)
    else:
        # Default to ING for legacy support
        return _parse_ing_pdf_text(text, filepath)


def _parse_ing_pdf_text(text: str, filepath: Path) -> ParsedStatement:
    """Specialized parser for ING PDF statements."""
    source_file = filepath.name
    lines = text.splitlines()
    header_section = "\n".join(lines[:30])
    
    bank = "ING"
    iban = None
    start_date = None
    end_date = None
    
    match = re.search(r"IBAN\s+([A-Z]{2}\d{2}\s*(?:\d{4}\s*){4}\d{2})", header_section)
    if match:
        iban = match.group(1).replace(" ", "")
        
    match = re.search(r"Datum\s+(\d{2}\.\d{2}\.\d{4})", header_section)
    if match:
        end_date = datetime.strptime(match.group(1), "%d.%m.%Y").date()

    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file, text=header_section)
    
    if acc_meta:
        owner = acc_meta["owner"]
        bank = acc_meta["bank"]
        iban = iban or acc_meta.get("iban")
        account_type = acc_meta["type"]
    else:
        account_type = _detect_ing_account_type(header_section)
        owner = "Dennis"
        if "Miri" in header_section: owner = "Miri"

    formatted_account = format_account_name(owner, bank, iban, account_type)

    transactions: list[RawTransaction] = []
    date_re = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{4})")
    amount_re = re.compile(r"\s+([-+]?\d{1,3}(?:\.\d{3})*,\d{2})\s*$")
    footer_keys = ["Saldo", "IBAN", "Seite", "Abschluss", "ING-DiBa AG"]
    
    current_tx_data: dict | None = None

    for line in lines:
        if not line.strip(): continue
        if any(k in line for k in footer_keys):
            if current_tx_data:
                transactions.append(_finalize_ing_tx(current_tx_data, account_type, source_file, formatted_account))
                current_tx_data = None
            continue

        date_match = date_re.search(line)
        if date_match:
            amount_match = amount_re.search(line)
            if amount_match:
                if current_tx_data:
                    transactions.append(_finalize_ing_tx(current_tx_data, account_type, source_file, formatted_account))
                current_tx_data = {
                    "date": _parse_date(date_match.group(1)),
                    "amount": _parse_german_amount(amount_match.group(1)),
                    "lines": [line[date_match.end():amount_match.start()].strip()]
                }
            elif current_tx_data:
                current_tx_data["lines"].append(line[date_match.end():].strip())
        elif current_tx_data:
            current_tx_data["lines"].append(line.strip())

    if current_tx_data:
        transactions.append(_finalize_ing_tx(current_tx_data, account_type, source_file, formatted_account))

    valid = [t for t in transactions if abs(t.amount) > 0]
    fallback = _extract_fallback_date(source_file)
    return ParsedStatement(
        account=formatted_account, bank=bank, iban=iban,
        start_date=min((t.date for t in valid), default=fallback),
        end_date=max((t.date for t in valid), default=end_date or fallback),
        transactions=valid
    )


def _finalize_ing_tx(tx_dict: dict, account_type: str, source_file: str, formatted_account: str) -> RawTransaction:
    full_text = " ".join(tx_dict["lines"]).strip()
    full_text = re.sub(r"\s+", " ", full_text)
    recipient = full_text[:120].strip()
    return RawTransaction(
        date=tx_dict["date"], recipient=recipient, purpose=full_text, 
        raw_purpose=full_text, amount=tx_dict["amount"], currency="EUR",
        account_type=account_type, source_file=source_file, account=formatted_account
    )


def parse_dkb_pdf(text: str, filepath: Path) -> ParsedStatement:
    """Specialized parser for DKB PDF statements."""
    source_file = filepath.name
    lines = text.splitlines()
    header_section = "\n".join(lines[:40])
    
    bank = "DKB"
    iban = None
    match = re.search(r"IBAN[:\s]+([A-Z]{2}\d{2}\s*(?:\d{4}\s*){4}\d{2})", header_section)
    if match:
        iban = match.group(1).replace(" ", "")
    else:
        # Try finding account number suffix if IBAN is missing
        match = re.search(r"(\d{10})", source_file)
        if match: iban = match.group(1)

    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file, text=header_section)
    owner, account_type = (acc_meta["owner"], acc_meta["type"]) if acc_meta else ("Dennis", "individual")
    formatted_account = format_account_name(owner, bank, iban, account_type)

    transactions: list[RawTransaction] = []
    # Pattern: Date (DD.MM.YYYY) followed by description and then amounts at the end
    # Note: DKB PDF layout has "Betrag Soll EUR" and "Betrag Haben EUR" columns
    date_re = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{4})")
    
    current_tx: dict | None = None
    
    for line in lines:
        if "Kontostand am" in line or "Gesamtumsatzsummen" in line:
            if current_tx:
                transactions.append(_finalize_dkb_tx(current_tx, account_type, source_file, formatted_account))
                current_tx = None
            continue

        date_match = date_re.search(line)
        if date_match:
            if current_tx:
                transactions.append(_finalize_dkb_tx(current_tx, account_type, source_file, formatted_account))
            
            tx_date = _parse_date(date_match.group(1))
            # Find amount. It's usually at the far right.
            # We look for a number with a comma.
            amounts = re.findall(r"([-+]?\d{1,3}(?:\.\d{3})*,\d{2})", line)
            amount = 0.0
            if amounts:
                # Last number on the line is usually the amount (Soll or Haben)
                # But we need to distinguish Soll (negative) from Haben (positive)
                # DKB layout: Date Erläuterung ... Soll Haben
                # We'll use position-based heuristic if possible, or just parse the last one.
                # In DKB Tagesgeld, Soll is the 2nd to last if Haben is empty, or vice versa.
                # Actually, pdftotext -layout usually puts them in consistent columns.
                last_amount_str = amounts[-1]
                amount = _parse_german_amount(last_amount_str)
                # If there are two amounts, the first is Soll (belastung), second is Haben (gutschrift)
                # But typically only one is present on a transaction line.
                # We check the line for "Soll" column position.
                soll_pos = line.find("   ", line.rfind(last_amount_str) - 30) # heuristic
                # For now, let's assume if it's a payment, it might be negative.
                # But in many DKB PDFs, Soll is explicitly marked.
                # Heuristic: if it's very far right, it's Haben.
                if line.rfind(last_amount_str) < 100: # Heuristic for Soll column
                    amount = -abs(amount)
                else:
                    amount = abs(amount)

            current_tx = {
                "date": tx_date,
                "amount": amount,
                "lines": [line[date_match.end():].strip()]
            }
        elif current_tx and line.strip():
            current_tx["lines"].append(line.strip())

    if current_tx:
        transactions.append(_finalize_dkb_tx(current_tx, account_type, source_file, formatted_account))

    valid = [t for t in transactions if abs(t.amount) > 0]
    fallback = _extract_fallback_date(source_file)
    return ParsedStatement(
        account=formatted_account, bank=bank, iban=iban,
        start_date=min((t.date for t in valid), default=fallback),
        end_date=max((t.date for t in valid), default=fallback),
        transactions=valid
    )


def _finalize_dkb_tx(tx_dict: dict, account_type: str, source_file: str, formatted_account: str) -> RawTransaction:
    # Clean up lines - remove amount strings from the right side
    clean_lines = []
    for L in tx_dict["lines"]:
        clean = re.sub(r"\s+[-+]?\d{1,3}(?:\.\d{3})*,\d{2}\s*$", "", L)
        if clean.strip(): clean_lines.append(clean.strip())
    
    full_text = " ".join(clean_lines).strip()
    full_text = re.sub(r"\s+", " ", full_text)
    
    return RawTransaction(
        date=tx_dict["date"], recipient=full_text[:120].strip(), purpose=full_text,
        raw_purpose=full_text, amount=tx_dict["amount"], currency="EUR",
        account_type=account_type, source_file=source_file, account=formatted_account
    )


def parse_comdirect_pdf(text: str, filepath: Path) -> ParsedStatement:
    """Specialized parser for Comdirect Finanzreport PDF."""
    source_file = filepath.name
    lines = text.splitlines()
    header_section = "\n".join(lines[:100])
    
    bank = "comdirect"
    iban = None
    # Look for IBAN in lines like "Girokonto DE59 2004 1144 0702 9424 00"
    match = re.search(r"IBAN[:\s]*([A-Z]{2}\d{2}\s*(?:\d{4}\s*){4}\d{2})", header_section)
    if match:
        iban = match.group(1).replace(" ", "")
    else:
        # Fallback to customer number or other patterns
        match = re.search(r"Kundennummer\s+(\d+\s\d+)", header_section)
        if match: iban = match.group(1).replace(" ", "")

    accounts = load_accounts()
    acc_meta = identify_account(accounts, iban=iban, filename=source_file, text=header_section)
    owner, account_type = (acc_meta["owner"], acc_meta["type"]) if acc_meta else ("Dennis", "individual")
    formatted_account = format_account_name(owner, bank, iban, account_type)

    transactions: list[RawTransaction] = []
    date_re = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{4})")
    
    current_tx: dict | None = None
    in_tx_section = False
    
    for line in lines:
        if "Buchungstag Vorgang" in line:
            in_tx_section = True
            continue
        if "Neuer Saldo" in line or "Finanzreport" in line and "Seite" in line:
            if current_tx:
                transactions.append(_finalize_comdirect_tx(current_tx, account_type, source_file, formatted_account))
                current_tx = None
            if "Neuer Saldo" in line: in_tx_section = False
            continue
            
        if not in_tx_section: continue
        
        date_match = date_re.search(line)
        if date_match:
            # Check if this line has an amount at the end
            # Comdirect layout: Ausgang is negative, Eingang is positive
            # Both are found at the end of the line
            amounts = re.findall(r"([-+]?\d{1,3}(?:\.\d{3})*,\d{2})", line)
            if amounts:
                if current_tx:
                    transactions.append(_finalize_comdirect_tx(current_tx, account_type, source_file, formatted_account))
                
                amount_str = amounts[-1]
                amount = _parse_german_amount(amount_str)
                
                current_tx = {
                    "date": _parse_date(date_match.group(1)),
                    "amount": amount,
                    "lines": [line[date_match.end():line.rfind(amount_str)].strip()]
                }
        elif current_tx and line.strip():
            # Filter out IBAN/BIC/Ref lines from the description if possible, or just keep them
            current_tx["lines"].append(line.strip())

    if current_tx:
        transactions.append(_finalize_comdirect_tx(current_tx, account_type, source_file, formatted_account))

    valid = [t for t in transactions if abs(t.amount) > 0]
    return ParsedStatement(
        account=formatted_account, bank=bank, iban=iban,
        start_date=min((t.date for t in valid), default=date.today()),
        end_date=max((t.date for t in valid), default=date.today()),
        transactions=valid
    )


def _finalize_comdirect_tx(tx_dict: dict, account_type: str, source_file: str, formatted_account: str) -> RawTransaction:
    full_text = " ".join(tx_dict["lines"]).strip()
    full_text = re.sub(r"\s+", " ", full_text)
    
    # Comdirect specific normalization: "Lastschrift / Belastung SALON LANDER..."
    # We want "SALON LANDER" as recipient
    recipient = full_text
    parts = re.split(r"\s{2,}", full_text)
    if len(parts) > 1:
        recipient = parts[0]
        # Skip generic categories if possible
        if any(x in recipient for x in ["Lastschrift", "Überweisung", "Übertrag"]):
            recipient = parts[1] if len(parts) > 1 else full_text
            
    return RawTransaction(
        date=tx_dict["date"], recipient=recipient[:120].strip(), purpose=full_text,
        raw_purpose=full_text, amount=tx_dict["amount"], currency="EUR",
        account_type=account_type, source_file=source_file, account=formatted_account
    )


def parse_ing_pdf(filepath: str | Path) -> ParsedStatement:
    """Legacy wrapper for ING PDF parsing."""
    return parse_pdf(filepath)
