# Financial Portfolio Tracker

A personal, local-first investment portfolio tracker for an Indian household. Tracks equities, mutual funds, fixed deposits, PPF/EPF/NPS, US stocks, gold, real estate, and RSUs — with accurate XIRR/CAGR, FIFO tax lot tracking, goal funding and tax preparation.

Statements arrive by email and are imported by themselves: the tracker reads a Gmail account that holds only statements, saves what checks out, and asks you about the rest. Prices and net worth update daily.

## Features

- **Statements by email** — CDSL, CAMS, MF Central, NPS, FD advices (HDFC, ICICI, SBI), EPF, PPF, Zerodha, Fidelity, IBKR and Paasa, read from a statements mailbox. Every file is tried on a copy first; only one that raises no doubt is saved, after a backup. See [Statements by Email](#statements-by-email)
- **Runs by itself** — prices and net worth daily, the statement check monthly, then a summary email and a Google Drive backup; a Mac notification only when something needs you. See [Running by Itself](#running-by-itself)
- **Imports page** — what is waiting and why, statements that have not come, differences from the statements, and undo for any import
- **Household** — members identified by PAN; one selector in the top bar filters Overview and Holdings, the Net Worth chart included; tax is per PAN
- **Portfolio overview** — invested, current value, current P&L, all-time P&L, XIRR across all asset types, closed holdings included
- **Asset allocation** — equity, debt, gold and real estate against your targets, and what it takes to get back to them
- **Asset types** — Indian stocks, US stocks, mutual funds, FD/RD, PPF, EPF, NPS, gold, SGBs, real estate, RSUs
- **Live price feeds** — MF NAV (mfapi.in), NPS NAV (npsnav.in), stocks/gold (yfinance), refreshed daily and on demand
- **FIFO lot engine** — per-lot unrealized/realized gains, short-term vs long-term classification
- **Tax module** — FY-aware gains with loss set-off, the ₹1.25L LTCG exemption, and a yearly estimate per person: slabs and surcharge follow from the holdings' income plus salary, rent or a Form 16. Funds are taxed by what they hold (Indian shares, overseas, gold, debt)
- **Tax harvesting** — how many units to sell to use the unused exemption, and which losses save tax this year
- **ITR preparation** — offline ITR-1/ITR-2 JSON for the official Common Offline Utility, from the department's pre-filled file, Form 16 and your portfolio; on time, late or revised, under either regime
- **Goals** — allocate assets to financial goals, with a projection from a monthly amount and expected growth
- **Imports that never double** — statements can overlap, arrive in any order or twice; US trades are converted at SBI's published rate
- **Family info** — one place for accounts, policies, loans, utilities, contacts and where documents are kept, per person or shared; editable, searchable, and printable as a PDF for the family. Never put passwords in it

## Supported Providers

What can be imported from a statement today. Anything not listed is entered by hand (see [Add Assets Manually](#add-assets-manually)).

| Asset | Supported | Statement | By email |
|---|---|---|---|
| Mutual funds | CAMS and KFintech (consolidated CAS) | CAS PDF, detailed | Yes, from CAMS |
| | CDSL (demat holders) | Monthly eCAS PDF; demat holdings are compared, not imported | Yes, from CDSL |
| | MF Central (members without a demat account) | Monthly and half-yearly CAS PDF | Yes, from MF Central |
| | MFU | CoTS PDF is recognised but **not imported**; MF Central covers the same funds | |
| Indian stocks | Zerodha only | Contract note PDF, for each trading day | Yes, from Zerodha |
| | | Tradebook CSV, one per financial year, for past trades | Forward it yourself |
| US stocks and RSUs | Fidelity | Open lots and closed lots CSVs, per ticker, in USD | Forward it yourself |
| | Interactive Brokers | Activity Flex Query, Trades section, CSV (USD stock trades only) | Yes, scheduled Flex email |
| | Paasa | "Order executed" emails (one trade each); the weekly snapshot PDF is compared, not imported | Yes, from Paasa |
| Fixed deposits | HDFC Bank, ICICI Bank, SBI only | Deposit advice PDF (cumulative FDs) | Forward it yourself |
| NPS | Protean CRA (NSDL), Tier 1 and Tier 2 | Transaction statement, PDF or CSV | Yes, from Protean |
| EPF | EPFO | Member passbook PDF | Forward it yourself |
| PPF | SBI only | Account statement CSV | Forward it yourself |

**Not supported from a statement:** FDs of other banks, RDs, physical and digital gold, SGBs, real estate, and stock brokers other
than Zerodha (Groww, Upstox, ICICI Direct and so on). Enter them with `fintrack add`. Gold ETFs bought through Zerodha, or gold
funds in a CAS, are imported like any other stock or fund.

**Not imported from any provider:** dividends and withholding tax on US shares, options, the Paasa cash balance.

**Prices** come from mfapi.in (mutual funds), npsnav.in (NPS) and Yahoo Finance (stocks, gold, US shares, USD/INR); USD/INR for
US trades is SBI's published TT buying rate.

## Tech Stack

| Layer | Tech |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2.0, Alembic |
| Database | SQLite (local) → PostgreSQL (cloud, same `DATABASE_URL` switch) |
| Returns engine | scipy (XIRR), numpy-financial (SIP/PMT), custom FIFO lot engine |
| Price feeds | httpx + mfapi.in, npsnav.in, yfinance |
| Frontend | Next.js 16 App Router, TypeScript, Tailwind CSS, Recharts |
| Testing | pytest, pytest-cov |

---

## Setup

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (recommended) — `pip install uv`
- Node.js 20+

### 1. Backend

```bash
cd backend

# Install dependencies
uv sync --all-extras

# Configure environment
cp .env.example .env
# Edit .env — at minimum set DATABASE_URL (SQLite default works out of the box)

# Run database migrations
uv run alembic upgrade head

# (Optional) Seed with demo data
uv run python scripts/seed_all.py

# Start the API server
uvicorn app.main:app --reload
# API at http://localhost:8000 — interactive docs at http://localhost:8000/docs
```

### 2. Frontend

```bash
cd frontend

npm install

# Set API URL (defaults to localhost:8000 if omitted)
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local

npm run dev
# UI at http://localhost:3000
```

### Environment Variables

**Backend** (`backend/.env`):
```env
DATABASE_URL=sqlite:///./portfolio.db          # SQLite (default)
# DATABASE_URL=postgresql://user:pass@host/db  # PostgreSQL (cloud)
API_TOKEN=changeme                             # Simple token auth
GOOGLE_CLIENT_ID=...                           # For Google Drive backup (optional)
GOOGLE_CLIENT_SECRET=...
GOOGLE_DRIVE_BACKUP_FOLDER=financial-tracker-backup
INBOX_SYNC_ENABLED=0                           # 1: daily prices + snapshot, monthly statement check (see Running by Itself)
EPF_AUTOFILL_ON_STARTUP=0                      # 1: add EPF contributions between passbooks
ALLOW_MANUAL_ENTRY=0                           # 1: lift the typing and upload rules, for a repair only
```

**Frontend** (`frontend/.env.local`):
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

---

## Statements by Email

The tracker reads a Gmail account that receives nothing but statements. It opens it read-only over IMAP with an app password:
nothing in the mailbox is marked, moved or deleted, and links in emails are never opened.

### Setting it up

1. Create a Gmail account for statements only, turn on 2-step verification and create an **app password**.
2. Add every household member with `fintrack add-member`.
3. Run `fintrack inbox setup`. It asks for the mailbox address, its app password, the password you chose on the CAMS form,
   each member's birth date (NPS and Paasa use it in their PDF passwords) and the addresses each member forwards from.
   Passwords go to the macOS Keychain, never to the database or `.env`.
4. In each member's own Gmail, add a filter that forwards provider mail to the statements mailbox:

| Provider | Sender | Filter |
|---|---|---|
| CDSL eCAS | `cdslstatement.com` | with attachment |
| CAMS CAS | `camsonline.com` | with attachment |
| MF Central CAS | `mfcentral.com` | with attachment |
| NPS (Protean) | `proteantech.in` | with attachment |
| Interactive Brokers (Flex query email) | `interactivebrokers.com` | with attachment |
| Zerodha contract notes | `reportsmailer.zerodha.net`, subject "Contract Note" | with attachment |
| Paasa | `paasa.co` | **without** the attachment condition: an order is in the email's text |

5. `fintrack inbox test` confirms the mailbox can be read.

Mail is trusted only when Gmail's own DKIM check passed for the provider's domain, or when it comes from an address of the
household. Statements without an email of their own are sent by hand: FD advices, the EPF passbook, the PPF statement, the
Zerodha tradebook (past trades) and Fidelity's lot files. Put the ticker in the subject of a Fidelity email if you hold more than one.

### What is read

| Statement | What it brings |
|---|---|
| CDSL eCAS (monthly) | Mutual fund transactions, plus demat holdings compared with the tracker |
| MF Central CAS | Mutual funds for members without a demat account; the half-yearly one has holdings only |
| CAMS CAS | Mutual funds; the authority on dates when CDSL or MF Central differ |
| NPS statement (PDF or CSV) | Contributions, billing and units per scheme |
| HDFC, ICICI, SBI FD advice | The deposit's terms; the bank wins over what was typed |
| EPF passbook, PPF statement | Contributions, interest and balance |
| Zerodha contract note | The day's share, ETF and SGB trades. It waits if it has futures or options, intraday trades, brokerage, or trades that do not add up |
| Zerodha tradebook | Indian stock trades. It can overlap contract notes: a trade in both is stored once |
| Fidelity open and closed lots | US shares by lot; a sold portion keeps its own cost |
| IBKR Flex Trades CSV | US trades. The query needs at least Symbol, DateTime, TransactionType, AssetClass, CurrencyPrimary, Quantity, TradePrice, plus TradeID, Buy/Sell, IBCommission and ISIN |
| Paasa "order executed" email | One US trade, on New York's trade date |
| Paasa weekly snapshot | Compared with the Paasa trades; a difference says which order email to forward |
| MFU CoTS | Recognised, not imported (MF Central covers the same funds) |

US trades are converted at SBI's TT buying rate last published in the month before the trade.

### What happens to each file

Each file is imported into an in-memory copy of the database first. It is saved for real only when nothing looks wrong:
no importer warning, closing balances that match, nothing sold that was never bought. Otherwise it **waits** with the reason,
and is tried again at every check, so a statement waiting for an earlier one is saved once that arrives. On the Imports page
(or `fintrack inbox waiting`) you can approve a waiting file in spite of its reason, or dismiss it. Every saved file is an
import batch that can be undone, unless a later import changed the same holdings.

Once the mailbox is set up, uploading files by hand is refused: everything that comes by email must come that way.

### Downloading by hand

For a file that has no email of its own, or a past period:

- **Mutual funds**: request the CAMS CAS (Detailed, with zero balance folios) or the MF Central CAS.
- **Zerodha**: the year-wise tradebook CSV for each financial year, for trades from before the contract notes were forwarded.
- **NPS**: transaction statements from [Protean CRA](https://cra.nps-proteantech.in/CRA/), Tier 1 and Tier 2.
- **EPF**: year-wise passbook PDFs from [EPFO](https://passbook.epfindia.gov.in/MemberPassBook/login).
- **PPF**: the SBI account statement as CSV.
- **Fidelity**: the open lots and closed lots CSVs of one ticker, in USD.
- **IBKR**: an Activity Flex Query with the Trades section, as CSV. Only USD stock trades are imported.
- **FDs**: the bank's advice PDF (HDFC, ICICI, SBI). For another bank, enter the FD with `fintrack add fd`.

Email them to the statements mailbox. Password-protected files are opened with the passwords from `fintrack inbox setup`.

---

## Running by Itself

With `INBOX_SYNC_ENABLED=1` the server checks every hour what is due, from the runs it has stored, so a Mac that was asleep or off
catches up when it is back:

| Job | When |
|---|---|
| Prices and a net worth snapshot | Once a day |
| Statement check | Once a month, from the 20th (statements arrive between about the 3rd and the 20th). A missed month is caught up; **Check now** on the Imports page does the same at any time; from the 20th it also counts as the month's check |
| Summary email | After every statement check, scheduled or **Check now** (each press sends one), from the statements mailbox to the default member: net worth and its change, progress of all goals together, invested amount, current value and XIRR by type, what came, what waits or is missing, FDs maturing in 45 days. Amounts are in, but not in the subject; PANs, account numbers and file names are not |
| Google Drive backup | After each statement check, and after a file saved later, such as one you approve. Needs `fintrack backup` run once by hand, to sign in |
| Mac notification | Only when a file waits, a monthly statement has not come for 35 days, or a scheduled run failed. A failed run is tried again an hour later, a failed backup a day later |

Saving a statement also takes a snapshot, so the Net Worth chart moves with it.

EPF has no monthly statement, so `EPF_AUTOFILL_ON_STARTUP=1` adds each month's contribution with the last month's amounts.
When the passbook is imported, its row takes the place of the estimate for the same month; nothing is doubled.

A login agent starts the server with both set, now and at every login:

```bash
cd backend
scripts/login_agent.sh install   # log in ~/Library/Logs/fintrack.log
scripts/login_agent.sh stop      # before `uvicorn --reload` on port 8000; `start` to bring it back
scripts/login_agent.sh remove
```

After pulling changes: `stop`, back up the database, `uv run alembic upgrade head`, then `start` (a few seconds after `stop`, or it fails). The agent runs the backend only; start the
frontend with `npm run dev` to open the website.

---

## CLI Commands

All commands require the backend server to be running. Set `PORTFOLIO_API` to override the default URL.

```bash
export PORTFOLIO_API=http://localhost:8000  # optional override
```

### Quick Start (first-time setup)

If your database is empty, run the interactive wizard to import all your investments step by step:

```bash
fintrack quick-start
```

The wizard guides you through PPF, EPF, Mutual Funds, NPS, Indian Stocks (Zerodha), FD, RD, Gold, and Real Estate — one asset type at a time. It auto-detects existing members or helps you create one.

### Member Management

Each household member is identified by PAN. A member must exist before any data can be imported for them.

```bash
# Add a member (required once per PAN before importing)
fintrack add-member --pan ABCDE1234F --member-name "Asha"
fintrack add-member --pan XYZAB5678G --member-name "Spouse"
```

### Import Data

Once the statements mailbox is set up, email the files there instead: the commands below are then refused.

```bash
fintrack inbox check [--dry-run]   # import what has arrived; --dry-run shows what would happen and saves nothing
fintrack inbox waiting             # files waiting for a decision, and why
fintrack inbox approve <id>        # save one in spite of its reasons
fintrack inbox dismiss <id>        # finish with one without saving it
fintrack inbox identify            # what each waiting file is and whose; saves nothing
fintrack inbox list                # emails not processed yet, and who signed them
```

Before the mailbox, or for a repair:

Every file is first tried on a copy of the database. You see what it would add and confirm; if something looks wrong, such as units
that do not match the statement, you see the risks and have to type `YES`. A backup is taken before saving.

All import commands require `--pan` to identify which household member the data belongs to.

```bash
fintrack import ppf <ppf_csv_file> --pan ABCDE1234F        # SBI PPF account statement CSV
fintrack import epf <epf_pdf_file> --pan ABCDE1234F        # EPFO member passbook PDF
fintrack import cas <cas_pdf_file> --pan ABCDE1234F        # CAMS/KFintech CAS PDF (mutual funds)
fintrack import nps <nps_file> --pan ABCDE1234F            # NPS statement, CSV or PDF without password
fintrack import zerodha <tradebook_csv> --pan ABCDE1234F   # Zerodha tradebook CSV
fintrack import fidelity-lots --open <open_lots.csv> --closed <closed_lots.csv> --ticker AMZN --pan ABCDE1234F
fintrack import ibkr <flex_trades.csv> --pan ABCDE1234F    # Interactive Brokers trades
```

Optionally pass `--member-name "Name"` to auto-create the member if they don't exist yet.

US trades are converted at SBI's TT buying rate of the end of the month before, which is fetched for you. To use another rate, pass
`--exchange-rates '{"2025-03": 86.5}'`.

All imports are idempotent — re-importing the same file creates 0 new records. CAS statements can also overlap or arrive in any order.

### Add Assets Manually

Only for what no statement covers: real estate, physical gold, SGBs, RDs, and FDs of banks whose advice is not read. Each command shows
the risk and asks you to type `YES`. Stocks, funds, NPS, EPF and PPF are refused. To repair data by hand, start the server with
`ALLOW_MANUAL_ENTRY=1`, and restart it without afterwards.

```bash
fintrack add fd        --name "Co-op FD" --bank "City Co-op" --principal 500000 --rate 7.1 --start 2024-01-15 --maturity 2025-01-15 --compounding QUARTERLY
fintrack add rd        --name "SBI RD" --bank SBI --installment 10000 --rate 6.5 --start 2024-01-01 --maturity 2026-01-01 --compounding QUARTERLY
fintrack add real-estate --name "My Flat" --purchase-amount 7500000 --purchase-date 2021-01-15 --current-value 12000000 --value-date 2024-01-01
fintrack add gold      --name "Digital Gold" --date 2023-06-01 --units 10 --price 5800
fintrack add sgb       --name "SGB 2023-24 S3" --date 2023-12-01 --units 50 --price 6200
```

### Add Transactions and Valuations

```bash
# Manual transaction
fintrack add txn --asset "Digital Gold" --type SELL --date 2024-09-01 --amount 30000 --units 5 --price 6000

# Manual valuation of real estate
fintrack add valuation --asset "My Flat" --value 13000000 --date 2025-01-01
```

### Goal Management

```bash
fintrack add goal --name "Retirement" --target 10000000 --date 2040-01-01 --asset "HDFC MF:50" --asset "PPF SBI:50"
fintrack add goal --name "Emergency Fund" --target 500000 --date 2026-12-31

fintrack update goal-allocation --goal "Retirement" --asset "HDFC MF" --pct 30
fintrack remove goal-allocation --goal "Retirement" --asset "HDFC MF"
fintrack delete goal --name "Retirement"
```

### Data Management

```bash
fintrack list assets      # List all assets
fintrack refresh-prices   # Refresh prices for all market assets
fintrack snapshot         # Create a portfolio snapshot
fintrack fetch-corp-actions   # NSE bonus, split and dividend events
fintrack backup           # Backup database to Google Drive (SQLite only; server not needed)
fintrack backup --folder my-custom-folder
```

### ITR Preparation

```bash
fintrack itr prepare  --pan ABCDE1234F --fy 2025-26
fintrack itr prefill  --pan ABCDE1234F --fy 2025-26 --file <pre-filled.json>
fintrack itr form16   --pan ABCDE1234F --fy 2025-26 --file <form16.pdf>
fintrack itr check    --pan ABCDE1234F --fy 2025-26   # what is still missing
fintrack itr generate --pan ABCDE1234F --fy 2025-26   # --confirm: although figures differ from the department's
fintrack itr download --pan ABCDE1234F --fy 2025-26 --out itr.json
fintrack itr revise   --pan ABCDE1234F --fy 2025-26   # copy a filed return, to correct it
```

**What you need**

| File | Where from | Needed? |
|---|---|---|
| Pre-filled JSON | Tax portal → e-File → Income Tax Returns → Download Pre-filled Data, for the right assessment year | Recommended: your details, bank accounts, salary, interest, TDS, challans and old losses |
| Form 16 PDF | Employer | For a salary: exemptions and deductions |
| Basic pay for the year | Your payslips | Only when your employer pays into NPS and the Form 16 has no annexure listing it |
| 26AS, AIS, challans | Tax portal | Only for what the pre-filled file lacks; the same tax is not counted twice |
| Last year's return JSON | Tax portal | Only without a pre-filled file |

**File a return** has five steps. The pre-filled file only fills what is empty. **Review** puts each figure beside the department's; where they differ you
keep yours, take theirs or type another. Anything left open needs one more confirmation before the file is made. Review also compares both tax regimes.

**What you own and owe (Schedule AL)** is needed above ₹1 crore of income. It fills itself in, at cost on 31 March, and shows where each figure comes from:
- Shares, funds, gold and deposits come from the tracker; a gold fund counts as a security, not jewellery
- The rest comes from your cards on the **Family** page, entered once. Home: `Cost`, `Share` (your part of the cost), `Address` ending in the PIN code.
  Vehicle: `Cost`. Loan: `Balance Owed`, `Balance As Of`, `Interest Rate`, `EMI`; the balance on 31 March is worked out, so update it after a prepayment.
  Life insurance: `Annual Premium`, `Started On`; the premiums paid count, not the cover
- Each year you type the savings balances and tick that the list is complete. Cash and anything else is kept from last year. A box changed by hand stays

**Late or revised.** Under Documents say which return it is. A late return can only use the new regime. A revised one needs the acknowledgement number and
date of the first; add the filed JSON, then **Revise it** makes a copy to correct.

**In the official utility** choose File Return, then "Import draft ITR filled in Online mode or import JSON generated from Excel/HTML utility", and attach
the file. Skip the questions, open each schedule and press Confirm. For Schedule AL it asks whether you own immovable property: if you own none, answer No
there, as the file has no place for it. Late interest and fees are worked out there too. Check everything, then submit there: the app never contacts the tax portal, and the
portal refuses the file if it is uploaded directly ("Invalid Software Provider ID").

---

## Price Feeds

Prices are refreshed daily by the schedule (see [Running by Itself](#running-by-itself)), and on demand with
`fintrack refresh-prices`.

| Asset class | Source | Staleness threshold |
|---|---|---|
| Mutual funds (NAV) | [mfapi.in](https://mfapi.in) | 1 day |
| NPS (NAV) | [npsnav.in](https://npsnav.in/api) — scheme auto-discovered by name | 1 day |
| Indian stocks | [yfinance](https://finance.yahoo.com/) (NSE/BSE) | 6 hours |
| US stocks + forex | yfinance | 6 hours |
| Gold and gold ETFs | yfinance | 6 hours |
| SGBs | NSE | 6 hours |

Each fetcher self-registers via `@register_fetcher`. Adding a new price source requires only a new class — no changes to existing files.

---

## Docker (Production / Single-Container)

The included `Dockerfile` builds a single container: the frontend is compiled to static files and served by the FastAPI backend on the same port. No separate frontend server needed.

```bash
# Build the image
docker build -t financial-tracker .

# Run with a persistent SQLite volume
docker run -p 8080:8080 \
  -v $(pwd)/data:/app/data \
  -e DATABASE_URL=sqlite:///./data/portfolio.db \
  -e API_TOKEN=changeme \
  financial-tracker
# App at http://localhost:8080
```

**Run migrations before first start:**
```bash
docker run --rm \
  -v $(pwd)/data:/app/data \
  -e DATABASE_URL=sqlite:///./data/portfolio.db \
  financial-tracker \
  alembic upgrade head
```

**Notes:**
- `NEXT_PUBLIC_API_URL` defaults to `/api` (relative, same-origin) at build time — override with `--build-arg NEXT_PUBLIC_API_URL=https://your-domain.com/api` if needed
- For PostgreSQL, set `DATABASE_URL=postgresql://user:pass@host/db`
- Port is configurable via the `PORT` environment variable (Cloud Run injects this automatically)

---

## Using the App

Open `http://localhost:3000` after starting both servers. The member selector in the top bar chooses whose holdings every
page shows (Goals use everyone's; Tax picks one PAN of its own).

| Tab | What it shows |
|---|---|
| Overview | Net worth, split into money added and growth; progress of all goals together; what needs attention; asset allocation against your targets; what each type returned |
| Holdings | Every holding in one table, open or closed, grouped by type or asset class, with all-time P&L and XIRR per group. A holding opens its lots and transactions |
| Goals | Progress of all goals together, then funding and projection of each: try a monthly amount and growth rate before saving. Share out all holdings on one screen; a closed holding drops out of its goals, and what replaces it is listed under "Not in any goal" |
| Tax | **This year:** estimated tax, total income, payments. **Save tax:** gains to take tax-free and losses to use. **File a return:** five steps to the ITR file |
| Family | Accounts, insurance, loans, property, utilities, contacts, documents and links |

The button in the top bar with the last update opens **Imports**: last and next check, Check now, waiting files, missing statements,
and recent imports with undo. The eye hides all amounts.

**Asset allocation.** Shares are of everything you hold, real estate included. Set a target for equity, debt or gold with **Edit targets**,
and the range you accept; outside it, Overview says how much to move or add. Real estate takes no target.

**Tax for each person.** Each PAN is taxed separately. With nothing else entered, interest, dividends and gains are the whole income, so a small
income falls in the low slabs. Under **Total income** add a rough salary, rent and other income; a Form 16 added under **File a return** takes the place
of the rough salary. Salary and rent carry over to the next year until you change them. Tax on the salary itself is left out, because the
employer deducts it. It is an estimate under the new regime; the return works out the exact tax and compares both regimes.

---

## Testing

```bash
cd backend

# Run all tests
uv run pytest

# With coverage report
uv run pytest --cov=app --cov-report=term-missing

# Run a specific file or test
uv run pytest tests/unit/test_fd_engine.py -v
uv run pytest tests/unit/test_fd_engine.py::test_function_name -v

# Unit or integration only
uv run pytest tests/unit/
uv run pytest tests/integration/
```

Coverage targets: overall ≥ 80%, engine functions ≥ 90%, importers ≥ 85%.

---

## Contributing

This is a personal project but contributions are welcome.

- **Architecture:** See `CLAUDE.md` for architecture decisions, coding standards, and DI patterns.
- **TDD:** All new code requires a failing test first. Red → Green → Refactor.
- **No business logic in API routes** — routes parse requests and return responses; all logic lives in services.
- **No `db.commit()` in repositories** — the UnitOfWork context manager owns all commits.
- **Figures are read through `PortfolioReader`** — it loads each table once per request, so pages do not slow down with every holding added.
- **New asset type:** Add a 3-line leaf class in `backend/app/services/returns/strategies/asset_types/` with `@register_strategy`, and import it in `strategies/registry.py`.
- **New price source:** Add a `@register_fetcher` class in `backend/app/services/price_feed.py` — no other file changes needed.
