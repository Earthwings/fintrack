"""FinTrack – import pipeline (Phases 1–5)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from fintrack.amazon import get_amazon_context, parse_amazon_history
from fintrack.anomaly import detect_anomaly
from fintrack.llm import llm_categorize
from fintrack.models import Transaction
from fintrack.parser import RawTransaction, parse_ing_csv
from fintrack.rules import Rule, apply_rules

logger = logging.getLogger(__name__)


@dataclass
class ImportResult:
    imported: int = 0
    skipped_duplicates: int = 0
    auto_categorized: int = 0
    llm_categorized: int = 0
    needs_review: int = 0
    anomalies: int = 0


def run_import(
    filepath: str | Path,
    session: Session,
    rules: list[Rule],
    model: str = "llama3.2:3b",
    base_url: str = "http://localhost:11434",
    anomaly_threshold: float = 200.0,
    skip_llm: bool = False,
) -> tuple[ImportResult, list[int]]:
    """Run the full 5-phase pipeline on a single statement file."""
    result = ImportResult()
    filepath = Path(filepath)

    from fintrack.models import Statement

    # Phase 0: Prep context (Amazon history etc.)
    data_dir = filepath.parent
    amazon_history = parse_amazon_history(data_dir)

    # Phase 1: Ingestion
    statement_data = None
    if filepath.suffix.lower() == ".pdf":
        from fintrack.pdf_parser import parse_pdf
        statement_data = parse_pdf(filepath)
    else:
        from fintrack.parser import parse_dkb_csv, parse_ing_csv, parse_comdirect_csv

        try:
            with open(filepath, encoding="latin-1", errors="ignore") as f:
                first_lines = "".join([f.readline() for _ in range(5)]).lower()
                if "umsätze girokonto" in first_lines or "umsaetze girokonto" in first_lines:
                    statement_data = parse_comdirect_csv(filepath)
                elif "girokonto" in first_lines or "tagesgeld" in first_lines:
                    statement_data = parse_dkb_csv(filepath)
                else:
                    statement_data = parse_ing_csv(filepath)
        except Exception as e:
            logger.error(f"Failed to detect/parse CSV {filepath}: {e}")
            statement_data = parse_ing_csv(filepath)

    if not statement_data:
        logger.warning(f"No transactions found in {filepath}")
        return result

    # Persist statement metadata
    stmt_record = Statement(
        filename=filepath.name,
        account=statement_data.account,
        bank=statement_data.bank,
        iban=statement_data.iban,
        start_date=statement_data.start_date,
        end_date=statement_data.end_date,
    )
    session.add(stmt_record)
    session.flush()

    new_txs: list[Transaction] = []
    for raw in statement_data.transactions:
        # Heuristic duplicate check
        candidates = (
            session.query(Transaction)
            .filter_by(
                date=raw.date,
                amount=raw.amount,
            )
            .all()
        )

        is_dup = False
        for cand in candidates:
            # Check for exact matches first
            if cand.recipient == raw.recipient and cand.account == raw.account:
                is_dup = True
                break

            # Heuristic matches
            r1 = raw.recipient.lower()
            r2 = cand.recipient.lower()
            p1 = raw.purpose.lower()
            p2 = cand.purpose.lower()
            
            if (r1 in r2 or r2 in r1) and (p1 in p2 or p2 in p1):
                is_dup = True
                break

        if is_dup:
            result.skipped_duplicates += 1
            continue

        tx = Transaction(
            date=raw.date,
            recipient=raw.recipient,
            purpose=raw.purpose,
            raw_purpose=raw.raw_purpose,
            amount=raw.amount,
            currency=raw.currency,
            account_type=raw.account_type,
            source_file=raw.source_file,
            account=raw.account,
        )
        session.add(tx)
        session.flush()

        # Phase 1.5: Receipt Matching (Auto-associate receipts with the new transaction)
        from fintrack.receipts.processor import match_receipt_to_tx
        from fintrack.models import Receipt, ReceiptItem
        
        # Look for receipts in 'data/receipts' relative to the project root
        # We assume 'data/receipts' exists if syncing is enabled
        receipts_path = Path("data/receipts")
        if receipts_path.exists():
            parsed = match_receipt_to_tx(receipts_path, tx.date, float(tx.amount), tx.recipient, tx.purpose)
            if parsed:
                receipt = Receipt(
                    transaction_id=tx.id,
                    date=parsed.date,
                    total_amount=parsed.total_amount,
                    retailer=parsed.retailer,
                    source_file=parsed.source_file,
                    payment_method=parsed.payment_method
                )
                session.add(receipt)
                session.flush()

                item_names = []
                for pi in parsed.items:
                    item = ReceiptItem(
                        receipt_id=receipt.id,
                        name=pi.name,
                        quantity=pi.quantity,
                        unit_price=pi.unit_price,
                        total_price=pi.total_price,
                        unit=pi.unit,
                        normalized_price=pi.normalized_price
                    )
                    session.add(item)
                    item_names.append(pi.name)
                
                # Enrich context for search
                if item_names:
                    tx.context = ", ".join(item_names)

        new_txs.append(tx)
        result.imported += 1

    # Phase 2: Deterministic rules
    for tx in new_txs:
        match = apply_rules(tx.recipient, tx.purpose, rules)
        if match:
            tx.category, tx.sub_label = match
            tx.status = "auto_categorized"
            result.auto_categorized += 1

    # Phase 3: LLM for remaining
    if skip_llm:
        session.commit()
        return result, [tx.id for tx in new_txs]

    unmatched = [tx for tx in new_txs if tx.status != "auto_categorized"]
    if unmatched and not skip_llm:
        from rich.progress import (
            BarColumn,
            Progress,
            SpinnerColumn,
            TextColumn,
            TimeRemainingColumn,
        )

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            TimeRemainingColumn(),
            console=None,
        ) as progress:
            task_llm = progress.add_task("[cyan]KI Kategorisierung", total=len(unmatched))
            for tx in unmatched:
                amazon_context = None
                recipient_lower = tx.recipient.lower()
                if "amazon" in recipient_lower or "amzn" in recipient_lower:
                    amazon_context = get_amazon_context(amazon_history, tx.date, tx.amount)
                    tx.context = amazon_context

                from fintrack.categories import get_restricted_categories

                allowed_cats = get_restricted_categories(tx.recipient)

                category = llm_categorize(
                    tx.recipient,
                    tx.purpose,
                    tx.raw_purpose or "",
                    session,
                    model=model,
                    base_url=base_url,
                    amazon_context=amazon_context,
                    allowed_categories=allowed_cats,
                )
                if category:
                    tx.category = category
                    tx.status = "llm_categorized"
                    result.llm_categorized += 1
                else:
                    tx.category = None
                    tx.status = "needs_review"
                    result.needs_review += 1
                progress.advance(task_llm)

    # Phase 4: Anomaly detection (all new txs with a category)
    valid_txs = [tx for tx in new_txs if tx.category is not None]
    if valid_txs and not skip_llm:
        from rich.progress import (
            BarColumn,
            Progress,
            SpinnerColumn,
            TextColumn,
            TimeRemainingColumn,
        )

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            TimeRemainingColumn(),
            console=None,
        ) as progress:
            task_anom = progress.add_task("[yellow]Anomalie-Erkennung", total=len(valid_txs))
            for tx in valid_txs:
                is_anomaly, reason = detect_anomaly(
                    tx,
                    session,
                    threshold_eur=anomaly_threshold,
                    model=model,
                    base_url=base_url,
                )
                if is_anomaly:
                    tx.is_anomaly = True
                    tx.anomaly_reason = reason
                    result.anomalies += 1
                    if tx.status == "auto_categorized":
                        # Flag for review even if deterministically categorized
                        tx.status = "needs_review"
                progress.advance(task_anom)

    # Phase 5: Persist
    session.commit()
    logger.info(
        "Import done: %d imported, %d duplicates, %d auto, %d llm, %d review, %d anomalies",
        result.imported,
        result.skipped_duplicates,
        result.auto_categorized,
        result.llm_categorized,
        result.needs_review,
        result.anomalies,
    )
    return result, [tx.id for tx in new_txs]


def process_ai_pipeline(
    tx_ids: list[int],
    model: str = "llama3.2:3b",
    base_url: str = "http://localhost:11434",
    anomaly_threshold: float = 200.0,
):
    """Refined Phase 3 & 4: Run AI and anomaly detection in background."""
    if not tx_ids:
        return

    from fintrack.db import get_session
    from fintrack.models import Transaction
    from fintrack.amazon import get_amazon_context, parse_amazon_history
    from fintrack.anomaly import detect_anomaly
    from fintrack.llm import llm_categorize

    session = get_session()
    txs = session.query(Transaction).filter(Transaction.id.in_(tx_ids)).all()
    if not txs:
        session.close()
        return

    # Prep Amazon context from general data folder
    # We assume 'data' is relative to app root
    amazon_history = parse_amazon_history(Path("data"))

    # Select transactions that weren't categorized by rules
    unmatched = [tx for tx in txs if tx.status not in ["auto_categorized", "manual_correction"]]

    if unmatched:
        for tx in unmatched:
            amazon_context = None
            recipient_lower = tx.recipient.lower()
            if "amazon" in recipient_lower or "amzn" in recipient_lower:
                amazon_context = get_amazon_context(amazon_history, tx.date, tx.amount)
                tx.context = amazon_context

            from fintrack.categories import get_restricted_categories
            allowed_cats = get_restricted_categories(tx.recipient)

            try:
                category = llm_categorize(
                    tx.recipient,
                    tx.purpose,
                    tx.raw_purpose or "",
                    session,
                    model=model,
                    base_url=base_url,
                    amazon_context=amazon_context,
                    allowed_categories=allowed_cats,
                )
                if category:
                    tx.category = category
                    tx.status = "llm_categorized"
                else:
                    tx.status = "needs_review"
            except Exception as e:
                logger.error(f"Background AI categorisation failed for TX {tx.id}: {e}")
                tx.status = "needs_review"

    # Phase 4 (Anomaly detection) for ALL newly imported txs that have a category
    # (even auto_categorized might be anomalies)
    txs_with_cat = [tx for tx in txs if tx.category is not None]
    for tx in txs_with_cat:
        try:
            is_anomaly, reason = detect_anomaly(
                tx,
                session,
                threshold_eur=anomaly_threshold,
                model=model,
                base_url=base_url,
            )
            if is_anomaly:
                tx.is_anomaly = True
                tx.anomaly_reason = reason
                if tx.status == "auto_categorized":
                    tx.status = "needs_review"
        except Exception as e:
            logger.error(f"Background anomaly detection failed for TX {tx.id}: {e}")

    session.commit()
    session.close()
    logger.info("Background AI processing done for %d transactions.", len(tx_ids))
