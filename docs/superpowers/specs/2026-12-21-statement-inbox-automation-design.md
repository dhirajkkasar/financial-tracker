# Statement Inbox Automation — Design

**Status:** Draft for review
**Date:** 2026-12-21
**Related:** `backend/app/services/imports/orchestrator.py`, `backend/app/services/imports/cas_reconciler.py`, `backend/app/importers/`, `backend/app/main.py`, `backend/backup.py`

---

## 1. Problem

Imports are already repeatable, but every statement is downloaded, unlocked and uploaded
by hand. Months get skipped and the tracker drifts from the real holdings without
anyone noticing.

Most providers already email a statement every month. The tracker should read those
emails, import what it can prove is right, and say clearly what is missing.

## 2. Goals / Non-goals

### Goals
1. Import emailed statements for every household member with no routine manual step.
2. Record **confirmed data only**. EPF monthly contributions are the one estimate.
3. Save without asking when all checks pass; otherwise hold the file for review.
4. Compare stored holdings with statement balances and report every difference.
5. Make every import undoable.
6. Refresh prices daily and email a monthly summary.

### Non-goals
- Logging in to any portal, storing portal passwords, or getting past a captcha.
- Sending statements to a third-party parser or an AI model.
- Predicting SIPs or RSU vests from a schedule.
- ITR inputs, which stay manual.
- Cloud hosting. §11 only keeps it possible.

## 3. Sources

| Source | Arrives | Used for | Work needed |
|---|---|---|---|
| CDSL consolidated statement (PDF) | Automatically, monthly | Mutual fund transactions in folios **and** demat; share, gold ETF and SGB counts | New importer |
| NPS statement (PDF) | Automatically, monthly | Tier I and II transactions and balances | New importer (today's reads CSV) |
| IBKR Trades Flex Query (CSV) | Emailed by IBKR once the user enables delivery | US trades | Existing importer |
| Fidelity open/closed lots (CSV) | Emailed by the user | Vests and sales | Existing importers |
| FD advice (PDF) | Emailed by the user | New and renewed FDs | New importer, HDFC first |
| EPF passbook (PDF), PPF statement (CSV) | Emailed by the user, yearly | Interest, corrections | Existing importers |
| Zerodha tradebook (CSV) | Emailed by the user **only when share counts differ** | Trade prices | Existing importer |
| CAMS/KFintech CAS (PDF) | Requested by the user as a backup | Months CDSL misses; exact dates | Existing importer + password |
| Paasa | To confirm with a sample | US trades | Not designed yet |

**Considered and dropped:** an MFU importer (lists only transactions placed through MFU;
its earlier arrival does not matter for a monthly run) and a Zerodha holdings importer
(CDSL carries the same counts). MFU is the first thing to add if CDSL proves unreliable.

## 4. Flow

```
member Gmail ──filter: forward──► statements mailbox
user ──────────email attachment──►        │ IMAP, read-only
                                          ▼
                     identify sender → unlock → detect type → resolve member
                                          ▼
                     ImportOrchestrator.preview → checks (§7)
                              │ all pass            │ any fail
                              ▼                     ▼
                           commit              "Waiting" on Imports page
                              └──────► reconcile balances ──► summary email
```

All parsing and saving goes through the existing `ImportOrchestrator`. The inbox is a new
way to feed it, not a second import path.

## 5. Schedule

An hourly tick inside the server decides what is due, using run times stored in the
database. Sleep or a powered-off Mac only delays work.

| Job | Due when |
|---|---|
| Price refresh + snapshot | Last success is more than 1 day old |
| Statement check | It is the 20th or later and this month's check has not succeeded |
| Summary email | Directly after a successful statement check |

- The 20th, because statements arrive between about the 3rd and the 20th. A check reads
  **every unprocessed message**, so later arrivals are picked up next month.
- If a whole month passes with the Mac off, the next start runs one check that covers it.
- **Check now** on the Imports page and `fintrack inbox check` run it on demand.
- Off unless `INBOX_SYNC_ENABLED=1`, so tests and development are unaffected.
- A launchd agent starts the server at login. It must be stopped before running a
  development server on the same port; the README will say so.

## 6. Reading the mailbox

**Access.** `imaplib` with an app password for a Gmail account that holds nothing but
statements. The mailbox is opened read-only: nothing is marked, moved or deleted. The
app password can read and send for that account, which is why it must not be a personal one.

**Trust.** A message is used only if its sender is on the allow-list (provider addresses
in config, member addresses in the database) **and** Gmail's own `Authentication-Results`
header shows DKIM passing for that sender's domain. Others are listed as ignored. Step 1
must confirm that this header still passes on forwarded mail. Email text is never
followed as an instruction, and links are never opened.

**Passwords.** Rules are configured per provider; they are not read from the email.

| Provider | Password |
|---|---|
| CDSL | PAN, capitals |
| NPS | First four letters of name + date of birth as `DDMM` (letter case to confirm in tests) |
| CAMS | One fixed password the user always sets on the request form |

A file is tried only against the members of this household, using that provider's rule.
Files are unlocked in memory; neither the unlocked nor the original file is written to disk.

**Secrets.** App password, dates of birth and the CAMS password live in macOS Keychain
behind an `ISecretStore` protocol. They never go in the database, `.env`, logs or API
responses. `fintrack inbox setup` prompts for them.

**Member.** Resolved from the strongest evidence available: PAN in the document → name on
the document → address the email was originally sent to or from. Conflicting evidence, or
none, holds the file. An FD advice has a name but no PAN, so it relies on the name.

**File type.** Detected from content (headings, CSV headers), never from the filename.

## 7. When an import saves itself

All of these must hold. Otherwise the file waits, with the failed check as its reason.

1. Sender trusted, file unlocked, type and member certain.
2. The importer reports no errors or warnings.
3. Printed balances add up: opening + transactions = closing, for each fund or scheme.
4. Tracker units before the statement equal its opening units, and after it, its closing units.
5. No ambiguous match (§8).
6. Fidelity open lots: every lot that would be pruned is explained by a sale in the
   closed-lots data. A snapshot alone must not make shares disappear.

A failure in one file never blocks the others. "Waiting" stores the message reference and
reason, not the file: approving it fetches the message again, so nothing depends on the
15-minute in-memory `PreviewStore`.

## 8. Importers and matching

### Mutual funds: CDSL and CAMS
The same purchase appears in both, sometimes with dates a few days apart. `txn_id` alone
cannot match them, and neither can today's reconciler, which needs equal dates.

- A row matches a stored one when **member, fund, units and amount are equal and the dates
  are at most 7 days apart**. Each stored row matches at most once, nearest date first, so
  two equal purchases stay two.
- **CAMS is the authority on dates.** CDSL first, CAMS later: the row is updated in place
  through the existing `ImportResult.superseded`. CAMS first, CDSL later: skipped.
- More than one equally good match is ambiguous and waits for review.
- New ID: `cdsl_v1_` + SHA-256(folio, date, amount, units, kind, occurrence). No
  description or fund name, for the same reason as `cas_v2_`.
- Fund identity, face-value changes, segregated units and reinvested dividends follow the
  existing CAS rules. That logic is shared, not copied.

If a CDSL month is missing on the 20th, or opening units disagree, the Imports page and
summary ask for a CAMS statement covering the gap, with exact dates.

The sample has overlapping Hindi and English text, though the transaction and holding rows extract
cleanly. It contained purchases only, so redemption, switch and dividend rows are held
for review until each has been seen in a real statement.

### Demat holdings check
Counts for shares, gold ETFs and SGBs are compared with the tracker and never imported:
the statement has no trade price. A difference asks for a tradebook. Matching is by ISIN;
holdings with an old or missing ISIN are corrected once, as part of this step.

### NPS PDF
- One file holds both tiers. Each scheme lists opening balance, rows and closing balance.
- Scheme names have changed over time (for example a new suffix), so names are normalised
  and mapped to the existing asset. An unknown scheme waits; it never creates an asset
  automatically, because a near-duplicate would split the holding.
- Rows already imported from CSV are matched on scheme, units, amount and nearby date.
- Fee deductions are `BILLING`. The sample month had none, so the first is held for review.

### FD advice
- Creates the FD from principal, rate, start and maturity dates.
- The bank's printed maturity amount is checked against `fd_engine`; a difference above
  0.1% is held. This also verifies the compounding assumption.
- Matched to an existing FD on member, bank, principal and start date, so manual entries
  are not doubled. A renewal is a new FD.
- One parser per bank. HDFC first; SBI and ICICI follow when samples exist.

### US holdings
- **Exchange rate:** SBI TT buying rate, last published day of the month before the
  transaction, from the archive `foreign_market_data.py` already reads. It fills the
  existing monthly `exchange_rates` input. A missing rate holds the file.
- **Fidelity ticker:** from the email subject, else a configured default.
- **Restating:** sales from 1 April 2026 and the purchase cost of the shares sold move to
  SBI rates. Earlier sales keep their rates, to match filed returns. A one-off command
  prints before and after, and changes nothing until confirmed.

### EPF
`EPF_AUTOFILL_ON_STARTUP=1`. The passbook adds interest and corrects amounts; its
contribution IDs already match the auto-filled ones when the amounts agree. When they
differ, the passbook row replaces the auto-filled row for that month.

## 9. Storage and undo

| Table | Purpose |
|---|---|
| `sync_runs` | Job, start, end, result. Drives §5 |
| `inbox_messages` | Message ID, attachment SHA-256, sender, received date, type, member, status, reason, batch |
| `import_batches` | Source, member, period, counts, time, undone at |
| `import_changes` | Batch, table, row ID, action, row before, row after |
| `member_emails` | Addresses belonging to each member |

**Status:** `imported`, `waiting`, `ignored`, `failed`. The attachment hash prevents the
same file being processed twice when it is forwarded again.

**Undo.** An import can insert, update in place, rescale and prune, so deleting its new
rows is not enough. Each batch records the before and after of every row it touches, in the same
database transaction, and undo restores them. Undo is refused if a later batch or a manual
edit changed the same rows; the page names what has to be undone first.

**Backup.** Before the first write of a run, the database is copied using the WAL-safe
approach in `backup.py`. The last six copies are kept locally.

## 10. What the user sees

**Imports page:** last and next check, **Check now**, waiting files with reasons and
Approve / Dismiss, recent imports with Undo, missing statements, and balance differences.

**Mac notification:** only when something is waiting, missing or failed.

**Monthly email**, sent from the statements mailbox to the user only:
- net worth and change since last month
- returns by asset type, using the same API figures as the home page
- what was imported
- what is waiting, missing or different
- FDs maturing in the next 45 days

It contains amounts by the user's choice, but no PAN, account or folio numbers.

**API:** `GET /api/inbox/status`, `POST /api/inbox/check`,
`POST /api/inbox/messages/{id}/approve`, `POST /api/inbox/messages/{id}/dismiss`,
`GET /api/import/batches`, `POST /api/import/batches/{id}/undo`. The CLI stays a thin client.

## 11. Structure

```
services/inbox/
  mailbox.py       IMailbox protocol, ImapMailbox
  secrets.py       ISecretStore protocol, KeychainSecretStore
  identify.py      sender trust, unlock, file type, member
  inbox_service.py fetch → identify → preview → checks → commit
  checks.py        the rules in §7 (pure)
  scheduler.py     due-job decisions (pure) + hourly tick
  summary.py       monthly email content
  notifier.py      INotifier: email, Mac notification
services/imports/
  batch_recorder.py    records changes, performs undo
  statement_matcher.py cross-source matching (§8), used with cas_reconciler
importers/
  cdsl_cas_importer.py, nps_pdf_importer.py, fd_advice_importer.py
```

Wiring stays in `api/dependencies.py`; repositories never commit. Mailbox, secrets and
notifier sit behind protocols, so a later move to a private server replaces those three
only.

## 12. Testing

Test-first, following `CLAUDE.md`.

- **The repo is public:** fixtures are synthetic. Real statements are used only through
  `-m smoke`, from git-ignored files.
- **Matching:** CDSL→CAMS and CAMS→CDSL both end with one row; equal same-day purchases
  stay two; re-importing changes nothing.
- **Checks:** one test per rule in §7 showing the file waits and nothing is written.
- **Undo:** insert, in-place update, rescale and prune each return the database to its
  previous contents; undo is refused after a later change.
- **Schedule:** fake clock covering the 19th/20th, a month asleep, a failed run and a second
  start on the same day.
- **Trust:** spoofed sender, failed DKIM, wrong password, another person's PAN.
- **Acceptance:** importing a real month that is already in the tracker adds nothing, and
  every closing balance matches.

## 13. Build order

Each step is usable on its own.

1. Mailbox, passwords, checks, batches and undo, Imports page, schedule and daily prices,
   using the importers that exist today. SBI rates. EPF auto-fill on.
2. CDSL importer, cross-source matching, demat check.
3. NPS PDF importer.
4. HDFC FD advice.
5. IBKR by email, and the rate restatement.
6. Monthly summary email. Until then, problems show on the Imports page and as Mac
   notifications.
7. Paasa, once a sample shows what it exports.

**Before step 1,** close the existing gaps with today's importers, so that opening-balance
checks start from correct holdings. **The user** creates the mailbox and app password, and
sets up forwarding in each member's Gmail.

## 14. Open items

| Item | Effect if the answer is bad |
|---|---|
| Does DKIM still pass on forwarded mail? | Fall back to checking the forwarding member's address |
| Does CDSL arrive every month? | CAMS more often, or add MFU |
| Do the other members receive a CDSL statement? | CAMS after each of their purchases |
| Does Paasa export trades with date, price and quantity? | It cannot be tracked properly from email |
| Layout of NPS fees, and of CDSL redemptions, switches and dividends | Held for review until seen |
