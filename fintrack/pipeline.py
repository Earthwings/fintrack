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
) -> ImportResult:
    """Run the full 5-phase pipeline on a single CSV file."""
    result = ImportResult()
    filepath = Path(filepath)

    # Phase 0: Prep context (Amazon history etc.)
    data_dir = filepath.parent
    amazon_history = parse_amazon_history(data_dir)

    # Phase 1: Ingestion
    if filepath.suffix.lower() == ".pdf":
        from fintrack.pdf_parser import parse_ing_pdf
        raw_txs: list[RawTransaction] = parse_ing_pdf(filepath)
    else:
        raw_txs: list[RawTransaction] = parse_ing_csv(filepath)

    new_txs: list[Transaction] = []
    for raw in raw_txs:
        # Check for duplicate
        exists = (
            session.query(Transaction)
            .filter_by(
                date=raw.date,
                recipient=raw.recipient,
                amount=raw.amount,
                account_type=raw.account_type,
            )
            .first()
        )

        if exists:
            result.skipped_duplicates += 1
            logger.debug("Duplicate skipped: %s %s %s", raw.date, raw.recipient, raw.amount)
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
        )
        session.add(tx)
        session.flush()  # get the id assigned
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

                category = llm_categorize(
                    tx.recipient,
                    tx.purpose,
                    tx.raw_purpose or "",
                    session,
                    model=model,
                    base_url=base_url,
                    amazon_context=amazon_context,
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
    return result
