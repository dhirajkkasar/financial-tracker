# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Financial Portfolio Tracker — Claude Context

## Project Overview
Personal, local-first portfolio tracker for one household (multiple PAN-identified members — see Members).
- **Backend:** Python 3.11+ FastAPI + SQLAlchemy + Alembic (`backend/`)
- **Frontend:** Next.js App Router + Recharts + axios (`frontend/`)
- **DB:** SQLite locally → PostgreSQL in cloud (one `DATABASE_URL` env var switches)

---

## Commands

### Backend
```bash
cd backend

# Install dependencies (uses uv lockfile — recommended)
uv sync --all-extras

# Run dev server. Startup (lifespan in main.py): seeds interest rates, auto-matures past-due
# FDs/RDs. EPF backfill only when EPF_AUTOFILL_ON_STARTUP=1. Prices + snapshots on the hourly schedule (INBOX_SYNC_ENABLED=1).
# Each step is wrapped in try/except — a failure logs a warning and the server still boots.
uvicorn app.main:app --reload

# Migrations (not run on startup)
uv run alembic upgrade head
```

### CLI (requires server running at localhost:8000)
```bash
cd backend

# fintrack is the installed entry point (registered via pyproject.toml [project.scripts])
# Available after: uv sync --all-extras

# First-time setup wizard (empty DB only — guides through all asset types interactively)
fintrack quick-start

# Member management (must exist before any import)
fintrack add-member --pan ABCDE1234F --member-name "Asha"

# All import commands require --pan (resolved to member_id via GET /api/members)
fintrack import ppf <file> --pan ABCDE1234F
fintrack import epf <file> --pan ABCDE1234F
fintrack import cas <file> --pan ABCDE1234F
fintrack import nps <file> --pan ABCDE1234F
fintrack import zerodha <file> --pan ABCDE1234F

# US brokers: USD/INR rates come from SBI unless --exchange-rates is given
fintrack import fidelity-lots --open <open_lots.csv> --closed <closed_lots.csv> --ticker AMZN --pan ABCDE1234F
fintrack import ibkr <flex_trades.csv> --pan ABCDE1234F
#   --exchange-rates '{"2025-03": 86.5}'   # a rate given here wins

# ITR preparation (per PAN, per FY)
fintrack itr prepare --pan ABCDE1234F --fy 2025-26
fintrack itr prefill --pan ABCDE1234F --fy 2025-26 --file <pre-filled.json>
fintrack itr form16 --pan ABCDE1234F --fy 2025-26 --file <form16.pdf>
fintrack itr import-filed --pan ABCDE1234F --file <filed.json>   # seeds later years
fintrack itr check --pan ABCDE1234F --fy 2025-26      # what is still missing
fintrack itr assemble --pan ABCDE1234F --fy 2025-26   # returns the draft (buckets, regime comparison)
fintrack itr generate --pan ABCDE1234F --fy 2025-26   # build + validate the AY JSON (--confirm: open differences)
fintrack itr revise --pan ABCDE1234F --fy 2025-26     # copy of a filed return, to correct
fintrack itr download --pan ABCDE1234F --fy 2025-26 --out itr.json

fintrack inbox setup                 # statements mailbox; also: inbox check [--dry-run], waiting, approve, dismiss, test, list, identify
fintrack fetch-corp-actions          # NSE bonus/split/dividend
fintrack refresh-prices
fintrack snapshot
```
Full command surface: `fintrack --help` (and `fintrack <cmd> --help`) — `build_parser()` in `cli.py` is the source of truth.

### Backend (tests)
```bash
cd backend

# Run all tests (use uv run — bare pytest/python/python3 are not on PATH)
uv run pytest

# Run a single test file
uv run pytest tests/unit/test_fd_engine.py

# Run a single test by name
uv run pytest tests/unit/test_fd_engine.py::test_function_name -v

# Run only unit or integration tests
uv run pytest tests/unit/
uv run pytest tests/integration/

# Smoke tests (real PDFs/CSVs in tests/fixtures, real network) — excluded by default
uv run pytest -m smoke
```
- Coverage is **on by default** (`addopts` in `pyproject.toml`); pass `--no-cov` for a fast single-test loop
- `addopts` also sets `-m 'not smoke'`; `tests/smoke/` skips itself when the private fixture files are absent

### Frontend
```bash
cd frontend

npm install
npm run dev       # dev server at http://localhost:3000
npm run build     # production build
npm run lint      # ESLint
```

### Docker (production / single-container)
Commands are in `README.md`. The non-obvious parts:
- One container: the frontend is compiled to static files and served by FastAPI from `/frontend_static` — no separate frontend server, same origin
- `NEXT_PUBLIC_API_URL` is baked in **at build time** as `/api` (relative) — changing it needs a rebuild with `--build-arg`, not an env var at run time
- Migrations do not run on start; `alembic upgrade head` is a separate `docker run`

### Environment Variables
- **Backend** (`backend/.env`): always read `DATABASE_URL` from here before querying the DB directly — several stray `.db` files sit in the repo and backend dir, so guessing picks the wrong one
- **Frontend** (`frontend/.env.local`): `NEXT_PUBLIC_API_URL=http://localhost:8000`
- Everything the code reads: `DATABASE_URL`, `API_TOKEN`, `CORS_ORIGINS`, `ALLOW_MANUAL_ENTRY`, `EPF_AUTOFILL_ON_STARTUP`, `INBOX_SYNC_ENABLED` (hourly schedule + Mac notifications; the login agent sets it), `ITR_ARCHIVE_DIR` (also keep generated/filed ITR JSONs as files; unset = off), `GOOGLE_CLIENT_ID`/`_SECRET`, and `PORTFOLIO_API` (CLI target, default `localhost:8000`)
- `API_TOKEN` unset or left as `changeme` = **auth disabled** (dev mode), logged as a warning on each request

## Authoritative Docs
| File | Authority |
|---|---|
| `CONTEXT.md` | Domain glossary — the vocabulary for assets, imports, ITR. Implementation details never go here |
| `docs/taxation_rules.md` | Indian capital-gains rules the tax module encodes (source for `config/tax_rates/*.yaml`) |
| `docs/superpowers/specs/` | Per-feature design docs (`YYYY-MM-DD-<feature>-design.md`) |
| `docs/superpowers/plans/` | Per-feature implementation plans, including phase status |
| `README.md` | Features, using the app, setup, statement-download steps per provider, full CLI reference |
| `http://localhost:8000/docs` | Live API contract (FastAPI OpenAPI) — the only authority on routes |

---

## Critical Architecture Decisions

### CLI (`cli.py`)
- Thin HTTP client over the REST API — all logic lives in services, not the CLI
- Server must be running (`uvicorn app.main:app --reload`) before any CLI command
- Covers: imports (PPF/EPF/CAS/NPS/Zerodha/Fidelity/IBKR), manual asset + txn entry, ITR preparation,
  price refresh, corp actions, snapshot, backup, goal management
- Never add business logic to `cli.py`; add an API endpoint and call it from the CLI

### Monetary Amounts
- **DB:** Signed integers in **paise** (1 INR = 100 paise)
  - Negative = outflow: `BUY`, `SIP`, `CONTRIBUTION`, `VEST`, `SWITCH_IN`, `BILLING`
  - Positive = inflow: `SELL`, `REDEMPTION`, `DIVIDEND`, `INTEREST`, `WITHDRAWAL`, `BONUS`, `SWITCH_OUT`
- **API:** Decimal INR (schema layer converts to/from paise — never expose raw paise to frontend)

### Transaction Deduplication (`txn_id`)
Use native IDs from source systems where available; fall back to SHA-256 hash:

| Source | `txn_id` Strategy |
|---|---|
| Zerodha tradebook CSV and contract note PDF | `zerodha_v2_<trade_id>_<date>_<side>`: exchanges use a number again on other days. Rows stored as `zerodha_<trade_id>` are recognised by `former_txn_id` + date + type |
| NSDL NPS CSV | Native transaction reference number |
| CAS PDF (CAMS/KFintech) | `cas_v2_` + `SHA256(folio + date + amount_paise + units + kind + occurrence)` — **no description, name or ISIN**; fund houses reword those (see CAS Import) |
| IBKR Flex Trades CSV | Native `ibkr_<TradeID>`; `SHA256(row)[:16]` only when TradeID is absent |
| Fidelity open lots CSV | `SHA256(prefix + ticker + acq_date + quantity + …)` — **includes quantity** (snapshot-replace; see US Stock Lot Matching) |
| Fidelity closed lots CSV | `SHA256(prefix + ticker + acq_date + sale_date + quantity)` |
| Manual entry (FD, PPF, EPF, Gold, Real Estate) | `SHA256(asset_id + date + amount_paise + type + user_ref_if_any)` |

Hash must be **stable across re-imports** — never include internal DB IDs in the hash.

### Members
- `members` table: PAN-identified household members (`id`, `pan`, `name`, `is_default`, `created_at`)
- `member_id` FK on `assets`, `important_data`, `portfolio_snapshots` (NOT NULL)
- **API:** `GET /api/members`, `POST /api/members` (PAN validated, 409 on duplicate)
- Most list endpoints accept optional `?member_ids=1,2` (comma-separated); omit = all members
- Tax endpoints (`/api/tax/summary`, `/api/tax/unrealised`, `/api/tax/harvest-opportunities`) require `?member_id=<id>` (single, per-PAN)
- Snapshots are stored per-member; listing returns date-aggregated totals
- **CLI:** `add-member --pan ABCDE1234F --member-name "Asha"`; all import commands require `--pan <PAN>`; `resolve_or_create_member(pan)` looks up via `GET /api/members` and prompts for a name to create one if not found
- **Frontend:** one global `MemberSelector` in the top bar (persisted to localStorage), never on a page of its own; hidden where figures do not follow it (`NO_MEMBER_FILTER` in `constants/index.ts`: goals use everyone's holdings, tax and ITR have their own one-PAN picker, kept in `?member=`). The Net Worth chart follows it too (`GET /api/snapshots?member_ids=`)

### Asset Types
`STOCK_IN`, `STOCK_US`, `MF`, `FD`, `RD`, `PPF`, `EPF`, `NPS`, `GOLD`, `SGB`, `REAL_ESTATE`, `RSU`

### Transaction Types
`BUY`, `SELL`, `SIP`, `REDEMPTION`, `DIVIDEND`, `INTEREST`, `CONTRIBUTION`, `WITHDRAWAL`, `SWITCH_IN`, `SWITCH_OUT`, `BONUS`, `SPLIT`, `VEST`, `TRANSFER`, `BILLING`

- `SPLIT` → excluded from XIRR calculations
- `BILLING` → NPS account/fund-management fees. Excluded from XIRR (`engine/returns.py`): an internal fee drag, not an investor cashflow
- `VEST` → RSU vesting event (treated as `STOCK_US`); perquisite tax noted in `notes` field
- `TRANSFER` → EPF withdrawal/transfer out (Claim: Against PARA 57(1)); positive amount (inflow)

### SGBs
Stored as `SGB` so tax applies the bond rules (12-month term, slab-taxed INTEREST, exempt redemption),
but **reported as `GOLD`**: `_REPORTED_AS` in `portfolio_returns_service.py` folds them into the Gold
row, page, gainers and snapshots, and the frontend label is "Gold".

### RSUs
`RSU` exists in the `AssetType` enum **and has its own returns + tax strategies, but nothing
creates assets with it** — resolve this contradiction in favour of the writers:
- Both `fintrack add rsu` and the Fidelity importers create the asset as **`STOCK_US`**
- Transaction type `VEST` (distinct from `BUY`) is what preserves vesting history
- So `RSUStrategy` / `RSUTaxGainsStrategy` are reachable only for a hand-made `RSU` asset.
  Treat `STOCK_US` + `VEST` as the live path and don't assume RSU holdings route through them
- Perquisite tax at vest (income tax on FMV) lives in the `notes` field only — no tax module for it

### CAS Import (mutual funds)
Statements overlap, get reworded and rename funds; importing any of them, in any order, must
never double a holding. What makes that hold:
- **Signs, not words, decide direction** (`cas_importer.py`): units in brackets are a reduction
  whatever the description says. Each row is checked against the printed running balance; a
  fund that does not add up produces a warning in the preview
- **Rows stored under pre-`cas_v2_` IDs** are matched on date + units + amount
  (`services/imports/cas_reconciler.py`), and commit rewrites them in place (`ImportResult.superseded`)
- **Fund identity:** ISIN → AMFI scheme code (survives an ISIN change) → name, and only within the
  member. Folios of another PAN are left out; a statement wholly of another PAN is a 422
- **Face-value change** (`SPLIT`): stored units are always in *today's* units; earlier rows are
  rescaled once, when the change first arrives (`_FaceValueChanges`)
- **Segregated units** are `BONUS` at zero cost (the main fund keeps the cost); a **reinvested
  dividend** is a `BUY` plus a matching `DIVIDEND`, so it is not counted as new money

### CDSL Import
`CDSLImporter` (source `cdsl`) reads the monthly eCAS from its PDF tables; the page text mixes two languages and is used only
for period and PAN. Fund rows follow the CAS rules above, with IDs `cdsl_v1_`.
- **CDSL and CAMS bring the same purchases, dated some days apart.** `_match_nearby()` in `cas_reconciler.py` pairs them on fund, units and
  amount within `MAX_DAYS_APART`. CAMS wins on dates: it rewrites a CDSL row in place; CDSL never changes a CAMS row
- Only purchases have been seen in a real statement. Any other row is read, but is a warning, so the file waits
- **Demat units are compared, never imported** (`demat_differences()` in `services/inbox/checks.py`; no trade price is printed). A difference
  is a note on the inbox file and does not hold up the funds. Matching is by ISIN, or its first 9 characters after a face-value change

### MF Central Import
`MFCentralImporter` (source `mfcentral`, IDs `mfc_v1_`) reads the CAS that MF Central sends to members without a demat account:
monthly with transactions, half-yearly with holdings only (two layouts). It covers both registrars, so funds bought through MFU
too. It follows the CDSL rules: `SECONDARY` in `cas_reconciler.py` lists the statements CAMS corrects and that never correct a row.
- Amounts may differ by the stamp duty (0.005%): MF Central prints a reinvested dividend gross, CAMS net
- MFU's own CoTS (password: PAN in lower case) is recognised but not imported

### Contract Notes (`contract_note_importer.py`)
A shared core with one reader per broker (Zerodha so far). Note and tradebook are the same source `zerodha`, as PDF and CSV, and share
trade numbers, so a trade in both has one ID (`trade_ids()`). Notes come by mailbox only: they are locked with the PAN.
- A doubt is a warning, so the file waits: totals per ISIN that differ from the trades, F&O, the same share bought and sold in a day, brokerage, a remark
- `trade_reconciler.py` warns when an equal trade is stored under another number, for both formats
- A new broker needs a real sample: a class, its line in `_pdf_kind()`, its signing domain. Until then the kind is `contract_note` and waits.
  Tests make up their notes (`tests/contract_notes.py`)

### Corporate Actions
Bonus, split and dividend rows are recognised by holding + kind + ex-date (`_recorded()`), not by `txn_id`: the ID holds the ISIN
of the time, and an ISIN can be corrected or change with a split. A split rescales every earlier row, bonus shares included.

### NPS Import
Scheme names, codes and plans (POP / DIRECT) all change over time. A holding is identified by **fund manager + scheme
letter + tier** (`scheme_key()` in `services/imports/nps_reconciler.py`; the `SMxxx` code prefix wins over the name).
- A move to another plan stays one asset (keeps goals and history) and takes the new name, which finds that plan's NAV
- Rows stored under an earlier scheme name are matched on date + type + units, so re-imports never double
- CSV and PDF are the same source `nps`: `nps_pdf_importer.py` turns both PDF table layouts into the CSV's rows
- Rows not understood, and schemes whose rows do not reach the printed closing units, are preview warnings

### FD Advice Import
HDFC, ICICI and SBI cumulative advices (`fd_advice_importer.py`, sources `hdfc_fd` / `icici_fd` / `sbi_fd`). `fd_reconciler.py` matches a
stored FD on member + bank + principal + start date, so one entered by hand is not doubled. Where they disagree the bank
wins: the preview warns, and commit corrects the FD, reopening it if only a wrong maturity date had closed it.

### EPF Passbook Import
`EPFPDFImporter` reads page 1. Since 2026 a contribution wraps over three lines with a YYYYMM due month; `_join_wrapped()` turns it into
the earlier one-line form, so the IDs stay the same. Never put real passbook figures in code or tests (`tests/epf_passbooks.py` makes them up).
- Rows are checked against the printed totals and closing balance, then the tracker is (`balance_differences()` in `epf_reconciler.py`): any
  difference is a warning. Interest stored after an early printing of the same year is not one
- EPFO does not always list TDS: a shortfall in the employee balance alone, up to 20% of its interest, is recorded as `TDS Deduction` with a note

### Typing and Uploading by Hand (`services/entry_rules.py`)
What the mailbox can import comes only by email. Enforced in the API, so no client can skip it; `EntryRules` is the one place for the rule.
- **Typed entries** (POST/PUT/DELETE on assets, transactions, valuations, fd-detail): 403 for types with a statement (stocks, MF, NPS, EPF, PPF,
  gold ETFs, FDs of HDFC/ICICI/SBI). Others are 409 `CONFIRMATION_NEEDED` with the risk, until sent with `?confirm=true`
- **Uploads:** 403 once the mailbox is set up. `FileImportService` tries a file on a copy
  (`services/imports/trial.py`, shared with the inbox check) and returns `risks`; commit needs `?accept_risks=true` if there are any
- A new asset type belongs in `_STATEMENT` or `_RISK`. `ALLOW_MANUAL_ENTRY=1` turns the typing and upload rules off for a repair; the test suite sets it

### Family Info (`/personal-info`, `important_data`)
A calm reference the family can read: what exists and where, never steps, "how to claim" or passwords.
- A card has a category, a name, free `fields` and an owner; `member_id` null = shared by the household. `PUT` changes only what is sent, null empties
- Kinds, sections and suggested fields are generic and live in `frontend/constants/familyInfo.ts`. The repo is public: household values stay in the DB
- `GET /api/important-data/gaps` (`engine/family_info.py`): active holdings no card mentions. A new asset type needs a rule in `_need()`

### Import Batches and Undo
Every commit writes an `import_batches` row plus one `import_changes` row per stored row it changed
(before/after), in the same database transaction. `POST /api/import/batches/{id}/undo` puts them back.
- `ChangeTracker` (`repositories/row_changes.py`) watches the session's flushes, so writes by
  post-processors and corporate actions are recorded too. **Bulk `query.update()/delete()` bypass it**,
  and a new per-asset table must be added to its `_TABLES`
- **Nothing called during an import may commit**: it would split the import and its record
- Undo is a 409, changing nothing, if a later import touched the same holdings or a row was edited since

### Statements Inbox (`services/inbox/`)
Reads a Gmail account that holds only statements, over IMAP with an app password.
- **Read-only:** the mailbox is opened with `readonly=True` and fetched with `BODY.PEEK`
- **Secrets live in the macOS Keychain** (`ISecretStore`), entered with `fintrack inbox setup`. Never in the DB,
  `.env`, logs, error messages or API responses. `keyring` is a macOS-only dependency
- **Trust is Gmail's own DKIM result**, the first `Authentication-Results` header only (`dkim_domains()`), never `From`.
  Mail the account sends to itself is unsigned; it is trusted because Gmail has it under Sent (`sent_from_here`)
- **Providers** whose DKIM signature is trusted: `PROVIDER_DOMAINS` in `message.py`. Household addresses (`member_addresses`) are
  compared after `mailbox()` normalises Gmail spellings (dots, `+tag`, googlemail.com)
- **Files** are PDF and CSV attachments, also inside attached `.eml`s, plus Paasa's order emails, whose text becomes a `.txt` file (`ORDER_EMAIL`)
- `identify.py` decides kind (from content, never file name) and member: PAN or the password that opened it, then the
  printed holder name, then a name in the subject (household emails only), then the email address. Unclear means wait. Nominees are members too, so a bare name proves nothing
- A kind outside `IMPORTABLE` waits with "format not supported yet"; add it there when its importer exists
- **Check now** (`check_service.py`, `POST /api/inbox/check?dry_run=`): every file is first imported into an in-memory copy
  of the database (`Workspace.copy()`). Any importer warning, or a printed closing balance the tracker does not reach, makes
  it wait. Only a clean file is then imported for real, after one backup (`inbox-backups/`, last six kept)
- Put information in `ImportResult.notices` and doubts in `.warnings`: **a warning stops automatic saving**
- `inbox_files` has one row per file. Waiting ones are tried again at each check; an email is finished once none of its files wait
- A file that waits because of another one (`trial.balances_differ`: a balance, a shrinking Fidelity lot, a Paasa snapshot) is tried
  again in the same check once another file was saved, so the order emails arrive in does not matter
- **Missing statements** (`expected.py`, `GET /api/inbox/missing`): a monthly source (`MONTHLY`) a member has had before, with nothing for 35 days.
  `POST /api/inbox/missing/later` (`statement_reminders`) puts one off until next month
- Inbox and schedule times are local; import batch times are UTC and sent with `Z`
- Tests override `get_secret_store`, `get_mailbox`, `get_backup`, `get_notifier` and `get_summary_sender` (`tests/inbox_fakes.py`, `tests/integration/test_inbox_check.py`)

### Schedule, Summary Email and Notifications
Only with `INBOX_SYNC_ENABLED=1`, which `backend/scripts/login_agent.sh` (a launchd agent, started at login) sets together with
`EPF_AUTOFILL_ON_STARTUP=1`. Tests and a development server never run them.
- **Hourly tick** (`_hourly_schedule()` in `main.py` → `build_scheduler()` in `dependencies.py` → `services/scheduler.py`). What is due
  comes from `job_runs`, so a Mac asleep only delays work: `prices` (refresh + snapshot) when the last success is a day old,
  `statements` from the 20th when there was none since the last 20th. A failure is recorded and tried at the next tick
- **`backup`** (Google Drive, `backup.py`) is due when a check or an import batch is newer than the start of the last good backup, so Check now and
  files approved later are covered. A failure waits a day. Only when `is_set_up()` (signed in once with `fintrack backup`, SQLite), and always
  through `backup_unattended()`: the interactive path opens a browser or exits, which would hang or kill the schedule
- **Check now** (`POST /api/inbox/check`, not a dry run) runs through the scheduler, so it counts as the month's check. Any check that
  saves takes a snapshot (`after_save`)
- **Summary email** (`services/inbox/summary.py`): sent after every real check (`_check_with_email()` in `dependencies.py`), by the
  schedule or by Check now: each press sends one, a dry run none. It goes to the default member's first address over SMTP with the app
  password. Names FDs by bank and files by kind; `_safe()` masks PANs and long numbers. A send that fails does not fail the check
  - `summary_view.py` renders one `Report` as plain text and as HTML (tables and inline styles: mail programs drop the rest). No amount in the
    subject. The goal bar is the Overview page's `GoalsProgress`; change both together
- **Mac notification** (`services/notifier.py`, `osascript` with the text as arguments): only for a waiting file, a missing statement
  or a failed scheduled run
- **EPF auto-fill** runs at startup, with the daily prices and after a saving check. It repeats the last month's contributions; those rows are
  estimates (`lot_id` starts with `auto-`) and are made again when a passbook confirms other amounts. `epf_reconciler.py` lets a passbook row
  take the place of a stored contribution of the same month and share, and the IDs match when the amounts do

### US Stock Lot Matching (Fidelity)
Fidelity lot CSVs carry a per-row `acquisition_date`, enabling specific-lot tax accounting
instead of FIFO. Two importers in `importers/fidelity_lots_importer.py`:

| Importer | Source | Emits |
|---|---|---|
| `FidelityOpenLotsImporter` | `fidelity_open` | one BUY per surviving lot (a **holdings snapshot**, not history) |
| `FidelityClosedLotsImporter` | `fidelity_closed` | the BUY + SELL pair for each closed lot |

**`fidelity_open` is snapshot-replace, not append** — the distinguishing behaviour of this
importer. `txn_id` deliberately **includes quantity** (`SHA-256(prefix|ticker|acq_date|qty|…)`),
so a part-sold lot hashes differently on the next export. `ImportOrchestrator.commit()`
therefore prunes previously imported `fidelity_open_*` rows for that ticker which are absent
from the new snapshot. Re-importing an unchanged export is still a 0-row no-op.

**Lot matching:** `match_lots()` in `engine/lot_engine.py` uses `sell.lot_id` for a specific-lot
match when set and found; otherwise it falls back to FIFO with a warning log.

### US Trades: Rates, Ticker, Shrinking Lots (`services/imports/us_trades.py`)
`complete_inputs()` fills in what Fidelity and IBKR files leave out, before the importer runs. Anything given by the user wins.
- **Rate:** `SbiMonthlyRates` (`services/sbi_rates.py`): SBI TT buying rate last published in the month before the trade, from the public archive
  in `foreign_market_data.py`. None within 7 days of that month's end, or a month not over yet: the file waits. Never fall back to another month
- **Ticker** (Fidelity): from the email subject, else the only Fidelity holding. A ticker not held yet is a warning
- **Share source** (closed lots): from the stored lots; only an unknown one is a warning
- **Each sold portion is a lot of its own** (closed lots get their own `lot_id`), so a sale keeps its cost; vests are told apart by acquisition date + cost per share
- **A lot may only shrink by what was sold from it** since the last snapshot (`compare_lots()`); otherwise the open lots file waits for the
  closed one. `result.needs_another_file` makes the inbox check try it again after other files were saved
- Tests are offline: `conftest.py` makes `usd_rates` fail, and tests that need rates replace it

### Paasa Import (`importers/paasa_importer.py`)
A US account whose trades IBKR carries out. No statement has transactions:
- **Each "order executed" email is one trade** (source `paasa_order`, IDs `paasa_`). `message.py` turns the email's text into a `.txt`
  file (`ORDER_EMAIL`), forwarded or sent by Paasa itself. The fill time is IST; the trade date is New York's. SBI rate, as IBKR
- **The weekly snapshot** (source `paasa`) is never imported: `account_differences()` compares it with the `paasa_` rows only, and a
  difference is a note saying an order email is missing. VOO/NVDA bought through Paasa share the asset with IBKR's

### IBKR Import
`IBKRTradesImporter` reads the Activity Flex Query **Trades** CSV — the only supported IBKR
report. Scope and conventions are in `CONTEXT.md`; the constraints that bite:
- Only `ExchTrade` rows on `STK` assets. Everything else is skipped with a warning
- The broker's own `FXRateToBase` column is **ignored** — conversion uses the user-supplied
  monthly USD/INR map, same as Fidelity (see US Trades). A month without a rate blocks preview
- `Buy/Sell` decides direction; the Quantity sign is only a fallback
- Out of scope in v1: dividends, withholding tax, options, grants, non-USD `CurrencyPrimary`

### Returns Engine — Asset Type Routing
Returns are computed via the **strategy pattern** (`services/returns/strategies/`). Each asset type has a leaf strategy class. The routing table below reflects the strategy hierarchy:

```
MARKET_BASED  = STOCK_IN, STOCK_US, MF, RSU, GOLD, SGB, NPS
                → current_value = total_units × price_cache NAV
                → stcg_days: ClassVar on the strategy, passed to lot_engine. MFStrategy
                  resolves it per-lot from config/tax_rates/{FY}.yaml (specified debt MFs
                  bought on/after 2023-04-01 are deemed short-term regardless of holding)
FD_BASED      = FD, RD
                → current_value = formula (compound interest)
EPF_BASED     = EPF
                → total_invested = CONTRIBUTIONs of employee and employer, transfer-ins included
                → current_value  = total_invested + INTEREST (employee + employer − TDS) − withdrawals
                → the pension share (EPS, `is_pension()`) is stored and checked against the passbook, but is in no value,
                  return, goal or snapshot; `pension_contributed` names it on the EPF page
                → EPF asset always is_active=True (never auto-set inactive)
VALUATION_BASED = PPF, REAL_ESTATE
                → current_value = latest Valuation entry (manual passbook)
```
- NPS: MARKET_BASED — units via CONTRIBUTION, NAV auto-fetched from npsnav.in
- VALUATION_BASED with no Valuation entry: `total_invested` shows; `current_value`/XIRR/P&L are null

**P&L and XIRR — one rule, one source.** All-time P&L = money out + today's value − money in;
XIRR uses the same cashflows. Both include closed holdings. `PortfolioReturnsService._compute_holdings()`
feeds `/returns/overview`, `/returns/breakdown` and `/returns/holdings` (every row, open and closed, with type groups), so they cannot
disagree. The frontend shows the API's `current_pnl` / `alltime_pnl` and never recomputes them.

**Strategy hooks behind it:**
- `get_portfolio_cashflows()`: real money movements. `[]` leaves the asset out of XIRR and makes P&L
  null: more units sold than bought (missing purchase), or closed with no known closing amount.
  `ValuationBasedStrategy` drops INTEREST (it is inside the balance) and adds `_closing_cashflow()`
  when a closed asset has no recorded payout; RD generates its installment schedule
- `get_alltime_pnl()`: the sum above. An open holding without a price is null, not a loss
- Manual entry normalises the amount's sign from the type (`transaction_service._signed_paise`)
- `FDStrategy` and `RDStrategy` override `compute()` directly — XIRR terminal cashflow is contractual maturity amount, not today's accrued value
- `EPFStrategy.build_cashflows()`: INTEREST txns excluded — they're internal accumulation; base `compute()` appends `current_value` (= invested + interest) as the terminal inflow

**Strategy hierarchy:**
```
AssetReturnsStrategy (ABC, template method)
├── MarketBasedStrategy          stcg_days: ClassVar[int]; compute_lots = FIFO lot engine
│   ├── StockINStrategy          stcg_days=365
│   ├── StockUSStrategy          stcg_days=730; override get_invested_value (USD→INR at vest)
│   ├── RSUStrategy              stcg_days=730; override build_cashflows (VEST unit calc)
│   ├── MFStrategy               stcg_days=365; per-lot override from the FY tax config (see below)
│   ├── NPSStrategy              stcg_days=365
│   ├── GoldStrategy             stcg_days=730 (physical); ETFs 365 from the FY tax config. Subclasses MFStrategy
│   └── SGBStrategy              stcg_days=365; maturity tax-free check
└── ValuationBasedStrategy       get_current_value = latest Valuation entry
    ├── PPFStrategy
    ├── RealEstateStrategy
    ├── FDStrategy               override get_current_value (fd_engine formula)
    ├── RDStrategy               override get_current_value + get_invested_value
    └── EPFStrategy              override both invested and current_value
```

**Adding a new asset type** — two edits, and the second is easy to miss:
1. A 3-line leaf class in `services/returns/strategies/asset_types/` with `@register_strategy("NEW")`
   (the decorator takes the asset-type **string**, not the enum member)
2. An explicit `import` line for that module in `registry.py` — the package `__init__.py` files are
   empty, so `DefaultReturnsStrategyRegistry` imports every leaf by hand (lazily, on first `get()`).
   Skip this and the decorator never runs and the type resolves to no strategy

### GoalAllocation Rules
- `allocation_pct` is set explicitly per `(asset, goal)` pair
- **Sum of `allocation_pct` across ALL goals for one asset must equal exactly 100%** (or 0 if no allocations exist)
- Must be a **whole number and a multiple of 10** (10, 20, 30 ... 100)
- **A closed holding counts towards no goal** and is not listed in one (`_counting()` in `goal_service.py`); its successor is assigned instead. Its
  shares stay stored, so a holding reopened by an undo or a corrected statement gets them back. It still counts in all-time P&L and XIRR

### Goal Projection and Allocation Targets
- `engine/goal_projection.py`: where a goal ends up from its value, `monthly_contribution_inr` and `assumed_return_pct`. The goal page tries other
  numbers through the API without saving them. Shares of many holdings are saved in one call, all or none
- `allocation_plan`: target percentages per asset class and the range that counts as on target, for the whole household. Shares are of
  everything held, **real estate included**, as on the Holdings page, but it takes no target itself. The part of NPS in scheme E counts as equity

### Tax Module
- **Rates are config-driven:** one `config/tax_rates/{FY}.yaml` per FY (2024-25 … 2027-28 bundled).
  Adding an FY = drop a file in; zero code changes. Files are read once: restart the server after editing one. `docs/taxation_rules.md` is the source for its contents.
  - Each asset type carries `stcg_rate_pct` / `ltcg_rate_pct` (`null` = slab), `stcg_days`,
    `ltcg_exemption_inr`, `ltcg_exempt_eligible`
  - `overrides:` is an **ordered list** — every matching override merges top-to-bottom, so a
    later entry wins on the keys it restates (how date-gated rules like the 2023 debt-MF
    change and the Budget-2026 SGB rule are expressed without branching in code)
- **A fund is taxed by what it holds.** `fund_tax_class()` (`engine/mf_classifier.py`) reads the bundled scheme list, and
  `TaxRuleResolver` uses it to pick `MF.NON_EQUITY` (overseas, gold, silver), `NON_EQUITY_LISTED` (their ETFs) or `DEBT`
  over the asset's own class. Allocation still reports overseas equity funds as `EQUITY`. Never list ISINs in the YAML
- **API endpoints:** `GET /api/tax/summary?fy=2024-25`, `GET /api/tax/unrealised`, `GET /api/tax/harvest-opportunities`, `PUT /api/tax/income`
- **Total income = tracked income + other income.** Tracked (interest, dividends, gains after losses) is worked out from the holdings each year.
  Other income (`services/tax/other_income.py`) comes from `SOURCES` in order, the first that knows a kind wins: the year's Form 16 (salary),
  then rough figures typed on `/tax` (`income_items`: SALARY, RENT, OTHER; a stored 0 means none). A new source is a class there and a place in the list
  - Salary and rent of the latest earlier year stand in for a missing one; other income does not repeat. **Nothing known → the tracked income is all
    there is**, and the page says so. Never assume a slab
  - `member_tax_profiles` holds a total typed before the split: what it leaves after that year's tracked income counts as salary (`UNSPLIT`)
- **One tax calculation:** `compute_return_tax()` (`engine/itr/tax_compute.py`), after `apply_setoff` (`engine/capital_gains.py`), for the ITR, the
  summary and harvesting. `engine/tax_estimate.py` stacks the kinds of income on the salary and charges each what it adds. Never tax gains per asset
- **Estimate** (`estimate` in `GET /api/tax/summary`): one row per kind of income with its tax, dividends included and salary left out, less `tax_payments`
  (`POST/DELETE /api/tax/payments`). TDS on salary does not belong there
  - Tax on salary alone is subtracted (the employer deducts it); rent and other income are in the estimate. A negative `rebate_inr` is the 87A rebate the
    salary loses because of the rest. Surcharge on dividends stops at 15%. Each PAN is separate: clubbing is only a note on the page
- **Harvesting** (`engine/tax_harvest.py`, `GET /api/tax/harvest-opportunities`): `profit` = long-term equity gains that
  fit in the unused ₹1.25L; `opportunities` = losses with the tax each would save this year. Indian holdings are sold
  FIFO (a loss behind older gains is not offered); US lots can be picked; NPS is never offered
- **Response shape:** `GET /api/tax/summary`: `estimate` (what the page shows), `other_income`, `tracked_income_inr`, `total_income_inr`, and the gains per asset
  in `stcg` / `ltcg` / `interest`, which the ITR assembler reads
- **Strategy hierarchy** (`services/tax/strategies/`): mirrors returns strategies — `TaxGainsStrategy`
  ABC, `FifoTaxGainsStrategy` base, keyed by `(asset_type, asset_class)` with `"*"` as the class wildcard
  - **Unlike returns strategies, these are wired by hand in `dependencies.py`**, via
    `register_tax_strategy_instance(key, instance)` — every strategy takes an injected rate
    resolver, so the `@register_tax_strategy` decorator cannot construct one. STOCK_IN /
    STOCK_US / MF / GOLD all share a single `FifoTaxGainsStrategy` instance; FD and RD share
    `AccruedInterestTaxGainsStrategy`
  - Adding a new asset type: leaf class only if its rules depart from FIFO, then a
    `register_tax_strategy_instance` line in `dependencies.py`
  - Only `PPF` is skipped outright (`SKIPPED_ASSET_TYPES` in `tax_service.py`). EPF, NPS, SGB and
    RSU each have a leaf strategy encoding their exemption rules

- **EPF:** only interest on own contributions above ₹2.5L a year (and on earlier years' excess) is taxable, Rule 9D
  (`engine/epf_interest.py`). It is interest income (`INTEREST_ASSET_TYPES`), and has its own cell in ITR-1 and ITR-2

### ITR Preparation (`api/itr.py`, `engine/itr/`)
A local, **offline** ITR builder: it produces the AY-specific JSON that the official
**Common Offline Utility** imports. It never talks to the tax portal — the portal
rejects third-party JSON ("Invalid Software Provider ID"), so the download is the
handoff point.

- **One draft per (member, AY)**, plus one row per revision (`itr_returns.revision`, `POST /returns/{id}/revise`). `POST /api/itr/returns
  {member_id, fy}` is idempotent; each year's input + generated JSON is persisted per PAN. A filed return is never changed.
- **Pre-filled file** (`engine/itr/prefill.py`): the department's JSON fills **blanks only**, and TDS and challans already there are not doubled. Its year is
  read from `incDeductionsOthIncCPC[].itrAy`; another year or PAN is a 422. Its deductions are only offered (it gives 80TTB to people under 60), and
  its Aadhaar is scrambled. It is recommended, never required
- **Comparison** (`engine/itr/comparison.py`): one row per figure, ours beside theirs. Old losses default to the department's, with a warning; the choice is
  kept in `settled` / `own_losses`. Open rows need `generate?confirm=true`; they do not block. SGB coupons are not in their file, so they cannot be "taken"
- **Filing type** (`engine/itr/filing.py`): original, late, revised. A late return cannot use the old regime (blocker); a change of regime in a revision is a warning
- **Flow:** prepare → pre-filled file → attach Form 16 PDF (parsed by `pdfplumber`, never uploaded) →
  edit the input document → `assemble` (returns the draft) → `generate` → download.
- **Builders are schema-driven:** `builders/common.py` derives a *minimal skeleton* from
  the bundled official schema (every required branch zeroed) and overlays real values, so
  a schema revision shows up as a 0 to fill in, not a validation failure. Each builder is
  validated against the real schema in tests.
- **Bundled schemas** (`config/itr_schemas/AY{YYYY-YY}/`) are AY-keyed; only AY 2026-27 is
  bundled (ITR-1 V1.1 + ITR-2 V1.2). A missing schema is a 422, never a guessed document.
- **A generated file goes stale:** any saved input, or a draft that changed, sets `status` back to `draft`, so an old file is never offered
- **The utility checks more than the schema**, so a valid file can still lose a deduction or be refused there. Known cases, kept in
  `test_itr_utility_checks.py`: the employer's NPS counts only against the basic pay in `NatureOfSalary` (read from the Form 16's annexure if its parts add up, else typed on `/itr`; a blocker for ITR-2); Part A
  wants the residence condition, director, unlisted shares; table F of Schedule CG must tie to BFLA (`split_gains()`: losses take the earliest gains first).
  After a change to a builder, import a file in the utility and confirm every schedule. Never submit one as a test
- **Form selection** is `form_selector.py`: ITR-1 for salary/other-income-only returns,
  ITR-2 once there are capital gains, foreign assets/income, surcharge, FTC or
  carry-forward losses. The ITR-1 builder re-checks this and refuses facts it has no cell
  for.
- **Two regimes, one comparison.** `tax_compute.compute_return_tax(..., regime=)` and
  `compare_regimes(...)` compute both sides from the same buckets; the draft exposes
  `regime_comparison` (`new`/`old`/`better`/`saving_inr`). Chapter VI-A claims (Form 16, or typed on
  `/itr`) apply to the old regime, plus the few in `new_regime_chapter_via` to the new one; each regime caps the offered
  foreign tax credit at its own liability.
- **Each regime has its own salary and deductions.** `engine/itr/salary.py` (standard deduction,
  professional tax, s.10 exemptions) and `engine/itr/deductions.py` (Chapter VI-A limits from
  `chapter_via_limits` in the FY YAML) feed both the tax and the forms. Never re-derive them in a builder.
- **Portfolio facts** (`services/itr_portfolio.py`): dividend dates, vests, holdings at cost for
  Schedule AL. Schedule AL is required above `schedule_al_above_inr` and must be confirmed each year.
- **Schedule AL fills itself** from the tracker and the member's own Family cards (`engine/itr/family_assets.py`): fields `Cost`, `Share`, `Balance Owed`,
  `Balance As Of`, `Interest Rate`, `EMI`, `Started On`, `Annual Premium`. Rename one there and in `constants/familyInfo.ts` together. Cards are free text: what
  cannot be read is a note, never a guess. Shared cards (no member) are not used. A home both on a card and in the tracker (same first word) is listed once
  - Until confirmed, the page shows what was found (`assetsToShow()`), except boxes in `typed`; once confirmed the stored figures stand and a difference is only
    a warning. `savings` and `typed` are per year and are not carried over
- **Readiness** (`GET /api/itr/returns/{id}/readiness`) is advice only; it saves nothing and blocks nothing.
- **Acceptance:** `tests/filed_return.py` rebuilds an ITR-2 from its own facts. It runs on a made-up
  return in the normal suite and on the private filed JSONs with `-m smoke`.
- **Explicit non-goals:** 234A/B/C interest and 234F fees stay 0 (the utility recomputes them);
  80G/80E/80DD-style detail schedules are added in the utility after import.
- **Frontend:** `/itr`, five steps (Documents, Income, Deductions, Review, Download) in `components/domain/itr/` over `useItrReturn`, which saves the
  form before anything that reads the stored document (uploads, assemble, generate).

### Price Fetchers (`services/price_feed.py`)
Self-registering via `@register_fetcher` decorator. `staleness_threshold` is a `ClassVar` on each fetcher — no per-type hardcoding in the service.

| Fetcher class | `asset_types` | `staleness_threshold` | Source |
|---|---|---|---|
| `MFAPIFetcher` | `MF` | 1 day | mfapi.in |
| `NPSNavFetcher` | `NPS` | 1 day | npsnav.in (scheme resolved by name) |
| `YFinanceFetcher` | `STOCK_IN`, `STOCK_US`, `RSU`, `GOLD`, `SGB` | 6 hours | yfinance (+ forex) |

Adding a new price source: create a new `@register_fetcher` class with `asset_types` and `staleness_threshold` ClassVars. No edits to existing files.

---

## Backend Architecture

```
api/
  *.py             → HTTP only: parse request → call service → return response model
                     No db: Session. No repo imports. No business logic.
                     Routes live directly in app/api/ (e.g. assets.py, returns.py, corp_actions.py)
  dependencies.py  → ALL concrete wiring. Every service factory lives here.
                     Rule: no other file may instantiate a concrete service or repo.

services/
  returns/
    strategies/
      base.py                → AssetReturnsStrategy ABC (template method)
      market_based.py        → MarketBasedStrategy (units × price NAV, FIFO lots)
      valuation_based.py     → ValuationBasedStrategy (latest Valuation entry)
      asset_types/           → One 3-line leaf class per asset type (@register_strategy)
                               __init__.py is EMPTY — registry.py imports each leaf explicitly
      registry.py            → DefaultReturnsStrategyRegistry; IReturnsStrategyRegistry protocol
                               Holds the hand-maintained import list that populates the registry
    returns_service.py       → Thin wrapper: single asset via strategy registry
    portfolio_returns_service.py → Portfolio-level aggregations (breakdown, allocation, gainers, overview, lots)
  imports/
    orchestrator.py    → ImportOrchestrator: unified preview/commit flow (handles PPF/EPF valuations)
                         Calls importer.validate() for post-parse validation
                         Runs post-processors; fires ImportCompletedEvent
                         Snapshot sources (fidelity_open): prunes stale lots after the write loop
    batch_service.py   → ImportBatchService: list past imports, undo one
    trial.py           → assess(): imports on a copy and says what is doubtful (balances, demat, Paasa)
    file_import_service.py → uploads by hand, tried on a copy first (entry rules)
    us_trades.py       → SBI rates, Fidelity ticker, lots that may only shrink by what was sold
    cas_reconciler.py  → matches CAS rows stored under older IDs, so re-imports never double
                         (also CDSL/MF Central ↔ CAMS, `SECONDARY`)
    nps_reconciler.py, fd_reconciler.py, epf_reconciler.py → one holding across renames / typed FDs / auto-fill
    deduplicator.py    → InMemoryDeduplicator / DBDeduplicator (pure, injectable)
    preview_store.py   → TTL store for pending previews
    post_processors/
      base.py          → IPostProcessor protocol
      stock.py         → marks asset inactive when net_units ≤ 0
      mf.py            → persists CAS snapshots
      ppf.py           → creates valuation from PPF CSV import
      epf.py           → ensures EPF asset always is_active=True
  tax/
    strategies/
      base.py         → AssetTaxGainsResult dataclass, TaxGainsStrategy ABC, TaxStrategyRegistry
      fifo_base.py    → FifoTaxGainsStrategy (FIFO lot matching, ST/LT classification, tax computation)
                        — the default; plain FIFO types need no leaf of their own
      __init__.py     → imports accrued_interest + real_estate only; the rest are imported
                        by dependencies.py, which does the actual registration
      epf.py, nps.py, sgb.py, rsu.py, real_estate.py, accrued_interest.py
                      → leaves only for types whose rules depart from FIFO
  inbox/
    mailbox.py        → IMailbox, GmailMailbox (IMAP, read-only); parse_header
    secret_store.py   → ISecretStore, KeychainSecretStore
    message.py        → trust (DKIM, household addresses), attachments, ORDER_EMAIL
    identify.py       → unlock, kind, member; IMPORTABLE
    inbox_service.py  → settings, open what is waiting
    check_service.py  → StatementCheckService: try on a copy → save or wait; approve, dismiss, missing
    checks.py         → pure rules: balances, demat and Paasa differences, oversold
    expected.py       → monthly statements not received
    summary.py        → MonthlySummary + GmailSender (SMTP) + check_and_report
    summary_view.py   → the monthly email as plain text and HTML
  scheduler.py              → due() / next_check() (pure) + Scheduler (runs, records in job_runs)
  notifier.py               → INotifier: MacNotifier, NullNotifier
  entry_rules.py            → what may be typed or uploaded by hand
  sbi_rates.py              → SBI TT buying rate of the month before a US trade
  event_bus.py              → SyncEventBus + IEventBus protocol + ImportCompletedEvent
  price_feed.py             → BasePriceFetcher ABC + @register_fetcher; staleness on class
  tax_service.py            → uses IUnitOfWorkFactory + TaxStrategyRegistry; dispatches by (asset_type, asset_class)
  corp_actions_service.py   → fetches NSE corp actions (bonus, split, dividend) and applies transactions
  important_data_service.py → Family Info cards, and the holdings none of them mention (gaps)
  epf_auto_contrib_service.py → backfills missing EPF monthly CONTRIBUTION rows on startup (EPF_AUTOFILL_ON_STARTUP=1)
  itr_service.py            → ITR returns: prepare/list/get, Form 16 parse+attach, input PUT
  itr_assembler.py          → ReturnDraft: buckets + set-off + carry-forward + foreign + tax
  itr_json_service.py       → build document via the AY builder → validate → persist output
  snapshot_service.py       → today's net worth per member (Net Worth chart); taken daily and after a saving check
  deposits_service.py

repositories/
  interfaces.py       → Protocol definitions (duck-typed; existing repos satisfy without changes)
  unit_of_work.py     → UnitOfWork context manager; exposes all repos as attributes
                        On success: commits. On exception: rolls back. Repos have NO db.commit().
  portfolio_reader.py → PortfolioReader: a UnitOfWork for figures; reads each table once, never commits
  *.py                → All DB queries here. No db.commit() calls — UoW commits.
                        ITR-specific: itr_return_repo (one row per member+AY),
                        member_tax_profile_repo + income_item_repo (typed income), tax_loss_carryforward_repo (per-year
                        unabsorbed losses, set off in later years)

importers/
  base.py             → BaseImporter ABC + ValidationResult dataclass
                        source / format / asset_type ClassVars
                        parse() → ImportResult
                        validate() → ValidationResult (post-parse validation hook)
  registry.py         → @register_importer decorator + ImporterRegistry
  pipeline.py         → ImportPipeline: parse → validate → deduplicate
  helpers/
    exchange_rate_validation_helper.py → monthly USD/INR map validation (Fidelity + IBKR)
  *_importer.py       → Concrete importers; each decorated with @register_importer
                        cas / cdsl / mfcentral / nps_csv / nps_pdf / fd_advice / epf_pdf / ppf_csv /
                        zerodha / contract_note / fidelity_lots / ibkr_csv / paasa (order email + weekly snapshot)
                        Fidelity, IBKR and Paasa orders demand a rate for every month
                        present in the file — a missing month blocks preview

engine/
  lot_engine.py       → stcg_days accepted as parameter (not hardcoded per asset type)
  lot_helper.py       → LotHelper class + _Lot/_Sell dataclasses + LOT_TYPES/SELL_TYPES constants
                        Import _Lot/_Sell/LOT_TYPES/SELL_TYPES from here (NOT from market_based.py) — circular import otherwise
  tax_engine.py       → TaxRatePolicy + TaxRate dataclass; reads config/tax_rates/{FY}.yaml
  income_tax.py       → slab engine: load_income_tax_config(fy, dir, regime=), compute_slab_tax,
                        compute_rebate_87a, surcharge; reads income_tax.{,old_regime} YAML blocks
  itr/                → ITR preparation engine (pure, no DB — see "ITR Preparation" below)
    tax_compute.py    → whole-return tax for new + old regimes; compare_regimes()
    form_selector.py  → ITR-1 vs ITR-2 + reasons
    schedule_*.py     → 112A, CFL, BFLA, FA, FSI/TR1 (official schema shapes)
    fx.py             → Rule 115 / SBI TTBR conversion (app/config/fx/sbi_ttbr.yaml)
    schema_loader.py  → locate + cache the bundled official JSON schemas
    schema_validation.py → structural (jsonschema) + semantic tie-out audit
    builders/         → itr1_ay2026.py, itr2_ay2025.py, itr2_ay2026.py (+ common.py skeleton/overlays)
  capital_gains.py    → rate buckets and loss set-off (one source for tax, harvesting, ITR)
  tax_estimate.py     → the year's tax per kind of income, on top of the salary
  tax_harvest.py      → profit_opportunities() / loss_opportunities(): which lots to sell, FIFO-aware
  mf_classifier.py    → ISchemeClassifier + DefaultSchemeClassifier (reporting class); fund_tax_class() (tax class)
  mf_scheme_lookup.py → lazy-loaded ISIN → (scheme_code, category) and scheme-name lookups from config/mf_scheme_codes/mf_schemes.csv
  returns.py          → Pure XIRR/CAGR functions
  fd_engine.py, ppf_epf_engine.py, allocation.py → pure functions, no coupling

schemas/
  responses/          → Typed Pydantic response models (service-layer contract)
    common.py         → PaginatedResponse[T]
    returns.py        → AssetReturnsResponse, LotComputedResponse, LotsPageResponse
    tax.py            → TaxSummaryResponse, HarvestOpportunityEntry, UnrealisedGainEntry
    imports.py        → ImportPreviewResponse, ImportCommitResponse, ParsedTransactionPreview
    prices.py         → PriceRefreshResponse, AssetPriceEntry
  *.py                → Request models + older response models, one module per resource
                        (asset, transaction, goal, member, itr, …) — no requests/ subdir

config/
  tax_rates/
    {FY}.yaml         → per-asset-type STCG/LTCG rates, stcg_days, ordered `overrides:` list
                        + income_tax.{,old_regime} slab/rebate/cess blocks
                        2024-25 … 2027-28 bundled; add an FY = drop a file here
  itr_schemas/
    AY2026-27/        → official ITD JSON schemas, pinned (ITR-1 V1.1, ITR-2 V1.2)
  fx/
    sbi_ttbr.yaml     → monthly SBI TTBR (Rule 115); empty table = FX overrides refused
```

---

## Coding Standards

### Keep the Docs in Step (mandatory)
A major design change is not finished until **both `README.md` and `CLAUDE.md`** describe it, in the same branch, before it is merged. Major means:
page structure, what a figure means or how it is worked out, a new table, module, source or provider, an API contract, setup or running steps.
- `README.md`: what a user sees and does. `CLAUDE.md`: rules and reasons a developer cannot read from the code
- Replace what is no longer true; do not only add. A new domain term also goes in `CONTEXT.md`, a new tax rule in `docs/taxation_rules.md`

### TDD Workflow (mandatory)
```
1. Write failing test  →  2. pytest (RED)  →  3. Write minimum code  →  4. pytest (GREEN)  →  5. Refactor
```
- **No code without a failing test first.**
- Coverage targets: `pytest --cov=app --cov-fail-under=80`; engine ≥ 90%; importers ≥ 85%
- Test deps: `pytest`, `pytest-cov`, `pytest-mock`, `httpx`, `factory-boy`

### Dependency Injection
- **All wiring in `app/api/dependencies.py`** — the only file where concrete service/repo types appear
- Services declare abstract dependencies (`IUnitOfWorkFactory`, `IReturnsStrategyRegistry`, etc.) in `__init__` — never instantiate anything internally
- **Rule:** No service file may contain the word `Session` or import a concrete repo class

### UnitOfWork Pattern
- Services use `with self._uow_factory() as uow:` for all DB access
- All writes in the block commit atomically on exit; any exception triggers full rollback
- Repositories have **no `db.commit()` calls** — commit is solely the UoW's responsibility
- **Older services take a `Session` directly** (`SnapshotService`, `EPFAutoContribService`, `PriceService`, `DepositsService`,
  `CorpActionsService`): they must `commit()` themselves. Since repositories only flush, a missing commit loses the rows silently
  when the session closes — it hid the last member's snapshot and every EPF auto-fill. Test such a service with a `rollback()` after it

### Reading for Figures (`PortfolioReader`)
Returns, goals, snapshots and tax figures are worked out from a `PortfolioReader` (`repositories/portfolio_reader.py`), injected as
`read_factory` in `dependencies.py`. It has the repositories of a `UnitOfWork`, but loads each table once for all assets listed, so a
strategy may ask for the same rows as often as it likes. Writes and imports keep the `UnitOfWork`.
- It **never commits**: a commit expires every loaded row, and SQLAlchemy then fetches them again one by one. For the same reason do not open
  a `UnitOfWork` inside one; several questions share a reader (`PortfolioReturnsService.reading_from()`)
- One reader per answer: it does not see later changes. A new per-asset table read by strategies needs a line in it
- `tests/integration/test_query_counts.py` holds the most queries each page may take, and that more holdings do not mean more queries

### API Layer — No Direct DB Access
- API routes (`api/*.py`) call services only — never import repos, `UnitOfWork`, or `Session`
- Business logic belongs in services; API layer is HTTP parsing + response serialization only
- Violations break DI contract and make routes untestable in isolation

---

## Frontend — Key Decisions

### Frontend Architecture
```
components/ui/      → Generic, no domain knowledge (Figure, Field, Segmented, SubTabs, Skeleton, ErrorBanner, Pagination, usePopover)
components/layout/  → Header (tabs, member selector, private/dark mode) and StatusButton (prices, mailbox, waiting files → /imports)
components/charts/  → All Recharts wrappers isolated here ('use client' boundary)
components/domain/  → Domain-specific components (HoldingsView, AllocationSection, GoalRow, FamilyInfoCard, …); tax/ and itr/ subfolders
hooks/              → All data fetching — never raw axios in components. Built on useQuery (drops late answers);
                      data that follows the member selector goes through useMemberQuery
lib/api.ts          → Fully typed API client; all calls go through here
lib/formatters.ts   → formatINR, formatINRShort, formatXIRR (null → '—'); never format inline in JSX.
                      In components use usePrivateMoney(), which also hides amounts in private mode
constants/index.ts  → HOLDING_TYPES (labels, addresses), NAV_TABS, NO_MEMBER_FILTER, STATEMENT_LABELS — no magic strings in components
types/index.ts      → Shared API response types
context/            → App-wide React contexts: MemberContext (selected members, localStorage),
                      PrivateModeContext (masks amounts), DarkModeContext
app/globals.css     → Colour tokens and the shared classes (.ctl, .input, .tbl, .ln, .att, …); one breakpoint at 820px
app/                → App Router pages (no src/ dir). Five tabs: Overview, Holdings, Goals, Tax (tax, itr), Family (personal-info).
                      Addresses never change: each asset type's address (/stocks, /epf, …) shows HoldingsView with that type chosen
```
- No typecheck script — `npm run build` is the type gate (and `npm run lint`)
---

## Agent skills

### Issue tracker

Issues and specs live as local markdown files under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five canonical roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded via a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` at the repo root (no `docs/adr/` yet). See `docs/agents/domain.md`.

