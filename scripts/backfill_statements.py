"""FinTrack – Back-fill statement records from existing transactions."""

from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker
from fintrack.models import Transaction, Statement
import os

# Database setup
engine = create_engine("sqlite:///fintrack.db")
Session = sessionmaker(bind=engine)
session = Session()

def backfill_statements():
    # Group transactions by source_file and account
    results = session.query(
        Transaction.source_file,
        Transaction.account,
        func.min(Transaction.date),
        func.max(Transaction.date)
    ).filter(Transaction.source_file != None).group_by(Transaction.source_file, Transaction.account).all()
    
    print(f"Found {len(results)} unique source file / account combinations.")
    
    backfilled_count = 0
    for filename, account, start_date, end_date in results:
        # Check if statement already exists
        exists = session.query(Statement).filter(Statement.filename == filename).first()
        if exists:
            continue
            
        print(f"Back-filling statement: {filename} ({account})")
        
        # Heuristics for bank/iban from filename if possible
        bank = None
        iban = None
        
        if "ING" in filename or "Girokonto" in filename or "Extra-Konto" in filename:
            bank = "ING"
        elif "DKB" in filename:
            bank = "DKB"
        elif "comdirect" in filename:
            bank = "comdirect"
            
        stmt = Statement(
            filename=filename,
            account=account,
            bank=bank,
            iban=iban,
            start_date=start_date,
            end_date=end_date
        )
        session.add(stmt)
        backfilled_count += 1

    session.commit()
    print(f"Back-fill complete. Created {backfilled_count} statement records.")

if __name__ == "__main__":
    backfill_statements()
