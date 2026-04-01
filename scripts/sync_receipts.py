#!/usr/bin/env python3
import argparse
import logging
import sys
from pathlib import Path

# Add the project root to sys.path
sys.path.append(str(Path(__file__).parent.parent))

from fintrack.receipts.dm import sync_dm_receipts
from fintrack.receipts.lidl import sync_lidl_receipts

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("sync_receipts.log")
    ]
)
logger = logging.getLogger("receipt_sync")

def main():
    parser = argparse.ArgumentParser(description="Sync receipts from dm and Lidl Plus.")
    parser.add_argument(
        "--service", 
        choices=["dm", "lidl", "all"], 
        default="all", 
        help="Service to sync (default: all)"
    )
    parser.add_argument(
        "--headless", 
        action="store_true", 
        default=False, 
        help="Run dm sync in headless mode (no browser window)"
    )
    
    args = parser.parse_args()

    if args.service in ["dm", "all"]:
        logger.info("Starting dm receipt sync...")
        try:
            sync_dm_receipts(headless=args.headless)
        except Exception as e:
            logger.error(f"Failed to sync dm receipts: {e}")

    if args.service in ["lidl", "all"]:
        logger.info("Starting Lidl Plus receipt sync...")
        try:
            sync_lidl_receipts()
        except Exception as e:
            logger.error(f"Failed to sync Lidl receipts: {e}")

    logger.info("Universal Receipt Sync finished.")

if __name__ == "__main__":
    main()
