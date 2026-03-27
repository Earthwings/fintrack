# Project Specification: Local AI Finance Tracker (FinTrack)

## 1. Project Overview
FinTrack is a 100% local, privacy-first personal finance application. It parses bank account exports (CSV files from joint and individual accounts), categorizes transactions, and detects anomalies (e.g., business expenses mistakenly booked on a joint account). It uses a hybrid approach: a deterministic rule engine for obvious recurring transactions (~80%) and a local LLM via Ollama for edge cases and anomaly reasoning (~20%).

The primary user interaction happens via a **CLI**. After a pipeline run, the user reviews flagged transactions (anomalies and low-confidence LLM categorizations) and applies manual corrections directly to the database.

## 2. Tech Stack
- **Language:** Python 3.12+
- **Package Management:** `uv` (`pyproject.toml`)
- **Linting & Formatting:** `ruff`
- **Data Processing:** `pandas`
- **Database:** SQLite (via `SQLAlchemy` ORM, sync)
- **Local AI:** `ollama` Python package (default model: `llama3.2:3b`, configurable)
- **Testing:** `pytest`

## 3. Supported Input Formats
The following bank CSV export formats are supported. Each has a dedicated parser that normalizes the data into a standard internal schema:

### 3.1 ING Girokonto (the only currently supported format)
All three files in `data/` are ING exports. Their structure is:

- **Delimiter:** `;`
- **Encoding:** `latin-1` (ISO-8859-1) — ING uses this, not UTF-8
- **Filename pattern:** `Umsatzanzeige_<IBAN-compact>_<YYYYMMDD>.csv`
- **Header block (first ~12 rows, skip before parsing):**
  - Row 1: `Umsatzanzeige;Datei erstellt am: DD.MM.YYYY HH:MM`
  - Rows 2–7: Metadata — `IBAN`, `Kontoname`, `Bank`, `Kunde`, `Zeitraum`, `Saldo`
  - Rows 8–12: Free-text notes (discard)
- **Column row:** Detected by the presence of the literal string `Buchung` in the first cell.

**Two column variants exist** (detected automatically from the header row):

| Column | Joint account (`Girokonto Dennis Miri`) | Individual account (`Girokonto Dennis`) |
|--------|----------------------------------------|------------------------------------------|
| `Buchung` | ✓ | ✓ |
| `Wertstellungsdatum` | ✓ | ✓ |
| `Auftraggeber/Empfänger` | ✓ | ✓ |
| `Buchungstext` | ✓ | ✓ |
| `Notiz` | ✓ | ✗ |
| `Verwendungszweck` | ✓ | ✓ |
| `Saldo` | ✓ | ✓ |
| `Währung` (Saldo) | ✓ | ✓ |
| `Betrag` | ✓ | ✓ |
| `Währung` (Betrag) | ✓ | ✓ |

**`account_type` mapping** (derived from `Kontoname` in the metadata header):
- `"Girokonto Dennis  Miri"` → `'joint'`
- `"Girokonto Dennis"` → `'individual'`

**Amount format:** German locale — thousands separator `.`, decimal separator `,`. Convert via `value.replace('.', '').replace(',', '.')`.

**Date format:** `DD.MM.YYYY`

> **Note:** New bank formats are added by implementing a `BaseParser` subclass. The correct parser is auto-selected based on filename or a header heuristic.

## 4. Core Architecture & Pipeline

### Phase 1: Ingestion
- Read CSV exports using the appropriate bank parser (see §3).
- Standardize columns: `date`, `recipient`, `purpose`, `amount`, `account_type`, `source_file`.
- **Duplicate Detection:** Before inserting, check for existing rows with the same `(date, recipient, amount, account_type)`. Skip duplicates silently and log them.

### Phase 2: Deterministic Filter (~80%)
- A fast, rule-based engine using Regex and string matching against a configurable rule file (`rules.yaml`).
- Known entities (e.g., `"REWE"` → `Groceries`, `"Miete"` → `Rent`, `"Gehalt"` → `Income`) are categorized immediately without LLM intervention.
- Categorized transactions are marked `status = 'auto_categorized'`.
- Unmatched transactions are passed to Phase 3.

### Phase 3: RAG & Few-Shot LLM Categorization (~20%)
- **Retrieval (Memory):** Query the SQLite database for past transactions with a similar `recipient` or `purpose`. Prioritize rows with `status = 'manual_correction'` as the highest-quality context.
- **Prompt Construction:** Build a strict Few-Shot prompt using the retrieved historical rows as context. The prompt instructs the model to return **only** a single category from the predefined list (see §5).
- **LLM Execution:** Send the prompt to the locally running Ollama model via the `ollama` Python package.
- **Status:** Mark as `status = 'llm_categorized'`.
- **Fallback:** If the LLM returns a value not in the predefined category list, mark as `status = 'needs_review'`.

### Phase 4: Anomaly Detection
- Run after categorization, on all transactions of the current import.
- **Heuristics (configurable in `config.yaml`):**
  - Transaction amount > 200 € on the joint account and category is not `Rent`, `Utilities`, `Groceries`, or `Bakery`.
  - Category mismatch: transaction on `joint` account with a category that historically only appears on `individual` accounts.
- Fetches historical context from the DB (e.g., past bookings with same recipient).
- Asks the LLM to reason whether the transaction is anomalous given the context.
- If flagged: set `is_anomaly = True`. The anomaly reason is stored in `anomaly_reason`.

### Phase 5: Output & Review
- Print a summary report to the CLI: total transactions imported, breakdown by `status`, list of anomalies.
- The user reviews anomalies and `needs_review` items via CLI commands (see §6).
- After corrections, the user can re-run Phase 3/4 on `needs_review` items.

## 5. Predefined Category List
The following categories are the only valid values for the `category` field. The LLM is forced to choose from this list:

| Category | Description / Examples |
|----------|------------------------|
| `Income` | Salary (Bosch), Kindergeld (sub-label `Child Benefits`), tax refunds from Finanzamt |
| `Rent` | Monthly rent / Miete |
| `Utilities` | Electricity (Octopus, eprimo, Netze BW), water, internet |
| `Groceries` | Supermarkets: REWE, ALDI, EDEKA, Lidl, CAP Markt, Spar, dm, DM-Drogerie |
| `Bakery` | Bread, rolls, pretzels from bakeries: Troelsch, Sehne Backwaren, Café Mayer, Bäckerhaus Veit, Konditorei Stein |
| `Dining` | Restaurants, cafés, fast food, canteen (Eurest) |
| `Transport` | Fuel, public transport, parking (Parkster), car maintenance, TÜV, ÖPNV |
| `Health` | Pharmacy (Shop Apotheke), doctor, health insurance |
| `Insurance` | Alte Leipziger Lebensversicherung, liability, household contents |
| `Memberships` | ADAC, clubs, associations, annual memberships |
| `Subscriptions` | Streaming, software, cloud (Google One, Google Cloud, sim.de/Drillisch), hosting (goneo) |
| `Shopping` | Amazon, eBay, clothing, household goods, DHL shipping |
| `Travel` | Hotels, flights, camping (Camping-Aach, Adriacamps), vacation activities — use `trip_tag` for per-trip grouping (see §8) |
| `Taxes` | Payments to / refunds from Finanzamt Leonberg |
| `Savings & Investments` | Transfers to savings accounts, ETF purchases |
| `Transfers` | Money moved between own accounts (incl. accounts without imported statements, e.g. Tagesgeld, broker) or regular household allowance transfers between Dennis and Miriam |
| `Other` | Bank fees (ING Entgelt), unclassifiable transactions |

### 5.1 Sub-labels
Some categories support an optional **sub-label** to add granularity without multiplying top-level categories:

| Category | Sub-label | Use case |
|----------|-----------|----------|
| `Income` | `Child Benefits` | Kindergeld from Bundesagentur für Arbeit (510–518 €/month) |
| `Income` | `Tax Refund` | Gutschrift from Finanzamt |
| `Transfers` | `Household Allowance` | Monthly 1.750 € transfers between Dennis ↔ Miriam |
| `Transfers` | `Own Account` | Transfer to own account for which no CSV is available |

### 5.2 Trip Tagging (Travel)
For `Travel` transactions, an optional **`trip_tag`** (free-text string) groups all bookings belonging to the same trip:
- Example: all camping fees, groceries at destination, and activities for `"Camping Aach Juli 2025"` get `trip_tag = 'Camping Aach Juli 2025'`.
- The Web UI (§7) shows per-trip cost summaries when a `trip_tag` is set.
- The LLM does **not** assign trip tags — this is always a manual user action via CLI or Web UI.

## 6. CLI Interface
The main entrypoint is `python -m fintrack` (or `uv run fintrack`).

| Command | Description |
|---------|-------------|
| `fintrack import <file.csv>` | Run the full pipeline (Phase 1–5) on a CSV file |
| `fintrack import data/` | Import all CSVs in a directory (skips already-imported files) |
| `fintrack review` | Interactively review all `needs_review` and `is_anomaly` transactions |
| `fintrack categorize <id> <category>` | Manually set category for a transaction; marks it as `manual_correction` |
| `fintrack report [--month YYYY-MM]` | Print a spending summary by category for a given month |
| `fintrack rules list` | List all active deterministic rules |
| `fintrack serve [--port 8000]` | Start the Web UI server |

## 7. Web Interface

In addition to the CLI, FinTrack provides a **browser-based Web UI** so that the user can review and categorize transactions from an Android smartphone in the local Wi-Fi network.

### 7.1 Technology
- **Backend:** `FastAPI` with `uvicorn` as ASGI server
- **Frontend:** Server-rendered HTML (via `Jinja2` templates) + minimal vanilla JS. No heavy JS framework.
- **Responsive Layout:** CSS must be mobile-first (works comfortably on a ~390px viewport).
- **Launch:** `fintrack serve --host 0.0.0.0 --port 8000` — the server binds to all interfaces so a phone in the same LAN can connect via `http://<machine-ip>:8000`.
- **Authentication:** None (local LAN only, out of scope for v1).

### 7.2 Pages

| Route | Description |
|-------|-------------|
| `GET /` | Dashboard: monthly spending overview, count of items needing review |
| `GET /transactions` | Paginated transaction list; filterable by month, account, category, status |
| `GET /review` | List of all `needs_review` and `is_anomaly = True` transactions |
| `POST /transactions/{id}/categorize` | Set category + `manual_correction` status (form submission) |
| `GET /report/{year}/{month}` | Spending breakdown by category for a month (chart + table) |
| `POST /import` | Upload a CSV file and trigger the import pipeline |

### 7.3 User Experience Walkthrough

#### Dashboard (`/`)
The landing page shows at a glance:
- Current month's total spending (joint + individual combined)
- A horizontal bar chart: spending broken down by category
- A prominent badge: *„N Buchungen warten auf Review"* — tapping it goes directly to `/review`
- Quick-links to the current month's report and the import page

#### Review Page (`/review`) — primary smartphone use case
Shows all transactions with `status = 'needs_review'` or `is_anomaly = True` as scrollable cards:

```
┌──────────────────────────────────────┐
│ 24.03.2026              -403,99 €    │
│ Bargeldauszahlung VISA · Fiss (AT)   │
│ ⚠ Anomalie: Bargeld im Ausland       │
│                                      │
│ Kategorie:  [ Travel           ▼ ]   │
│ Sub-label:  [ –                ▼ ]   │
│ Trip-Tag:   [ Skiurlaub Fiss 2026  ] │
│                                      │
│              [ ✓ Speichern ]         │
└──────────────────────────────────────┘
```

- **Kategorie** = `<select>` aus der Kategorienliste (§5)
- **Sub-label** = `<select>` der zur Kategorie passenden Sub-labels (§5.1); wird ausgeblendet wenn keine Sub-labels für die gewählte Kategorie existieren
- **Trip-Tag** = Freitextfeld (nur sichtbar wenn Kategorie = `Travel`); Autocomplete auf bereits verwendete Tags
- Nach dem Speichern: nächste Karte rutscht automatisch nach oben

#### Transaktionsliste (`/transactions`)
Paginated table mit Filterzeile oben (Monat, Konto, Kategorie, Status). Jede Zeile hat ein Stift-Icon → öffnet dieselbe Card-Ansicht wie auf der Review-Seite.

#### Monatsbericht (`/report/2026/03`)
- Tabelle: Kategorie | Anzahl | Summe | Anteil %
- Balkendiagramm nach Kategorie
- Abschnitt „Urlaube": alle `trip_tag`-Werte des Monats mit Gesamtkosten

#### CSV Import (`/import`)
- Datei-Upload-Feld (drag & drop oder Datei wählen)
- Nach dem Upload: Import läuft, Redirect auf Review-Seite mit allen neuen `needs_review`-Buchungen
- Erfolgsmeldung: „47 Buchungen importiert · 12 bereits bekannt (übersprungen) · 8 warten auf Review"

#### Nicht in v1 enthalten
- Manuelle Erfassung von Buchungen
- Bearbeitung von `rules.yaml` im Browser
- Login / Authentifizierung (LAN-only)

## 8. Database Schema
A single SQLite database (`fintrack.db`) managed via SQLAlchemy (synchronous).

**Table: `transactions`**

| Column | Type | Notes |
|--------|------|-------|
| `id` | Integer | Primary Key, auto-increment |
| `date` | Date | Transaction date |
| `recipient` | String | Counterparty name |
| `purpose` | String | Verwendungszweck / reference text |
| `amount` | Numeric(10,2) | Positive = income, Negative = expense |
| `currency` | String(3) | ISO 4217, default `'EUR'` |
| `account_type` | String | `'joint'` or `'individual'` |
| `source_file` | String | Filename of the originating CSV |
| `raw_purpose` | String | Raw `Verwendungszweck` value before any normalization (for LLM context) |
| `category` | String | See §5; nullable until set |
| `sub_label` | String | Optional sub-label within a category (see §5.1); nullable |
| `trip_tag` | String | Optional free-text trip identifier for `Travel` transactions (see §5.2); nullable |
| `is_anomaly` | Boolean | Default `False` |
| `anomaly_reason` | String | LLM reasoning text; nullable |
| `status` | String | `'auto_categorized'`, `'llm_categorized'`, `'manual_correction'`, `'needs_review'` |
| `created_at` | DateTime | Timestamp of DB insertion |

**Unique Constraint:** `(date, recipient, amount, account_type)` — prevents duplicate imports.

## 9. Configuration
All tuneable parameters live in a `config.yaml` file at the project root (committed as `config.yaml.example`, gitignored as `config.yaml`).

```yaml
ollama:
  model: "llama3.2:3b"
  base_url: "http://localhost:11434"

anomaly_detection:
  joint_account_threshold_eur: 200

database:
  path: "fintrack.db"

web:
  host: "0.0.0.0"
  port: 8000
```

## 10. Development Guidelines
- **Determinism First:** Prioritize rule-based logic over LLM. Only invoke Ollama when no rule matches.
- **Simplicity:** Keep the SQLAlchemy usage minimal. Avoid repository-pattern overhead; direct session usage is fine.
- **Prompt Engineering:** Prompts must be strict. Always end with a line like `"Respond with only the category name. Do not explain."` to prevent the 3B model from generating conversational filler.
- **Error Handling:** Wrap all Ollama calls in try/except. On connection failure or timeout, mark the transaction as `status = 'needs_review'` instead of crashing.
- **Testing:** Unit-test the deterministic rule engine and parsers with `pytest`. LLM-dependent code uses mock responses in tests.
- **No secrets in code:** DB path and Ollama URL are always read from `config.yaml`, never hardcoded.