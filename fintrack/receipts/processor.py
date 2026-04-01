import logging
import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

@dataclass
class ParsedReceiptItem:
    name: str
    quantity: float
    unit_price: float
    total_price: float
    unit: Optional[str] = None
    normalized_price: Optional[float] = None

@dataclass
class ParsedReceipt:
    date: date
    total_amount: float
    retailer: str
    items: List[ParsedReceiptItem]
    payment_method: Optional[str] = None
    source_file: str = ""

def parse_dm_receipt(filepath: str | Path) -> Optional[ParsedReceipt]:
    """Parse a dm-drogerie markt PDF receipt."""
    filepath = Path(filepath)
    try:
        text = subprocess.check_output(["pdftotext", "-layout", str(filepath), "-"], encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to run pdftotext on {filepath}: {e}")
        return None

    lines = text.splitlines()
    
    receipt_date = None
    total_amount = 0.0
    payment_method = None
    items = []

    # 1. Extract Date (usually at the top: DD.MM.YYYY HH:MM)
    date_match = re.search(r"(\d{2}\.\d{2}\.\d{4})", text)
    if date_match:
        receipt_date = datetime.strptime(date_match.group(1), "%d.%m.%Y").date()
    else:
        # Fallback from filename if possible
        fn_match = re.search(r"(\d{4}-\d{2}-\d{2})", filepath.name)
        if fn_match:
            receipt_date = datetime.strptime(fn_match.group(1), "%Y-%m-%d").date()

    # 2. Extract Total
    sum_match = re.search(r"SUMME EUR\s+([-+]?\d+,\d{2})", text)
    if sum_match:
        total_amount = float(sum_match.group(1).replace(",", "."))

    # 3. Payment Method
    if "VISA" in text:
        payment_method = "Visa"
    elif "Girocard" in text or "EC-Karte" in text:
        payment_method = "Girocard"

    # 4. Extract Items
    # dm items usually follow a pattern: 
    # [Nx Price] Name [Total] [TaxGroup]
    # We look for lines that end with a tax group (1 or 2) or have a price pattern.
    
    in_items_section = False
    for line in lines:
        line = line.strip()
        if not line: continue
        
        # Detect start of items (usually after the date/time header)
        if re.search(r"\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}", line):
            in_items_section = True
            continue
            
        if "Zwischensumme" in line or "SUMME EUR" in line:
            in_items_section = False
            break
            
        if not in_items_section: continue

        # Complex line: 2x 5,55 babylove Windeln Gr.5+  11,10  1
        # Simple line: Kodak Artikel Sofort  0,55  1
        
        # Regex for identifying item lines:
        # Matches: [Qty x Price] Name Total [Tax]
        # Or: Name Price [Tax]
        
        # Pattern 1: Qty x UnitPrice Name Total [TaxGroup]
        m1 = re.search(r"^(\d+)x\s+(\d+,\d{2})\s+(.+?)\s+(\d+,\d{2})\s+(\d)$", line)
        if m1:
            qty = float(m1.group(1))
            u_price = float(m1.group(2).replace(",", "."))
            name = m1.group(3).strip()
            t_price = float(m1.group(4).replace(",", "."))
            items.append(_create_item(name, qty, u_price, t_price))
            continue

        # Pattern 2: Name UnitPrice [TaxGroup] (Quantity 1 implied)
        m2 = re.search(r"^(.+?)\s+(\d+,\d{2})\s+(\d)$", line)
        if m2:
            name = m2.group(1).strip()
            u_price = float(m2.group(2).replace(",", "."))
            items.append(_create_item(name, 1.0, u_price, u_price))
            continue
            
        # Pattern 3: Discount
        m3 = re.search(r"Coupon\s+(.+?)\s+(-\d+,\d{2})", line)
        if m3:
            name = f"Coupon: {m3.group(1).strip()}"
            val = float(m3.group(2).replace(",", "."))
            items.append(ParsedReceiptItem(name=name, quantity=1.0, unit_price=val, total_price=val))
            continue

    return ParsedReceipt(
        date=receipt_date or date.today(),
        total_amount=total_amount,
        retailer="dm",
        items=items,
        payment_method=payment_method,
        source_file=filepath.name
    )

def _create_item(name: str, qty: float, unit_price: float, total_price: float) -> ParsedReceiptItem:
    """Create a ParsedReceiptItem with normalization."""
    # Normalization logic
    unit = None
    norm_price = None
    
    # 1. Fix truncated names (e.g. "Müsli 50" maybe meant "500g")
    # This is a bit pragmatic: if it ends in " 50", assume it's " 500g"
    if name.endswith(" 50"):
        name = name + "0g"
    # Also fix common truncation " Bircher Mü " -> " Bircher Müsli "
    if "Bircher Mü" in name and "Bircher Müsli" not in name:
        name = name.replace("Bircher Mü", "Bircher Müsli")

    # Extract weight/size from name if possible
    # e.g. "Bircher Müsli 500g" -> 500, g
    size_match = re.search(r"(\d+)\s*(g|ml|kg|l|St)", name, re.IGNORECASE)
    if size_match:
        val = float(size_match.group(1))
        unit = size_match.group(2).lower()
        if unit == "kg":
            val *= 1000
            unit = "g"
        elif unit == "l":
            val *= 1000
            unit = "ml"
            
        if val > 0:
            # Normalize to 100g or 100ml or 1 piece
            if unit in ["g", "ml"]:
                norm_price = (unit_price / val) * 100
            else:
                norm_price = unit_price # or unit_price / val if val > 1
                
    return ParsedReceiptItem(
        name=name.strip(),
        quantity=qty,
        unit_price=unit_price,
        total_price=total_price,
        unit=unit,
        normalized_price=norm_price
    )

def parse_lidl_json(filepath: str | Path) -> Optional[ParsedReceipt]:
    """Parse a Lidl Plus JSON ticket."""
    import json
    filepath = Path(filepath)
    try:
        with open(filepath, "r") as f:
            data = json.load(f)
    except Exception as e:
        logger.error(f"Failed to read Lidl JSON {filepath}: {e}")
        return None

    def _to_f(val) -> float:
        if isinstance(val, (int, float)): return float(val)
        if not val: return 0.0
        try:
            return float(str(val).replace(",", ".").replace("€", "").strip())
        except:
            return 0.0

    items = []
    for item in data.get("itemsLine", []):
        name = item.get("name", "Unknown")
        qty = _to_f(item.get("quantity", 1))
        # unit price or total price from various possible keys
        u_price = _to_f(item.get("currentUnitPrice", 0))
        t_price = _to_f(item.get("originalAmount", 0))
        
        # Discounts
        total_discount = 0.0
        for d in item.get("discounts", []):
            total_discount += _to_f(d.get("amount", 0))
            
        if t_price == 0 and u_price > 0:
            t_price = u_price * qty
            
        # Apply discounts to total price
        t_price -= total_discount
            
        items.append(_create_item(name, qty, u_price, t_price))

    # Date handling
    ds = data.get("date", "")
    try:
        # v3 date is often "2025-02-25T15:37:40"
        if "T" in ds:
            receipt_date = datetime.fromisoformat(ds.split(".")[0].replace("Z", "")).date()
        else:
            receipt_date = date.today()
    except:
        receipt_date = date.today()

    store_name = "Lidl"
    if "store" in data and "name" in data["store"]:
        store_name = f"Lidl {data['store']['name']}"

    return ParsedReceipt(
        date=receipt_date,
        total_amount=_to_f(data.get("totalAmount", 0)),
        retailer=store_name,
        items=items,
        source_file=filepath.name
    )

def match_receipt_to_tx(receipts_dir: Path, tx_date: date, tx_amount: float, recipient: str, purpose: str) -> Optional[ParsedReceipt]:
    """
    Find a matching receipt PDF in the receipts directory for a given transaction.
    """
    from datetime import timedelta
    
    # Only for dm-related transactions (Lidl will follow later)
    recipient_lower = recipient.lower()
    purpose_lower = (purpose or "").lower()
    if not any(k in recipient_lower or k in purpose_lower for k in ["dm-", "dm ", "drogerie"]):
        return None
        
    # Search window: [tx_date - 7 days, tx_date] since tx_date is the booking date (later than purchase)
    d_end = tx_date
    d_start = tx_date - timedelta(days=7)
    
    # Load all candidates from the directory
    # Optimized: only check files from the same year/month as tx_date ± buffer
    dm_dir = receipts_dir / "dm"
    if not dm_dir.exists():
        return None
        
    for pdf in dm_dir.glob("*.pdf"):
        # Quick check for date in filename (format: YYYY-MM-DD_...)
        fn_match = re.search(r"(\d{4}-\d{2}-\d{2})", pdf.name)
        if fn_match:
            r_date = datetime.strptime(fn_match.group(1), "%Y-%m-%d").date()
            if not (d_start <= r_date <= d_end):
                continue
        
        parsed = parse_dm_receipt(pdf)
        if not parsed: continue
        
        if abs(parsed.total_amount - abs(tx_amount)) < 0.01:
            if d_start <= parsed.date <= d_end:
                # Tie-breaker logic (day in purpose)
                day_str = parsed.date.strftime("%d.%m")
                if day_str in (purpose or ""):
                    return parsed
                # If window is small enough, it's likely a match
                return parsed
                
    return None
