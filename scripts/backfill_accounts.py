"""FinTrack – Back-fill account field for existing transactions."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fintrack.models import Statement, Transaction
from fintrack.parser import format_account_name, identify_account, load_accounts

# Database setup
engine = create_engine("sqlite:///fintrack.db")
Session = sessionmaker(bind=engine)
session = Session()

def backfill_accounts():
    accounts = load_accounts()
    print(f"Loaded {len(accounts)} accounts from accounts.yaml")

    # Re-process ALL transactions to ensure consistency
    txs = session.query(Transaction).all()
    print(f"Found {len(txs)} transactions to check.")
    
    updates = 0
    for tx in txs:
        source_file = tx.source_file or ""
        
        # Try to identify account
        acc_meta = identify_account(accounts, filename=source_file)
        
        new_account = "Unknown"
        if acc_meta:
            new_account = format_account_name(
                acc_meta["owner"], 
                acc_meta["bank"], 
                acc_meta.get("iban"), 
                acc_meta["type"]
            )
        
        if tx.account != new_account:
            tx.account = new_account
            updates += 1
            
        if (updates + 1) % 500 == 0:
            print(f"Checked {(updates + 1)} transactions, {updates} updated so far...")

    session.commit()
    print(f"Transaction back-fill complete. Updated {updates} transactions.")

def backfill_statements():
    """Update statement names as well."""
    accounts = load_accounts()
    statements = session.query(Statement).all()
    print(f"Found {len(statements)} statements to check.")
    
    updates = 0
    for st in statements:
        acc_meta = identify_account(accounts, iban=st.iban, filename=st.filename)
        
        if acc_meta:
            new_account = format_account_name(
                acc_meta["owner"], 
                acc_meta["bank"], 
                acc_meta.get("iban"), 
                acc_meta["type"]
            )
            if st.account != new_account:
                st.account = new_account
                updates += 1
    
    session.commit()
    print(f"Statement back-fill complete. Updated {updates} statements.")

if __name__ == "__main__":
    backfill_accounts()
    backfill_statements()
