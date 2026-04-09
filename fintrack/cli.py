"""FinTrack – CLI interface (Typer)."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from fintrack.categories import CATEGORIES, SUB_LABELS
from fintrack.db import get_session, init_db
from fintrack.models import Transaction
from fintrack.pipeline import run_import
from fintrack.rules import apply_rules, load_rules
from sqlalchemy import func, or_

app = typer.Typer(help="FinTrack – local AI finance tracker")
receipts_app = typer.Typer(help="Manage digital receipts (dm, Lidl)")
app.add_typer(receipts_app, name="receipts")
console = Console()

logging.basicConfig(level=logging.WARNING)


def _load_config(config_path: str = "config.yaml") -> dict:
    try:
        import yaml

        with open(config_path, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except FileNotFoundError:
        return {}


def _setup(config_path: str = "config.yaml") -> dict:
    cfg = _load_config(config_path)
    db_path = cfg.get("database", {}).get("path", "fintrack.db")
    init_db(db_path)
    return cfg


@app.command()
def imp(
    path: Path = typer.Argument(..., help="CSV file or directory to import"),
    config: str = typer.Option("config.yaml", help="Config file path"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip AI categorization and anomaly detection"),
) -> None:
    """Import transactions from an ING CSV file or directory."""
    cfg = _setup(config)
    ollama_cfg = cfg.get("ollama", {})
    model = ollama_cfg.get("model", "llama3.2:3b")
    base_url = ollama_cfg.get("base_url", "http://localhost:11434")
    threshold = cfg.get("anomaly_detection", {}).get("joint_account_threshold_eur", 200.0)

    rules = load_rules("rules.yaml")
    files = []
    if path.is_dir():
        for ext in ["*.csv", "*.pdf"]:
            files.extend(list(path.rglob(ext)))
    else:
        files = [path]

    total_imported = total_skipped = total_auto = total_llm = total_review = total_anomalies = 0

    for f in files:
        if "amazon" in f.name.lower():
            continue
            
        console.print(f"[cyan]Importing[/cyan] {f.name}...")
        try:
            with get_session() as session:
                result, _ = run_import(
                    f,
                    session,
                    rules,
                    model=model,
                    base_url=base_url,
                    anomaly_threshold=threshold,
                    skip_llm=no_llm,
                )
            total_imported += result.imported
            total_skipped += result.skipped_duplicates
            total_auto += result.auto_categorized
            total_llm += result.llm_categorized
            total_review += result.needs_review
            total_anomalies += result.anomalies
        except ValueError as e:
            console.print(f"[red]Skipped {f.name}: {e}[/red]")
            continue

    console.print(
        f"\n[green]✓[/green] {total_imported} imported · "
        f"{total_skipped} already known (skipped) · "
        f"[yellow]{total_review} waiting for review[/yellow] · "
        f"[red]{total_anomalies} anomalies[/red]"
    )


@app.command()
def review(config: str = typer.Option("config.yaml", help="Config file path")) -> None:
    """Interactively review transactions needing categorization or flagged as anomalies."""
    _setup(config)
    session = get_session()

    txs = (
        session.query(Transaction)
        .filter(
            (Transaction.status == "needs_review") | (Transaction.is_anomaly == True)  # noqa: E712
        )
        .order_by(Transaction.date.desc())
        .all()
    )

    if not txs:
        console.print("[green]Keine offenen Buchungen. Alles erledigt![/green]")
        return

    console.print(f"[bold]{len(txs)} Buchungen zur Überprüfung[/bold]\n")

    for tx in txs:
        console.rule()
        console.print(
            f"[bold]{tx.date}[/bold]  {tx.recipient}  "
            f"[{'red' if tx.amount < 0 else 'green'}]{tx.amount:+.2f} EUR[/]"
        )
        if tx.purpose:
            console.print(f"  Zweck: {tx.purpose}")
        if tx.is_anomaly:
            console.print(f"  [red]⚠ Anomalie:[/red] {tx.anomaly_reason}")
        console.print(f"  Aktuell: [yellow]{tx.category or '–'}[/yellow]")

        for i, cat in enumerate(CATEGORIES, 1):
            console.print(f"  {i:2}. {cat}")
        console.print("   0. Überspringen")

        choice = typer.prompt("Auswahl", default="0")
        if choice == "0":
            continue
        try:
            idx = int(choice) - 1
            chosen = CATEGORIES[idx]
        except (ValueError, IndexError):
            console.print("[red]Ungültige Auswahl, übersprungen.[/red]")
            continue

        sub = None
        if chosen in SUB_LABELS and SUB_LABELS[chosen]:
            console.print(f"  Sub-labels für {chosen}:")
            for i, sl in enumerate(SUB_LABELS[chosen], 1):
                console.print(f"    {i}. {sl}")
            console.print("    0. Kein Sub-label")
            sub_choice = typer.prompt("Sub-label", default="0")
            if sub_choice != "0":
                try:
                    sub = SUB_LABELS[chosen][int(sub_choice) - 1]
                except (ValueError, IndexError):
                    pass

        tx.category = chosen
        tx.sub_label = sub
        tx.status = "manual_correction"
        session.commit()
        console.print(f"  [green]✓ Gespeichert: {chosen}[/green]")


@app.command()
def categorize(
    id: int = typer.Argument(..., help="Transaction ID"),
    category: str = typer.Argument(..., help="Category to assign"),
    sub_label: Optional[str] = typer.Option(None, help="Sub-label"),
    config: str = typer.Option("config.yaml", help="Config file path"),
) -> None:
    """Manually set the category for a specific transaction."""
    _setup(config)
    session = get_session()
    tx = session.get(Transaction, id)
    if not tx:
        console.print(f"[red]Transaction {id} not found.[/red]")
        raise typer.Exit(1)
    if category not in CATEGORIES:
        console.print(f"[red]Unknown category '{category}'. Valid: {', '.join(CATEGORIES)}[/red]")
        raise typer.Exit(1)
    tx.category = category
    tx.sub_label = sub_label
    tx.status = "manual_correction"
    session.commit()
    console.print(f"[green]✓[/green] Transaction {id} categorized as '{category}'.")


@app.command()
def report(
    month: Optional[str] = typer.Option(None, help="Month as YYYY-MM (default: current)"),
    config: str = typer.Option("config.yaml", help="Config file path"),
) -> None:
    """Print a summary of income and expenses for a given month."""
    _setup(config)
    session = get_session()

    if month:
        year, m = map(int, month.split("-"))
    else:
        today = _date.today()
        year, m = today.year, today.month

    from sqlalchemy import extract, func

    rows = (
        session.query(Transaction.category, func.count(), func.sum(Transaction.amount))
        .filter(
            extract("year", Transaction.date) == year,
            extract("month", Transaction.date) == m,
            Transaction.amount < 0,
            Transaction.category.isnot(None),
        )
        .group_by(Transaction.category)
        .order_by(func.sum(Transaction.amount))
        .all()
    )

    table = Table(title=f"Bericht {year}-{m:02d}")
    table.add_column("Kategorie")
    table.add_column("Buchungen", justify="right")
    table.add_column("Summe (€)", justify="right")

    for cat, count, total in rows:
        table.add_row(cat, str(count), f"{total:.2f}")

    console.print(table)


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", help="Bind host"),
    port: int = typer.Option(8000, help="Port"),
    reload: bool = typer.Option(True, help="Enable auto-reload"),
    config: str = typer.Option("config.yaml", help="Config file path"),
) -> None:
    """Start the Web UI server."""
    import uvicorn

    _setup(config)
    console.print(f"[cyan]FinTrack Web UI[/cyan] → http://{host}:{port}")
    base_dir = Path(__file__).parent.resolve()
    uvicorn.run(
        "fintrack.web.app:app",
        host=host,
        port=port,
        reload=reload,
        reload_dirs=[str(base_dir)] if reload else None,
        reload_excludes=[".venv", ".git", "*.db", "__pycache__"],
    )


@app.command(name="apply-rules")
def apply_rules_cmd(
    config: str = typer.Option("config.yaml", help="Config file path"),
) -> None:
    """Re-evaluate rules.yaml on all non-manually categorized transactions."""
    _setup(config)
    session = get_session()
    rules = load_rules("rules.yaml")

    txs = session.query(Transaction).filter(Transaction.status != "manual_correction").all()

    updated = 0
    for tx in txs:
        match = apply_rules(tx.recipient, tx.purpose, rules)
        if match:
            new_cat, new_sub = match
            if tx.category != new_cat or tx.sub_label != new_sub or tx.status != "auto_categorized":
                tx.category = new_cat
                tx.sub_label = new_sub
                tx.status = "auto_categorized"
                # Clear anomaly flag since deterministic rule found a match
                tx.is_anomaly = False
                tx.anomaly_reason = None
                updated += 1
        elif tx.status == "auto_categorized":
            # No longer matches any deterministic rule -> reset to review
            tx.category = None
            tx.sub_label = None
            tx.status = "needs_review"
            updated += 1

    if updated > 0:
        session.commit()
    console.print(f"[green]✓[/green] Angewendet auf {len(txs)} anwendbare Buchungen.")
    console.print(f"  {updated} wurden (neu) kategorisiert durch rules.yaml.")


@app.command(name="reprocess-amazon")
def reprocess_amazon(
    all: bool = typer.Option(False, "--all", help="Reprocess even manually corrected transactions"),
    verbose: bool = typer.Option(False, "--verbose", help="Show detailed categorization results"),
    config: str = typer.Option("config.yaml", help="Config file path"),
) -> None:
    """Re-categorize Amazon transactions using order history context."""
    cfg = _setup(config)
    ollama_cfg = cfg.get("ollama", {})
    model = ollama_cfg.get("model", "llama3.2:3b")
    base_url = ollama_cfg.get("base_url", "http://localhost:11434")

    session = get_session()

    # Identify Amazon transactions
    query = session.query(Transaction).filter(
        (Transaction.recipient.ilike("%amazon%")) | (Transaction.recipient.ilike("%amzn%"))
    )
    if not all:
        query = query.filter(Transaction.status != "manual_correction")

    txs = query.all()
    if not txs:
        console.print("[yellow]Keine passenden Amazon-Buchungen gefunden.[/yellow]")
        return

    from fintrack.amazon import get_amazon_context, parse_amazon_history
    from fintrack.llm import llm_categorize

    # Assuming 'data' directory relative to project root
    history = parse_amazon_history("data")
    
    # Pre-filter for matching context
    to_process = []
    for tx in txs:
        ctx = get_amazon_context(history, tx.date, tx.amount)
        if ctx:
            to_process.append((tx, ctx))
            
    if not to_process:
        console.print("[yellow]Keine Amazon-Buchungen mit passendem Order-History Kontext gefunden.[/yellow]")
        return

    from rich.progress import (
        BarColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeRemainingColumn,
    )

    console.print(f"[cyan]Verarbeite {len(to_process)} Amazon-Buchungen mit Kontext...[/cyan]")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        disable=verbose, # Disable progress bar if verbose to avoid messy terminal
    ) as progress:
        task = progress.add_task("KI Analyse", total=len(to_process))
        updated = 0
        for tx, amazon_context in to_process:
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
                if verbose:
                    ctx_short = (amazon_context[:75] + "..") if len(amazon_context) > 75 else amazon_context
                    console.print(f"[bold]{tx.date}[/bold] {tx.amount:+.2f}€: [blue]{ctx_short}[/blue] -> [green]{category}[/green]")
                
                tx.category = category
                tx.status = "llm_categorized"
                # Clear anomaly flag during re-categorization
                tx.is_anomaly = False
                tx.anomaly_reason = None
                updated += 1
            
            if not verbose:
                progress.advance(task)

        session.commit()

    console.print(f"[green]✓[/green] {updated} Amazon-Buchungen neu kategorisiert.")


@app.command(name="apply-llm")
def apply_llm_cmd(
    all: bool = typer.Option(False, "--all", help="Auch bereits LLM-klassifizierte erneut verarbeiten"),
    verbose: bool = typer.Option(False, "--verbose", help="Einzelne Ergebnisse anzeigen"),
    config: str = typer.Option("config.yaml", help="Pfad zur config.yaml"),
) -> None:
    """LLM-Klassifikation für alle offenen (needs_review) Buchungen nachholen.

    Amazon-Buchungen werden übersprungen – dafür bitte 'reprocess-amazon' nutzen.
    """
    cfg = _setup(config)
    ollama_cfg = cfg.get("ollama", {})
    model = ollama_cfg.get("model", "llama3.2:3b")
    base_url = ollama_cfg.get("base_url", "http://localhost:11434")

    from fintrack.llm import llm_categorize
    from fintrack.rules import apply_rules, load_rules

    session = get_session()

    query = session.query(Transaction).filter(
        Transaction.status != "manual_correction",
        ~Transaction.recipient.ilike("%amazon%"),
        ~Transaction.recipient.ilike("%amzn%"),
    )
    if not all:
        query = query.filter(Transaction.status == "needs_review")

    txs = query.all()
    if not txs:
        console.print("[green]Keine Buchungen zum Verarbeiten.[/green]")
        return

    console.print(f"[cyan]Verarbeite {len(txs)} Buchungen mit LLM ({model})...[/cyan]")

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
        disable=verbose,
    ) as progress:
        task = progress.add_task("LLM Analyse", total=len(txs))
        updated = skipped = 0

        for tx in txs:
            from fintrack.categories import get_restricted_categories
            allowed_cats = get_restricted_categories(tx.recipient)  # None for non-Amazon/PayPal

            category = llm_categorize(
                tx.recipient,
                tx.purpose,
                tx.raw_purpose or "",
                session,
                model=model,
                base_url=base_url,
                allowed_categories=allowed_cats,
            )

            if category:
                if verbose:
                    console.print(
                        f"[bold]{tx.date}[/bold] {tx.amount:+.2f}€  "
                        f"{tx.recipient[:35]}  →  [green]{category}[/green]"
                    )
                tx.category = category
                tx.status = "llm_categorized"
                updated += 1
            else:
                skipped += 1
                if verbose:
                    console.print(
                        f"[bold]{tx.date}[/bold] {tx.amount:+.2f}€  "
                        f"{tx.recipient[:35]}  →  [yellow]kein Ergebnis (needs_review)[/yellow]"
                    )

            if not verbose:
                progress.advance(task)

        session.commit()

    console.print(
        f"[green]✓[/green] {updated} klassifiziert · "
        f"[yellow]{skipped} ohne Ergebnis (weiterhin needs_review)[/yellow]"
    )


@receipts_app.command("sync")
def receipts_sync_local(
    path: Path = typer.Option(Path("data/receipts/dm"), help="Path to local receipts (dm PDFs or Lidl JSONs)"),
    config: Path = typer.Option(Path("config.yaml"), help="Path to config.yaml"),
):
    """Process and link local receipts to transactions."""
    _setup(config)
    session = get_session()

    from fintrack.receipts.processor import parse_dm_receipt, parse_lidl_json
    from fintrack.models import Receipt, ReceiptItem, Transaction

    # Support multiple formats
    files = []
    for ext in ["*.pdf", "*.json"]:
        files.extend(list(path.glob(ext)))
    
    if not files:
        console.print(f"[yellow]Keine Belege in {path} gefunden.[/yellow]")
        return

    console.print(f"[cyan]Verarbeite {len(files)} Belege in {path}...[/cyan]")
    
    new_receipts = 0
    matched_txs = 0

    for f in files:
        existing = session.query(Receipt).filter_by(source_file=f.name).first()
        if existing:
            continue

        parsed = None
        if f.suffix.lower() == ".pdf":
            parsed = parse_dm_receipt(f)
        elif f.suffix.lower() == ".json":
            parsed = parse_lidl_json(f)
        
        if not parsed:
            continue

        # Try to find matching transaction
        # dm value dates can be up to 4-5 days after the purchase date.
        # We search in a window of [receipt_date, receipt_date + 7 days]
        
        d_start = parsed.date
        d_end = d_start + timedelta(days=7)
        
        # Search for dm or lidl transactions
        potential_txs = session.query(Transaction).filter(
            Transaction.date.between(d_start, d_end),
            func.abs(Transaction.amount) == abs(parsed.total_amount),
            or_(
                Transaction.recipient.ilike("%dm-%"),
                Transaction.recipient.ilike("%dm %"),
                Transaction.recipient.ilike("%drogerie%"),
                Transaction.purpose.ilike("%dm-%"),
                Transaction.purpose.ilike("%dm %"),
                Transaction.recipient.ilike("%lidl%"),
                Transaction.purpose.ilike("%lidl%"),
                Transaction.recipient.ilike("%S. Digits%"),
                Transaction.purpose.ilike("%Lidl Pay%"),
                Transaction.purpose.ilike("%Lidl sagt Danke%")
            )
        ).all()

        tx = None
        if len(potential_txs) == 1:
            tx = potential_txs[0]
        elif len(potential_txs) > 1:
            # Tie-breaker: look for exact date match in purpose string (e.g. "09.02")
            day_str = parsed.date.strftime("%d.%m")
            for p_tx in potential_txs:
                if day_str in (p_tx.purpose or ""):
                    tx = p_tx
                    break
            if not tx:
                tx = potential_txs[0] # Fallback to first if no tie-breaker

        if tx:
            matched_txs += 1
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

            # Add items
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
            
            # Update transaction context for search
            if item_names:
                new_ctx = ", ".join(item_names)
                if tx.context:
                    if new_ctx not in tx.context:
                        tx.context = f"{tx.context} | {new_ctx}"
                else:
                    tx.context = new_ctx
            
            new_receipts += 1

    session.commit()
    console.print(f"[green]✓[/green] {new_receipts} neue Belege verarbeitet ({matched_txs} verknüpft).")


@receipts_app.command("sync-lidl")
def receipts_sync_lidl(
    config: Path = typer.Option(Path("config.yaml"), help="Path to config.yaml"),
):
    """Sync receipts from Lidl Plus."""
    from fintrack.receipts.lidl import sync_lidl_receipts
    sync_lidl_receipts()
    # After sync, we should also process/match the new files
    receipts_sync_local(path=Path("data/receipts/lidl"), config=config)

if __name__ == "__main__":
    app()
