import sys
from pathlib import Path
from datetime import date, timedelta
from fintrack.db import get_session, init_db
from fintrack.models import Transaction, Receipt, ReceiptItem
from fintrack.receipts.processor import parse_edeka_receipt

def test_matching():
    sample_file = Path("data/receipts/edeka/Kassenbon_2026-04-02_08.52.pdf")
    if not sample_file.exists():
        import pytest
        pytest.skip(f"Skipping test because {sample_file} does not exist")

    init_db("test_fintrack.db")
    session = get_session()
    
    # 1. Create a matching transaction
    # Receipt date is 2026-04-02, Amount 16.71
    tx = Transaction(
        date=date(2026, 4, 3), # Booking date is usually day after
        recipient="CAP MARKT MALMSHEIM",
        purpose="Kartenzahlung",
        amount=-16.71,
        currency="EUR",
        account_type="joint",
        source_file="test.csv",
        status="needs_review"
    )
    session.add(tx)
    session.commit()
    
    # 2. Parse sample receipt
    sample_file = Path("data/receipts/edeka/Kassenbon_2026-04-02_08.52.pdf")
    parsed = parse_edeka_receipt(sample_file)
    
    # 3. Use matching logic (adapted from app.py)
    d_start = parsed.date
    d_end = parsed.date + timedelta(days=7)
    keywords = [parsed.retailer.lower()]
    if parsed.retailer == "Cap":
         keywords.append("malmsheim")

    tx_match = session.query(Transaction).filter(
        Transaction.date >= d_start,
        Transaction.date <= d_end,
        abs(Transaction.amount) == abs(parsed.total_amount)
    ).first()
    
    if tx_match and any(k in tx_match.recipient.lower() for k in keywords):
        print(f"Match found! TX: {tx_match.recipient} on {tx_match.date}")
        
        # Link receipt
        receipt_record = Receipt(
                transaction_id=tx_match.id,
                date=parsed.date,
                total_amount=parsed.total_amount,
                retailer=parsed.retailer,
                source_file=sample_file.name,
                payment_method=parsed.payment_method
            )
        session.add(receipt_record)
        session.commit()
        print("Receipt linked successfully.")
    else:
        print("Match failed.")
    
    # Cleanup
    session.close()
    if Path("test_fintrack.db").exists():
        Path("test_fintrack.db").unlink()

if __name__ == "__main__":
    test_matching()
