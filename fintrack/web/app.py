"""FinTrack – FastAPI web application."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Optional

# ------------------------------------------------------------------
# Setup / App Init
# ------------------------------------------------------------------
import yaml
from fastapi import FastAPI, Form, Request, UploadFile, BackgroundTasks, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, extract, func, or_

from fintrack.categories import CATEGORIES, SUB_LABELS
from fintrack.db import get_session, init_db
from fintrack.i18n import TRANSLATIONS, get_color, get_icon, translate
from fintrack.models import Transaction, Statement, Receipt, ReceiptItem
from fintrack.parser import load_accounts, format_account_name
from fintrack.pipeline import run_import, process_ai_pipeline
from fintrack.rules import load_rules

try:
    with open("config.yaml", encoding="utf-8") as fh:
        _db_path = (yaml.safe_load(fh) or {}).get("database", {}).get("path", "fintrack.db")
except FileNotFoundError:
    _db_path = "fintrack.db"

init_db(_db_path)

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["t"] = translate
templates.env.filters["icon"] = get_icon
templates.env.filters["color"] = get_color

def get_retailer_folder(retailer: str) -> str:
    """Map retailer name to filesystem folder name."""
    r = retailer.lower()
    if "edeka" in r or "cap" in r:
        return "edeka"
    if "lidl" in r:
        return "lidl"
    if "ikea" in r:
        return "ikea"
    if "dm-" in r or "dm " in r or r == "dm":
        return "dm"
    return r

templates.env.filters["retailer_folder"] = get_retailer_folder

SORTED_CATEGORIES = sorted([c for c in CATEGORIES if c != "Other"], key=translate) + (["Other"] if "Other" in CATEGORIES else [])

app = FastAPI(title="FinTrack")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.mount("/receipts", StaticFiles(directory=str(Path("data/receipts"))), name="receipts")

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _current_ym() -> tuple[int, int]:
    today = date.today()
    return today.year, today.month


def _review_count(session) -> int:
    return (
        session.query(func.count(Transaction.id))
        .filter(
            (Transaction.status == "needs_review") | (Transaction.is_anomaly == True)  # noqa: E712
        )
        .scalar()
        or 0
    )


def _month_name(m: int, style: str = "full") -> str:
    names = {
        1: ("Januar", "Jan"),
        2: ("Februar", "Feb"),
        3: ("März", "Mär"),
        4: ("April", "Apr"),
        5: ("Mai", "Mai"),
        6: ("Juni", "Jun"),
        7: ("Juli", "Jul"),
        8: ("August", "Aug"),
        9: ("September", "Sep"),
        10: ("Oktober", "Okt"),
        11: ("November", "Nov"),
        12: ("Dezember", "Dez"),
    }
    full, short = names.get(m, (str(m), str(m)))
    return short if style == "short" else full


def _get_account_meta() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Returns (icon_map, color_map, short_name_map)."""
    accounts_config = load_accounts()
    icon_map = {}
    color_map = {}
    short_map = {}
    for acc in accounts_config:
        fmt_name = format_account_name(acc["owner"], acc["bank"], acc.get("iban"), acc["type"])
        icon_map[fmt_name] = acc.get("icon", "wallet")
        color_map[fmt_name] = acc.get("color", "var(--accent)")
        
        # Short name: Bank + Iban Suffix (e.g. ING ...5620)
        short = acc["bank"]
        if acc.get("iban"):
            short += f" {acc['iban']}"
        short_map[fmt_name] = short

    return icon_map, color_map, short_map


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    year: Optional[int] = None,
    month: Optional[int] = None,
    show_transfers: bool = False,
    account: Optional[str] = None,
):
    session = get_session()
    accounts = [r[0] for r in session.query(Transaction.account).distinct().all() if r[0]]
    ty, tm = _current_ym()
    year = year or ty
    month = month or tm

    prev_month = month - 1 if month > 1 else 12
    prev_year = year if month > 1 else year - 1

    next_month = month + 1 if month < 12 else 1
    next_year = year if month < 12 else year + 1

    # Spending by category this month
    q = session.query(Transaction).filter(
        extract("year", Transaction.date) == year,
        extract("month", Transaction.date) == month,
        Transaction.amount < 0,
        Transaction.category.isnot(None),
    )

    if not show_transfers:
        q = q.filter(Transaction.category.notin_(["Transfers", "Mortgage"]))
    
    if account:
        q = q.filter(Transaction.account == account)

    txs = q.order_by(Transaction.date.desc()).all()

    from collections import defaultdict

    cat_txs = defaultdict(list)
    cat_sums = defaultdict(float)
    for tx in txs:
        cat = tx.category or "Other"
        cat_sums[cat] += float(abs(tx.amount))
        cat_txs[cat].append(
            {
                "date": tx.date.strftime("%d.%m"),
                "recipient": tx.recipient[:25] + ("..." if len(tx.recipient) > 25 else ""),
                "amount": float(abs(tx.amount)),
                "account": tx.account,
            }
        )

    chart_data = [
        {"category": cat, "amount": total, "txs": cat_txs[cat]} for cat, total in cat_sums.items()
    ]
    chart_data.sort(key=lambda x: x["amount"], reverse=True)
    total_spending = sum(d["amount"] for d in chart_data)
    review_count = _review_count(session)
    session.close()

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "request": request,
            "chart_data": chart_data,
            "total_spending": total_spending,
            "review_count": review_count,
            "year": year,
            "month": month,
            "prev_year": prev_year,
            "prev_month": prev_month,
            "next_year": next_year,
            "next_month": next_month,
            "show_transfers": show_transfers,
            "review_count": review_count,
            "accounts": sorted(accounts),
            "current_account": account,
        },
    )


@app.get("/transactions", response_class=HTMLResponse)
async def transactions_page(
    request: Request,
    page: int = 1,
    month: str | None = None,
    account: str | None = None,
    category: str | None = None,
    status: str | None = None,
    trip_tag: str | None = None,
    q: str | None = None,
    min_amount: str | None = None,
    max_amount: str | None = None,
):
    try:
        min_amount_f = float(min_amount) if min_amount else None
    except ValueError:
        min_amount_f = None
    try:
        max_amount_f = float(max_amount) if max_amount else None
    except ValueError:
        max_amount_f = None

    session = get_session()
    PAGE_SIZE = 50
    query = session.query(Transaction)

    if q:
        search_filter = or_(
            Transaction.recipient.ilike(f"%{q}%"),
            Transaction.purpose.ilike(f"%{q}%"),
            Transaction.context.ilike(f"%{q}%"),
        )
        query = query.filter(search_filter)

    if min_amount_f is not None:
        query = query.filter(Transaction.amount >= min_amount_f)
    if max_amount_f is not None:
        query = query.filter(Transaction.amount <= max_amount_f)

    if month:
        year_m, m_m = map(int, month.split("-"))
        query = query.filter(
            extract("year", Transaction.date) == year_m,
            extract("month", Transaction.date) == m_m,
        )
    if account:
        query = query.filter(Transaction.account == account)
    if category:
        query = query.filter(Transaction.category == category)
    if status:
        query = query.filter(Transaction.status == status)
    if trip_tag:
        query = query.filter(Transaction.trip_tag == trip_tag)

    total = query.count()
    from sqlalchemy.orm import joinedload
    txs = (
        query.options(joinedload(Transaction.receipt).joinedload(Receipt.items))
        .order_by(Transaction.date.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
        .all()
    )
    review_count = _review_count(session)
    trip_tags = [
        t[0]
        for t in session.query(Transaction.trip_tag)
        .distinct()
        .filter(Transaction.trip_tag.isnot(None))
        .all()
    ]
    session.close()

    icon_map, color_map, short_map = _get_account_meta()
    return templates.TemplateResponse(
        request=request,
        name="transactions.html",
        context={
            "request": request,
            "transactions": txs,
            "categories": SORTED_CATEGORIES,
            "page": page,
            "total": total,
            "page_size": PAGE_SIZE,
            "filters": {
                "month": month,
                "account": account,
                "category": category,
                "status": status,
                "trip_tag": trip_tag,
                "q": q,
                "min_amount": min_amount,
                "max_amount": max_amount,
            },
            "trip_tags": trip_tags,
            "review_count": review_count,
            "accounts": sorted([r[0] for r in session.query(Transaction.account).distinct().all() if r[0]]),
            "account_icons": icon_map,
            "account_colors": color_map,
            "account_shorts": short_map,
        },
    )


@app.get("/review", response_class=HTMLResponse)
async def review_page(
    request: Request,
    page: int = 1,
    q: str | None = None,
    min_amount: str | None = None,
    max_amount: str | None = None,
    account: str | None = None,
):
    try:
        min_amount_f = float(min_amount) if min_amount else None
    except ValueError:
        min_amount_f = None
    try:
        max_amount_f = float(max_amount) if max_amount else None
    except ValueError:
        max_amount_f = None

    session = get_session()
    PAGE_SIZE = 20
    # Show items that need review OR are anomalies (but not if they were already manually corrected)
    query = session.query(Transaction).filter(
        or_(
            Transaction.status == "needs_review",
            and_(Transaction.is_anomaly == True, Transaction.status != "manual_correction")
        )
    )

    if q:
        search_filter = or_(
            Transaction.recipient.ilike(f"%{q}%"),
            Transaction.purpose.ilike(f"%{q}%"),
            Transaction.context.ilike(f"%{q}%"),
        )
        query = query.filter(search_filter)

    if min_amount_f is not None:
        query = query.filter(Transaction.amount >= min_amount_f)
    if max_amount_f is not None:
        query = query.filter(Transaction.amount <= max_amount_f)

    if account:
        query = query.filter(Transaction.account == account)

    total = query.count()
    # Sort: needs_review items first, then by date descending
    txs = (
        query.order_by(
            Transaction.status == "needs_review", Transaction.date.desc()
        )
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
        .all()
    )
    # Collect existing trip tags for autocomplete
    trip_tags = [
        r[0]
        for r in session.query(Transaction.trip_tag)
        .filter(Transaction.trip_tag.isnot(None))
        .distinct()
        .all()
    ]
    review_count = _review_count(session)
    session.close()

    icon_map, color_map, short_map = _get_account_meta()
    return templates.TemplateResponse(
        request=request,
        name="review.html",
        context={
            "request": request,
            "transactions": txs,
            "categories": SORTED_CATEGORIES,
            "sub_labels": SUB_LABELS,
            "trip_tags": trip_tags,
            "translations": TRANSLATIONS,
            "review_count": review_count,
            "page": page,
            "total": total,
            "page_size": PAGE_SIZE,
            "accounts": sorted([r[0] for r in session.query(Transaction.account).distinct().all() if r[0]]),
            "current_account": account,
            "filters": {
                "q": q,
                "min_amount": min_amount,
                "max_amount": max_amount,
                "account": account,
            },
            "account_icons": icon_map,
            "account_colors": color_map,
            "account_shorts": short_map,
        },
    )


@app.post("/transactions/bulk-edit")
async def bulk_edit(
    tx_ids: list[int] = Form(...),
    trip_tag: Optional[str] = Form(None),
    category: Optional[str] = Form(None),
    redirect_url: str = Form("/transactions"),
):
    session = get_session()
    updates = {}

    if trip_tag is not None:
        updates[Transaction.trip_tag] = trip_tag.strip() if trip_tag.strip() else None

    if category:
        updates[Transaction.category] = category
        updates[Transaction.status] = "manual_correction"

    if updates:
        session.query(Transaction).filter(Transaction.id.in_(tx_ids)).update(
            updates,
            synchronize_session=False,
        )
        session.commit()
    session.close()
    return RedirectResponse(url=redirect_url, status_code=303)


@app.post("/transactions/{tx_id}/categorize")
async def categorize(
    tx_id: int,
    category: str = Form(...),
    sub_label: str = Form(""),
    trip_tag: str = Form(""),
    redirect_to: str = Form("/review"),
):
    session = get_session()
    tx = session.get(Transaction, tx_id)
    if tx:
        tx.category = category
        tx.sub_label = sub_label or None
        tx.trip_tag = trip_tag or None
        tx.status = "manual_correction"
        tx.is_anomaly = False  # Clear anomaly flag on manual categorization
        session.commit()
    session.close()
    return RedirectResponse(redirect_to, status_code=303)


@app.get("/edit/{tx_id}", response_class=HTMLResponse)
async def edit_page(request: Request, tx_id: int):
    session = get_session()
    tx = session.get(Transaction, tx_id)
    trip_tags = [
        r[0]
        for r in session.query(Transaction.trip_tag)
        .filter(Transaction.trip_tag.isnot(None))
        .distinct()
        .all()
    ]
    review_count = _review_count(session)
    session.close()

    icon_map, color_map, short_map = _get_account_meta()
    return templates.TemplateResponse(
        request=request,
        name="review.html",
        context={
            "request": request,
            "transactions": [tx] if tx else [],
            "categories": SORTED_CATEGORIES,
            "sub_labels": SUB_LABELS,
            "trip_tags": trip_tags,
            "translations": TRANSLATIONS,
            "review_count": review_count,
            "filters": {"q": "", "min_amount": "", "max_amount": ""},
            "total": 1,
            "page": 1,
            "page_size": 20,
            "account_icons": icon_map,
            "account_colors": color_map,
            "account_shorts": short_map,
        },
    )


@app.get("/trends", response_class=HTMLResponse)
async def trends_page(
    request: Request,
    category: Optional[str] = None,
    period: str = "12m",
    show_transfers: bool = False,
):
    import json
    from datetime import date

    from dateutil.relativedelta import relativedelta

    session = get_session()

    # Get available years for the filter
    available_years = [
        int(r[0])
        for r in session.query(extract("year", Transaction.date))
        .distinct()
        .order_by(extract("year", Transaction.date).desc())
        .all()
        if r[0] is not None
    ]

    today = date.today()
    if period == "all":
        first_tx = session.query(Transaction.date).order_by(Transaction.date.asc()).first()
        start_date = first_tx[0].replace(day=1) if first_tx else today.replace(day=1)
        end_date = today
    elif period.isdigit():
        y = int(period)
        start_date = date(y, 1, 1)
        end_date = date(y, 12, 31)
    else:  # default 12m
        start_date = (today - relativedelta(months=11)).replace(day=1)
        end_date = today

    q = session.query(
        extract("year", Transaction.date).label("year"),
        extract("month", Transaction.date).label("month"),
        func.sum(Transaction.amount).label("total"),
    ).filter(Transaction.date >= start_date, Transaction.date <= end_date)

    if category == "Income":
        q = q.filter(Transaction.amount > 0, Transaction.category == "Income")
    elif category:
        q = q.filter(Transaction.amount < 0, Transaction.category == category)
    else:
        # Gesamtausgaben (Expenses)
        q = q.filter(Transaction.amount < 0)
        if not show_transfers:
            q = q.filter(Transaction.category.notin_(["Transfers", "Mortgage"]))

    rows = q.group_by("year", "month").order_by("year", "month").all()

    # Collect top 5 transactions per month for tooltips
    all_txs_q = session.query(Transaction).filter(
        Transaction.date >= start_date, Transaction.date <= end_date
    )
    if category == "Income":
        all_txs_q = all_txs_q.filter(Transaction.amount > 0, Transaction.category == "Income")
    elif category:
        all_txs_q = all_txs_q.filter(Transaction.amount < 0, Transaction.category == category)
    else:
        all_txs_q = all_txs_q.filter(Transaction.amount < 0)
        if not show_transfers:
            all_txs_q = all_txs_q.filter(Transaction.category.notin_(["Transfers", "Mortgage"]))

    all_txs = all_txs_q.order_by(Transaction.date.desc()).all()
    tx_previews = defaultdict(list)
    for t in all_txs:
        date_key = f"{t.date.year}-{t.date.month:02d}"
        if len(tx_previews[date_key]) < 5:
            tx_previews[date_key].append(
                {
                    "date": t.date.strftime("%d.%m"),
                    "recipient": t.recipient[:20] + ("..." if len(t.recipient) > 20 else ""),
                    "amount": float(abs(t.amount)),
                }
            )

    data_points = []
    labels = []
    raw_dates = []

    curr = start_date
    row_dict = {(int(r.year), int(r.month)): abs(float(r.total)) for r in rows}

    # Iterate until appropriate end date
    loop_end = end_date if period.isdigit() else today
    while curr <= loop_end:
        y, m = curr.year, curr.month
        val = row_dict.get((y, m), 0.0)
        # Display label: e.g. "Jan 25" for all-time, else short month name
        display_label = curr.strftime("%b %y") if period == "all" else _month_name(m, "short")
        labels.append(display_label)
        raw_dates.append(f"{y}-{m:02d}")
        data_points.append(val)
        curr += relativedelta(months=1)

    review_count = _review_count(session)
    session.close()

    color = get_color(category) if category else "var(--accent)"
    icon = get_icon(category) if category else "📈"

    return templates.TemplateResponse(
        request=request,
        name="trends.html",
        context={
            "request": request,
            "categories": SORTED_CATEGORIES,
            "selected_category": category or "",
            "selected_period": period,
            "available_years": available_years,
            "labels": json.dumps(labels),
            "data_points": json.dumps(data_points),
            "raw_dates": json.dumps(raw_dates),
            "chart_color": color,
            "chart_icon": icon,
            "review_count": review_count,
            "show_transfers": show_transfers,
            "tx_previews": json.dumps(dict(tx_previews)),
        },
    )


@app.get("/report/{year}/{month}", response_class=HTMLResponse)
async def monthly_report(request: Request, year: int, month: int):
    session = get_session()

    rows = (
        session.query(
            Transaction.category,
            func.count(Transaction.id),
            func.sum(Transaction.amount),
        )
        .filter(
            extract("year", Transaction.date) == year,
            extract("month", Transaction.date) == month,
            Transaction.amount < 0,
            Transaction.category.isnot(None),
        )
        .group_by(Transaction.category)
        .order_by(func.sum(Transaction.amount))
        .all()
    )

    report_rows = [
        {
            "category": cat,
            "count": count,
            "total": abs(float(total)),
        }
        for cat, count, total in rows
        if total
    ]
    grand_total = sum(r["total"] for r in report_rows)

    # Trip summaries
    trips = (
        session.query(Transaction.trip_tag, func.sum(Transaction.amount))
        .filter(
            extract("year", Transaction.date) == year,
            extract("month", Transaction.date) == month,
            Transaction.trip_tag.isnot(None),
        )
        .group_by(Transaction.trip_tag)
        .all()
    )
    trip_rows = [{"tag": tag, "total": abs(float(total))} for tag, total in trips]

    review_count = _review_count(session)
    session.close()

    return templates.TemplateResponse(
        request=request,
        name="report.html",
        context={
            "request": request,
            "year": year,
            "month": month,
            "rows": report_rows,
            "grand_total": grand_total,
            "trips": trip_rows,
            "review_count": review_count,
        },
    )


@app.get("/trips", response_class=HTMLResponse)
async def trips_page(request: Request):
    session = get_session()

    # Aggregate by trip_tag: Tag, Sum(abs(Amount)), Min(date), Max(date)
    query = (
        session.query(
            Transaction.trip_tag,
            func.sum(Transaction.amount),
            func.min(Transaction.date),
            func.max(Transaction.date),
        )
        .filter(Transaction.trip_tag.isnot(None))
        .group_by(Transaction.trip_tag)
        .all()
    )

    trips_data = []
    # Sort query results by max(date) descending (most recent first)
    query_sorted = sorted(query, key=lambda x: x[3] if x[3] else date.min, reverse=True)

    for tag, total, start_d, end_d in query_sorted:
        # Category breakdown for this trip
        cat_rows = (
            session.query(Transaction.category, func.sum(Transaction.amount))
            .filter(Transaction.trip_tag == tag)
            .group_by(Transaction.category)
            .order_by(func.sum(Transaction.amount))
            .all()
        )

        breakdown = [
            {
                "category": cat,
                "total": abs(float(amt)),
                "color": get_color(cat),
                "icon": get_icon(cat),
            }
            for cat, amt in cat_rows
            if amt
        ]
        breakdown.sort(key=lambda x: x["total"], reverse=True)

        trips_data.append(
            {
                "tag": tag,
                "total": abs(float(total or 0)),
                "start_date": start_d,
                "end_date": end_d,
                "breakdown": breakdown,
            }
        )

    review_count = _review_count(session)
    session.close()

    return templates.TemplateResponse(
        request=request,
        name="trips.html",
        context={"request": request, "trips": trips_data, "review_count": review_count},
    )


@app.get("/import", response_class=HTMLResponse)
async def import_page(request: Request):
    session = get_session()
    review_count = _review_count(session)
    session.close()
    return templates.TemplateResponse(
        request=request,
        name="import.html",
        context={"request": request, "review_count": review_count},
    )
@app.post("/import")
async def do_import(
    request: Request,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
):
    """Process uploaded statement(s) (CSV or PDF)."""
    from fintrack.pipeline import ImportResult

    overall_result = ImportResult()
    all_new_ids = []
    processed_filenames = []
    errors = []

    import tempfile

    session = get_session()
    try:
        rules = load_rules()
        for file in files:
            content = await file.read()
            # SECURITY: Sanitize filename to prevent path traversal
            filename = Path(file.filename).name if file.filename else "unknown"
            ext = Path(filename).suffix.lower()

            if ext not in [".csv", ".pdf"]:
                errors.append(f"Ungültiges Dateiformat for {filename}: Nur .csv und .pdf.")
                continue

            # Save UploadFile to a temporary path
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                tmp.write(content)
                tmp_path = Path(tmp.name)

            try:
                # Phase 1 & 2: Sync (Ingestion + Rules)
                result, new_ids = run_import(tmp_path, session, rules, skip_llm=True)
                
                # Aggregate results
                overall_result.imported += result.imported
                overall_result.skipped_duplicates += result.skipped_duplicates
                overall_result.auto_categorized += result.auto_categorized
                
                all_new_ids.extend(new_ids)
                processed_filenames.append(filename)
            finally:
                tmp_path.unlink(missing_ok=True)

        # Trigger background processing for ALL gathered new transactions
        if all_new_ids:
            background_tasks.add_task(process_ai_pipeline, all_new_ids)
        
        return templates.TemplateResponse(
            request=request,
            name="import.html",
            context={
                "request": request,
                "result": overall_result,
                "filename": ", ".join(processed_filenames) if len(processed_filenames) <= 3 else f"{len(processed_filenames)} Dateien",
                "review_count": _review_count(session),
                "background_active": True if all_new_ids else False,
                "error": " | ".join(errors) if errors else None
            },
        )
    finally:
        session.close()


@app.post("/import/receipt")
async def do_import_receipt(request: Request, files: list[UploadFile] = File(...)):
    """Handle individual receipt upload(s)."""
    success_msgs = []
    error_msgs = []
    
    import tempfile
    session = get_session()
    review_count = _review_count(session)

    try:
        from fintrack.receipts.processor import (
            parse_dm_receipt,
            parse_edeka_receipt,
            parse_lidl_json,
            parse_ikea_receipt,
        )

        for file in files:
            content = await file.read()
            # SECURITY: Sanitize filename to prevent path traversal
            filename = Path(file.filename).name if file.filename else "unknown"
            ext = Path(filename).suffix.lower()

            if ext not in [".pdf", ".json"]:
                error_msgs.append(f"Ungültiger Typ ({filename})")
                continue

            # 1. Temporary save to parse and determine retailer
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                tmp.write(content)
                tmp_path = Path(tmp.name)

            try:
                parsed = None
                retailer_folder = "unknown"

                # Try parsers to identify retailer
                if ext == ".pdf":
                    # Edeka/Cap check
                    parsed = parse_edeka_receipt(tmp_path)
                    if parsed and parsed.retailer in ["Edeka", "Cap"]:
                        retailer_folder = "edeka"
                    else:
                        # Try dm
                        parsed = parse_dm_receipt(tmp_path)
                        if parsed and parsed.retailer == "dm":
                            retailer_folder = "dm"
                        else:
                            # Try IKEA
                            parsed = parse_ikea_receipt(tmp_path)
                            if parsed and parsed.retailer == "IKEA":
                                retailer_folder = "ikea"
                elif ext == ".json":
                    parsed = parse_lidl_json(tmp_path)
                    if parsed:
                        retailer_folder = "lidl"

                if not parsed:
                    error_msgs.append(f"Format unbekannt: {filename}")
                    continue

                # 2. Save to final destination
                dest_dir = Path("data/receipts") / retailer_folder
                dest_dir.mkdir(parents=True, exist_ok=True)
                
                safe_date = parsed.date.strftime("%Y-%m-%d")
                final_filename = f"{safe_date}_{parsed.retailer.lower()}_{filename}"
                final_path = dest_dir / final_filename
                
                with open(final_path, "wb") as f:
                    f.write(content)

                # 3. Match with transaction
                existing_receipt = session.query(Receipt).filter_by(source_file=final_filename).first()
                if existing_receipt:
                    success_msgs.append(f"Bereits bekannt: {filename}")
                    continue

                # Match logic... (same as before but inside loop)
                from datetime import timedelta
                d_start = parsed.date
                d_end = parsed.date + timedelta(days=7)
                keywords = [parsed.retailer.lower()]
                if parsed.retailer == "Cap": keywords.append("malmsheim")
                
                tx_query = session.query(Transaction).filter(
                    Transaction.date >= d_start,
                    Transaction.date <= d_end,
                    func.abs(Transaction.amount) == abs(parsed.total_amount)
                )
                
                tx_match = None
                candidates = tx_query.all()
                for cand in candidates:
                    if any(k in cand.recipient.lower() or k in (cand.purpose or "").lower() for k in keywords):
                        if not cand.receipt:
                            tx_match = cand
                            break
                
                if tx_match:
                    receipt_record = Receipt(
                        transaction_id=tx_match.id,
                        date=parsed.date,
                        total_amount=parsed.total_amount,
                        retailer=parsed.retailer,
                        source_file=final_filename,
                        payment_method=parsed.payment_method
                    )
                    session.add(receipt_record)
                    session.flush()
                    
                    item_names = []
                    for pi in parsed.items:
                        item = ReceiptItem(
                            receipt_id=receipt_record.id,
                            name=pi.name,
                            quantity=pi.quantity,
                            unit_price=pi.unit_price,
                            total_price=pi.total_price,
                            unit=pi.unit,
                            normalized_price=pi.normalized_price
                        )
                        session.add(item)
                        item_names.append(pi.name)
                    
                    if item_names:
                        tx_match.context = ", ".join(item_names)
                    
                    success_msgs.append(f"{filename} importiert & zugeordnet")
                else:
                    success_msgs.append(f"{filename} importiert (keine Buchung gefunden)")
            finally:
                tmp_path.unlink(missing_ok=True)

        session.commit()
    finally:
        session.close()

    msg = " | ".join(success_msgs)
    err = " | ".join(error_msgs) if error_msgs else None
    
    return templates.TemplateResponse(
        request=request,
        name="import.html",
        context={
            "request": request,
            "success": msg if msg else None,
            "error": err,
            "review_count": _review_count(get_session()),
        },
    )


@app.get("/analytics", response_class=HTMLResponse)
async def analytics_page(
    request: Request,
    item_query: str = "Bircher Müsli",
    child_metric: str = "Windeln",
):
    session = get_session()
    
    # --- 1. Item Trends (General Price-Trend) ---
    # We look for items containing the query
    # and normalize them if they have a recognized unit (g, ml, kg, etc.)
    item_rows = (
        session.query(
            ReceiptItem.name,
            ReceiptItem.unit_price,
            ReceiptItem.normalized_price,
            ReceiptItem.unit,
            Receipt.date,
            Receipt.source_file
        )
        .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
        .filter(ReceiptItem.name.ilike(f"%{item_query}%"))
        .order_by(Receipt.date.asc())
        .all()
    )
    
    # Group by name to show different versions (Adult vs Child Müsli)
    from collections import defaultdict
    trends_data = defaultdict(list)
    for row in item_rows:
        # Determine a "group name" (e.g., "Bircher Müsli 500g")
        group = row.name
        trends_data[group].append({
            "date": row.date.isoformat(),
            "price": float(row.unit_price),
            "norm_price": float(row.normalized_price) if row.normalized_price else None,
            "unit": row.unit
        })

    # --- 2. Child Stats ---
    # Birthdates
    BIRTHTAGS = {
        "Mattis": date(2021, 1, 4),
        "Lucas": date(2023, 6, 22)
    }
    from collections import Counter
    kids_data = {}
    kids_favorites = {}
    
    for kid, bday in BIRTHTAGS.items():
        # Find relevant items (Windeln, Gläschen, etc.)
        # We attribute items to a kid based on purchase date and birthdate
        # Heuristic: Items bought after bday and before the next kid's "prime diaper time"
        # Since they overlap, we'll just show items that match keywords and are in a sensible age range (0-48 months)
        
        if child_metric == "Gläschen":
            search_filter = or_(
                ReceiptItem.name.ilike("%Gläschen%"),
                ReceiptItem.name.ilike("%5M%"),
                ReceiptItem.name.ilike("%6M%"),
                ReceiptItem.name.ilike("%8M%"),
                ReceiptItem.name.ilike("%12M%")
            )
        else:
            search_filter = ReceiptItem.name.ilike(f"%{child_metric}%")

        kid_items = (
            session.query(ReceiptItem.name, ReceiptItem.unit_price, Receipt.date)
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .filter(search_filter)
            .order_by(Receipt.date.asc())
            .all()
        )
        
        points = []
        item_counts = Counter()
        for row in kid_items:
            # Calculate age in months
            age_days = (row.date - bday).days
            age_months = age_days / 30.44
            # Define age range based on metric
            if child_metric == "Gläschen":
                age_range = (4 <= age_months <= 18)
            else:
                age_range = (0 <= age_months <= 48)

            if age_range:
                # Try to extract "Size" for Windeln
                val = None
                if child_metric.lower() == "windeln":
                    # Match size including optional + sign
                    size_match = re.search(r"Gr\.?\s*(\d)(\+)?", row.name)
                    if size_match:
                        val = float(size_match.group(1))
                        if size_match.group(2) == "+":
                            val += 0.5
                            
                        # Pragmatic heuristics for diapers
                        if kid == "Lucas" and age_months < 12 and val >= 5:
                            continue # Infants don't wear size 5-6 (threshold 12m)
                        if kid == "Lucas" and age_months < 6 and val >= 4:
                            continue # Infants don't wear size 4
                        if kid == "Mattis" and age_months > 30 and val <= 3:
                            continue # Toddlers don't wear size 1-3
                    if kid == "Mattis" and age_months >= 36:
                            continue # Mattis stopped wearing diapers at 36 months
                else:
                    # For baby food, extract age stage (5M, 8M, 12M) - CASE SENSITIVE
                    # Avoid ranges like 6-18M (often pacifiers)
                    age_match = re.search(r"(?<!-)\b(\d+)M\b", row.name)
                    if age_match:
                        val = float(age_match.group(1))
                        # Increment favorite counter for Gläschen items
                        # Clean name slightly (remove 5M/8M etc if desired, but 
                        # for now just the raw name is fine)
                        item_counts[row.name] += 1
                    elif "Gläschen" in row.name or "babylove" in row.name or "dmBio" in row.name:
                        # Fallback for search query
                        pass
                
                # Only include baby food if we found a stage (no fallback to price here)
                should_add = False
                if child_metric == "Gläschen":
                    should_add = (val is not None)
                else:
                    should_add = (val is not None or child_metric != "Windeln")

                if should_add:
                    points.append({
                        "age": round(age_months, 1),
                        "value": val if val is not None else float(row.unit_price),
                        "name": row.name,
                        "date": row.date.isoformat()
                    })
        kids_data[kid] = points
        # Save top 10 favorites
        kids_favorites[kid] = item_counts.most_common(10)

    review_count = _review_count(session)
    session.close()

    import json
    return templates.TemplateResponse(
        request=request,
        name="analytics.html",
        context={
            "request": request,
            "trends_json": json.dumps(dict(trends_data)),
            "kids_json": json.dumps(kids_data),
            "kids_favorites_json": json.dumps(kids_favorites),
            "item_query": item_query,
            "child_metric": child_metric,
            "review_count": review_count,
        }
    )

@app.get("/accounts", response_class=HTMLResponse)
async def accounts_overview(request: Request):
    session = get_session()
    statements = session.query(Statement).order_by(Statement.account, Statement.start_date).all()
    
    # Group by account for the plot
    accounts_data = defaultdict(list)
    for s in statements:
        accounts_data[s.account].append({
            "start": s.start_date.isoformat(),
            "end": s.end_date.isoformat(),
            "filename": s.filename
        })
    
    # Also get transaction counts per account
    counts = session.query(Transaction.account, func.count(Transaction.id)).group_by(Transaction.account).all()
    account_counts = {a: c for a, c in counts}
    accounts = sorted([a for a in account_counts.keys() if a])

    # Map formatted names to icons and colors from accounts.yaml
    accounts_config = load_accounts()
    icon_map = {}
    color_map = {}
    for acc in accounts_config:
        fmt_name = format_account_name(acc["owner"], acc["bank"], acc.get("iban"), acc["type"])
        icon_map[fmt_name] = acc.get("icon", "wallet")
        color_map[fmt_name] = acc.get("color", "var(--accent)")

    return templates.TemplateResponse(
        request=request,
        name="accounts.html",
        context={
            "request": request,
            "accounts_data": accounts_data,
            "account_counts": account_counts,
            "account_icons": icon_map,
            "account_colors": color_map,
            "review_count": _review_count(session),
            "accounts": accounts,
            "current_account": None,
        },
    )
