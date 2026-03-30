"""FinTrack – Back-fill account field for existing transactions."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fintrack.models import Transaction
from fintrack.parser import format_account_name

# Database setup
engine = create_engine("sqlite:///fintrack.db")
Session = sessionmaker(bind=engine)
session = Session()

# Define mappings based on source_file patterns
MAPPINGS = {
    "5407795620": ("Dennis", "ING", "5407795620", "individual"),
    "5420361300": ("Dennis", "ING", "5420361300", "savings"),
    "5435609262": ("Gemeinsam", "ING", "5435609262", "joint"),
    "5585999049": ("Lucas", "ING", "5585999049", "savings"),
    "5596094399": ("Mattis", "ING", "5596094399", "savings"),
    "5582179680": ("Miri", "ING", "5582179680", "savings"),
    "DE56120300001035729720": ("Dennis", "DKB", "DE56120300001035729720", "individual"),
    "DE33120300001022078354": ("Dennis", "DKB", "DE33120300001022078354", "individual"),
    "9777029424": ("Dennis", "comdirect", "9777029424", "individual"),
}

def backfill():
    txs = session.query(Transaction).filter(Transaction.account == None).all()
    print(f"Found {len(txs)} transactions without account.")
    
    updates = 0
    for tx in txs:
        source = tx.source_file or ""
        found = False
        for pattern, (owner, bank, iban, acc_type) in MAPPINGS.items():
            if pattern in source:
                tx.account = format_account_name(owner, bank, iban, acc_type)
                found = True
                break
        
        if not found:
            # Fallback heuristics
            if "girokonto" in source.lower() and "dennis" in source.lower():
                 tx.account = format_account_name("Dennis", "ING", None, "individual")
            elif "extra-konto" in source.lower() and "dennis" in source.lower():
                 tx.account = format_account_name("Dennis", "ING", None, "savings")
            else:
                 tx.account = "Unknown"
        
        updates += 1
        if updates % 100 == 0:
            print(f"Processed {updates} transactions...")

    session.commit()
    print(f"Back-fill complete. Updated {updates} transactions.")

if __name__ == "__main__":
    backfill()
