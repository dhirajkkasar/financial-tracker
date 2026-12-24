# Contract Notes — Design

**Status:** Steps 1 and 2 built; steps 3 and 4 for review
**Date:** 2026-12-24
**Related:** `backend/app/importers/zerodha_importer.py`, `backend/app/services/imports/deduplicator.py`,
`backend/app/services/inbox/`, `2026-12-21-statement-inbox-automation-design.md`

## 1. Problem

Indian share trades are the one source that needs a routine manual download: the Zerodha tradebook. Until someone
remembers it, new trades are missing. Users of any other broker have to type every trade.

Brokers email a contract note for each trading day. The tracker should read those from the statements mailbox.

## 2. Goals / Non-goals

### Goals
1. Trades arrive without a manual step, for any household and, over time, any Indian broker.
2. Contract notes and tradebooks can be imported in any order, overlapping, and never double or lose a trade.
3. A new broker is a small reader plus a sample, not a new importer.

### Non-goals
- Logging in to a broker.
- Past trades: a new user imports the tradebook once.
- F&O, intraday and margin-funded (MTF) trades, currency and commodities. A file with any of them waits.

## 3. Alternatives

| Source | Finding | Decision |
|---|---|---|
| Kite Connect API, Kite MCP, Kite CLI | Trades of the current day only; login expires daily; one broker; the session can place orders | Dropped |
| Kite holdings | Units and average price, no purchase dates, which XIRR, tax and harvesting need | Dropped; CDSL already compares units |
| Weekly statement of funds and securities | Has columns for quantity, none for price or trade number | Dropped |
| Tradebook | Complete, but no scheduled email was found | Kept: past trades and an optional yearly check |
| Contract note | Emailed each trading day; has every field needed | **Chosen** |

## 4. What a note contains

Seen in three Zerodha notes, each with a single delivery purchase:
- Header: contract note number, trade date, PAN. The PDF opens with the holder's PAN in capitals.
- Summary per ISIN: bought and sold quantity, average price, value after brokerage.
- Annexure A, one row per trade: order number, trade number, times, `SYMBOL-SERIES/ISIN`, B/S, exchange, quantity,
  brokerage, net rate, net total.
- Charges for the whole note.

**Trade numbers are the tradebook's.** Two notes were compared with rows stored from the tradebook: number, date, ISIN,
units and amount were the same.

Not seen yet: a sale, several trades or pages, BSE, brokerage above zero, F&O, intraday, MTF, another broker.

## 5. Design

### 5.1 Identity of a trade (step 1, built)
A trade number alone is not unique: exchanges use numbers again on other days. The second trade was silently skipped.
- ID: `zerodha_v2_<trade number>_<date>_<BUY|SELL>`, for the tradebook and the contract note alike.
- Rows stored as `zerodha_<trade number>` stay as they are. `ParsedTransaction.former_txn_id` finds them, and counts only when
  date and type agree.
- The ISIN is left out on purpose. It can change with a split or be corrected, and the same trade would then be stored twice.
- A trade that was skipped before is added when its tradebook is imported again.

### 5.2 Shared core and broker readers (step 2)
- The core turns rows into transactions, runs the checks in 5.3 and is the same for every broker.
- A broker reader says how to recognise its note and how to get rows from its tables. It also names its ID prefix, so that a
  note and that broker's tradebook share IDs.
- Around it, a broker adds its signing domain to `PROVIDER_DOMAINS` and, if it is not the PAN, its password rule.
- A note of an unknown broker is recognised as a contract note and waits with "format not supported yet".
- A broker is added only with a real sample. Tests use made-up notes: the repo is public.

### 5.3 Checks: any failure makes the file wait
- Annexure quantity and value per ISIN equal the summary, bought and sold separately.
- Every row is understood, and is a delivery trade in equity, an ETF or an SGB.
- The same ISIN bought and sold on one day may be intraday, which is business income and not a capital gain.
- A stored trade has the same date, ISIN, side, units and price under another number.
- Existing inbox checks: PAN, more units sold than bought.

### 5.4 Price and charges
The price must be the one the tradebook has, before brokerage, or a trade would differ by source. With zero brokerage the net
rate is that price. With brokerage it is not certain, so such a note waits until a sample settles it. Charges are
not stored, as today with the tradebook.

### 5.5 Asset type (step 3)
Gold ETFs are recognised from 13 fixed symbols; any other gold ETF becomes a stock. Use the bundled fund list by ISIN,
keeping the symbols as a fallback. How silver and other ETFs are reported and taxed is to be settled in that step.

## 6. Order of work

1. Trade identity (5.1). **Built.**
2. Shared core and the Zerodha reader (5.2-5.4). **Built**, for the mailbox only: a note is locked with the PAN, which only the mailbox opens.
3. Asset type by ISIN (5.5).
4. Further brokers, one at a time, as samples arrive.
5. Later, marked `TODO` in `contract_note_importer.py`: intraday trades, then F&O. Both are business income, which needs ITR-3;
   the tracker prepares ITR-1 and ITR-2. Until then such a note waits.

## 7. Open questions

- The weekly statement and other Zerodha emails are not recognised, and wait if a filter forwards them.
- Which brokers to add first. Needs a volunteer with a sample.
