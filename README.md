# Financial Portfolio Tracker

A personal, local-first investment portfolio tracker for Indian investors. Tracks equities, mutual funds, fixed deposits, PPF/EPF/NPS, US stocks, gold, real estate, and RSUs — with accurate XIRR/CAGR, FIFO tax lot tracking, goal funding, and automated price feeds.

## Features

- **Portfolio overview** — invested, current value, current P&L, all-time P&L, XIRR across all asset types
- **Asset types** — Indian stocks, US stocks, mutual funds, FD/RD, PPF, EPF, NPS, gold, SGBs, real estate, RSUs
- **Live price feeds** — MF NAV (mfapi.in), NPS NAV (npsnav.in), stocks/gold (yfinance), refreshed on-demand
- **FIFO lot engine** — per-lot unrealized/realized gains, short-term vs long-term classification
- **Tax module** — FY-aware gains with loss set-off, the ₹1.25L LTCG exemption, and your own income for slab and surcharge. Funds are taxed by what they hold (Indian shares, overseas, gold, debt)
- **Tax harvesting** — how many units to sell to use the unused exemption, and which losses save tax this year
- **ITR preparation** — offline ITR-1/ITR-2 JSON for the official Common Offline Utility, from Form 16 and your portfolio
- **Goals** — allocate assets to financial goals, SIP calculator, progress tracking
- **Idempotent imports** — CSV/PDF imports: Zerodha, PPF, EPF, NPS, CAS (CAMS/KFintech), Fidelity lots, IBKR trades
- **Personal info** — store bank accounts, MF folios, identity docs, insurance details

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
```

**Frontend** (`frontend/.env.local`):
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

---

## Downloading Statements

### Mutual Funds (CAS PDF)
1. Go to [CAMS Consolidated Account Statement](https://www.camsonline.com/Investors/Statements/Consolidated-Account-Statement)
2. Select statement type: **Detailed**
3. Set folio listing to: **With zero balance folios**
4. Download the PDF — **remove the password from the PDF** before importing (the importer does not support password-protected files)

### Indian Stocks (Zerodha)
1. Log in to Zerodha and download the **year-wise tradebook** CSV for each financial year
2. Import files **sequentially from oldest to newest year** — order matters for correct FIFO lot computation

### NPS
1. Log in to [Protean CRA](https://cra.nps-proteantech.in/CRA/)
2. Download **transaction statements** for both Tier 1 and Tier 2 accounts, for each year
3. Import files **sequentially from oldest to newest year**

### EPF
1. Log in to [EPFO Member Passbook](https://passbook.epfindia.gov.in/MemberPassBook/login)
2. Download **year-wise PDF statements**

### PPF
1. Download the account statement in **CSV format** (currently supports SBI PPF statements)

### US Stocks / RSUs (Fidelity)
1. For one ticker, download the **open lots** and **closed lots** CSVs
2. Ensure the amounts are in **USD**
3. Email both files to the statements mailbox (ticker in the subject if you hold more than one), or import them with `--ticker`

Open lots are a snapshot: importing a newer export replaces that ticker's earlier open lots.

### US Stocks (Interactive Brokers)
1. Create an **Activity Flex Query** with the **Trades** section and export it as CSV
2. Only USD stock trades are imported; dividends, options and withholding tax are skipped

### Fixed Deposits
Use the bank's deposit advice PDF (HDFC, ICICI and SBI are read). For another bank, enter the FD with `fintrack add fd`.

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

Once the statements mailbox is set up (`fintrack inbox setup`), email the files there and run `fintrack inbox check` instead: the
commands below are then refused.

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

### Running by Itself

With `INBOX_SYNC_ENABLED=1` the server checks every hour what is due, from the runs it has stored, so a Mac that was asleep or off
catches up when it is back:

- **Prices and a snapshot** (the Net Worth chart) once a day
- **The statement check** once a month, from the 20th; a month missed is caught up by the next check. A real **Check now** counts
- After the monthly check, an email from the statements mailbox to the default member's own address: net worth and its change,
  returns by type, what came, what waits or is missing, and FDs maturing in 45 days. Amounts are in; PANs, account numbers
  and file names are not
- A Mac notification when a file waits for you. A failed run is tried again an hour later; `GET /api/inbox/status` shows the last error

EPF has no monthly statement, so `EPF_AUTOFILL_ON_STARTUP=1` adds each month's contribution with the last month's amounts. When a
passbook is imported, its row takes the place of the estimate for the same month.

A login agent starts the server with both set:

```bash
cd backend
scripts/login_agent.sh install   # now and at every login; log in ~/Library/Logs/fintrack.log
scripts/login_agent.sh stop      # before `uvicorn --reload` on port 8000; `start` to bring it back
scripts/login_agent.sh remove
```

Migrations still need `uv run alembic upgrade head` after pulling, then `stop` and `start`.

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
fintrack itr form16   --pan ABCDE1234F --fy 2025-26 --file <form16.pdf>
fintrack itr check    --pan ABCDE1234F --fy 2025-26   # what is still missing
fintrack itr generate --pan ABCDE1234F --fy 2025-26
fintrack itr download --pan ABCDE1234F --fy 2025-26 --out itr.json
```

Import the downloaded JSON into the official Common Offline Utility, then review and file it there. The app never contacts the tax portal.

---

## Price Feeds

Prices are fetched only on demand, with `fintrack refresh-prices`.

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

Open `http://localhost:3000` after starting both servers. Navigate the tabs:

| Tab | What it shows |
|---|---|
| Overview | Net worth, asset allocation, recent performance |
| Stocks | Indian stock holdings and lots |
| Mutual Funds | MF portfolio with SIP tracking |
| Deposits | FDs and RDs with maturity calculations |
| PPF / EPF / NPS | Retirement accounts |
| US Stocks | US market investments and RSUs |
| Gold | Physical gold, gold ETFs and SGBs |
| Real Estate | Property valuations |
| Goals | Financial goal tracking and progress |
| Tax | Your income, realized/unrealized gains, profit and loss harvesting |
| ITR | Return preparation, regime comparison, JSON download |
| Personal Info | Bank accounts, insurance, identity docs |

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
- **New asset type:** Add a 3-line leaf class in `backend/app/services/returns/strategies/asset_types/` with `@register_strategy`, and import it in `strategies/registry.py`.
- **New price source:** Add a `@register_fetcher` class in `backend/app/services/price_feed.py` — no other file changes needed.
