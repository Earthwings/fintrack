"""FinTrack – Amazon Order History parsing and matching."""

import csv
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)


@dataclass
class AmazonPayment:
    order_id: str
    items: str
    payment_date: date
    amount: float


def parse_amazon_history(data_dir: str | Path) -> List[AmazonPayment]:
    """Parse all amazon_order_history_*.csv files in the directory."""
    payments = []
    data_path = Path(data_dir)

    # regex for payment string: "Account: YYYY-MM-DD: €XX.XX; "
    payment_re = re.compile(r"(\d{4}-\d{2}-\d{2}): [€]?(\d+\.\d{2})")

    for csv_file in data_path.rglob("amazon_order_history*.csv"):
        logger.debug("Parsing Amazon history: %s", csv_file)
        try:
            with open(csv_file, encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    order_id = row.get("order id", "unknown")
                    items = row.get("items", "")

                    # Payments column can contain multiple payments separated by semicolon
                    payments_str = row.get("payments", "")
                    for p_match in payment_re.finditer(payments_str):
                        p_date_str, p_amount_str = p_match.groups()
                        try:
                            p_date = datetime.strptime(p_date_str, "%Y-%m-%d").date()
                            p_amount = float(p_amount_str)
                            payments.append(
                                AmazonPayment(
                                    order_id=order_id,
                                    items=items,
                                    payment_date=p_date,
                                    amount=p_amount,
                                )
                            )
                        except (ValueError, TypeError):
                            continue
        except Exception as e:
            logger.error("Failed to parse Amazon history %s: %s", csv_file, e)

    return payments


def get_amazon_context(
    history: List[AmazonPayment], tx_date: date, tx_amount: float, window_days: int = 3
) -> Optional[str]:
    """
    Find matching Amazon order items for a given bank transaction.
    Matches by amount (absolute match) and date (within window).
    """
    # Use absolute amount for matching as bank tx is negative but Amazon payment in CSV is positive
    # Cast to float because Numeric column might return Decimal
    abs_tx_amount = float(abs(tx_amount))

    best_match = None
    min_days_diff = window_days + 1

    for payment in history:
        # Amount must match exactly (Amazon usually doesn't round)
        if abs(payment.amount - abs_tx_amount) < 0.01:
            days_diff = abs((tx_date - payment.payment_date).days)
            if days_diff <= window_days:
                if days_diff < min_days_diff:
                    min_days_diff = days_diff
                    best_match = payment.items

    return best_match
