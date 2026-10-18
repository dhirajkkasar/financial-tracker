# ITR Preparation Utility — Phases E, F, G Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the offline ITR utility from "single-year ITR-2 (new regime)" to full multi-year loss carry-forward, foreign assets/income, and the old regime / ITR-1 / UI surface.

**Architecture:** Phases A–D already ship `engine/itr/*` (pure), `ItrService` (assembly), `ItrJsonService` (build→validate→persist), `api/itr.py`, and `fintrack itr`. This plan adds: a per-AY `schedule_cfl`/`schedule_bfla` engine and carry-forward write-back (E); `schedule_fa`/`schedule_fsi` engines, a country-code lookup read from the schema, and Rule 115 FX (F); an old-regime tax path, Chapter VI-A, a side-by-side comparison, an `Itr1Builder`, the `/itr` frontend page, and docs (G).

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy, Alembic, PyYAML, Pydantic, `jsonschema`, pytest; Next.js/TypeScript for the UI.

**Spec:** `docs/superpowers/specs/2026-10-16-itr-preparation-design.md` (§8 schedules, §9 persistence, §12 phasing, §13 risks)
**Prior plan:** `docs/superpowers/plans/2026-10-16-itr-preparation.md` (Phases A–D, shipped)

## Global Constraints

- **Offline only.** No network at runtime. The official schema for an AY/form is bundled under `app/config/itr_schemas/AY<ay>/`; a builder **refuses** to emit when it is absent (`MissingItrSchemaError`).
- **Never commit real taxpayer data.** Fixtures are synthetic; a synthetic individual PAN must have `P` in position 4 (`ABCPE1234F`).
- **Amounts:** DB money on transactions is signed integer **paise**; tax tables use **Float INR**. ITR JSON values are **integers, nearest rupee, half-up** (`_r`).
- **Copy rule:** output is *imported into the Common Offline Utility* — never "upload to the portal".
- Every task is **test-first**. Run `cd backend && uv run pytest -q --no-cov` before each commit; keep the suite green. `uv sync --extra dev` (plain `uv sync` drops dev deps).
- Schemas with `additionalProperties:false` and `minItems:1` on row arrays: **omit** the schedule when it would be empty (existing pattern: `body.pop(...)`).
- Builders overlay real values onto the **schema-derived skeleton** (`builders/common.py`); never hand-write totals-only nodes.

## Review Focus

Inputs/conditions the spec implies but no single task's happy-path test covers — each gets a test in its owning task:

1. **Carry-forward rows written twice** (assemble + generate, or a re-generate) must be idempotent — replacing, never doubling. Owning task: E1/E4.
2. **B/f losses larger than current gains** — remainder must stay in CFL under the right prior-AY block and *not* be re-recorded as a new current-year loss. Owning task: E2/E4.
3. **A foreign asset held all year but with no transactions this year** (e.g. a US stock not sold) still needs a ScheduleFA row from opening/closing overrides. Owning task: F1/F2.
4. **`CountryCodeExcludingIndia` is the ITD's dialing-code list (US = `"1"`), not ISO-3166** — a guessed ISO code fails the schema enum. Owning task: F1.
5. **Old regime must never silently apply new-regime slabs/rebate** — an unknown/old regime label must raise, not fall back. Owning task: G1.

---

## Phase E — Loss carry-forward & multi-year

### Task E1: Carry-forward store — idempotent replace + date of filing

**Files:**
- Modify: `backend/app/models/tax_loss_carryforward.py`
- Modify: `backend/app/repositories/tax_loss_carryforward_repo.py`
- Create: `backend/alembic/versions/<rev>_carryforward_date_of_filing.py`
- Test: `backend/tests/unit/test_tax_loss_carryforward_repo.py`

**Interfaces:**
- Consumes: `TaxLossCarryForward`, `LossType` (existing).
- Produces:
  - `TaxLossCarryForward.date_of_filing: Optional[str]` (new nullable column, `YYYY-MM-DD`).
  - `TaxLossCarryForwardRepository.set_amount(member_id, fy_label, loss_type, amount_inr, expires_fy_label, date_of_filing=None) -> TaxLossCarryForward` — **replaces** the row's `amount_inr`/`remaining_inr` (idempotent).
  - `upsert(...)` keeps its existing *additive* behaviour (used by the legacy tax path); unchanged signature.

- [ ] **Step 1: Write the failing tests**

```python
def test_set_amount_is_idempotent(db):
    repo = TaxLossCarryForwardRepository(db)
    a = repo.set_amount(1, "2025-26", LossType.STCL, 25_000.0, "2033-34", "2026-07-31")
    b = repo.set_amount(1, "2025-26", LossType.STCL, 25_000.0, "2033-34", "2026-07-31")
    assert a.id == b.id
    assert b.amount_inr == 25_000.0 and b.remaining_inr == 25_000.0
    assert b.date_of_filing == "2026-07-31"


def test_set_amount_replaces_a_prior_value(db):
    repo = TaxLossCarryForwardRepository(db)
    repo.set_amount(1, "2025-26", LossType.STCL, 25_000.0, "2033-34")
    row = repo.set_amount(1, "2025-26", LossType.STCL, 10_000.0, "2033-34")
    assert row.amount_inr == 10_000.0 and row.remaining_inr == 10_000.0


def test_upsert_still_accumulates(db):
    repo = TaxLossCarryForwardRepository(db)
    repo.upsert(1, "2025-26", LossType.LTCL, 5_000.0, "2033-34")
    row = repo.upsert(1, "2025-26", LossType.LTCL, 5_000.0, "2033-34")
    assert row.amount_inr == 10_000.0
```

- [ ] **Step 2: Run to verify it fails** (`set_amount` missing, `date_of_filing` missing).
- [ ] **Step 3: Implement** the model column, the repo method (`get` → update fields or insert; `flush` + `refresh`), and a batch-safe migration (`op.add_column`, nullable).
- [ ] **Step 4: Run to verify it passes.**
- [ ] **Step 5: Commit** `feat(itr): idempotent carry-forward store + filing date`.

### Task E2: `schedule_cfl` — per-prior-AY blocks + summaries (pure)

**Files:**
- Create: `backend/app/engine/itr/schedule_cfl.py`
- Test: `backend/tests/unit/test_itr_schedule_cfl.py`

**Interfaces:**
- Consumes: nothing (pure).
- Produces:
  - `BroughtForwardLoss(loss_type: str, ay_label: str, amount: float, remaining: float, filing_date: str)` dataclass.
  - `build_schedule_cfl(*, current_ay: str, brought_forward: list[BroughtForwardLoss], setoff_stcl: float, setoff_ltcl: float, created_stcl: float, created_ltcl: float) -> dict` — returns a `ScheduleCFL` node (all required keys, integers) ready to overlay onto the skeleton.

**Rules encoded (source: spec §8 + schema shapes):**
- `CarryFwdLossDetail` blocks (`LossCFFromPrevYrToAY`, `…2nd…`, `…3rd…`, `…4th…`) require `DateOfFiling`; `CarryFwdWithoutLossDetail` blocks (`…5th…`–`…8th…`) too. Block index = `(current_ay_year - loss_ay_year) + 1`.
- A loss whose block index > 8 is **expired** → dropped, and a warning is produced (assert in builder test).
- `TotalOfBFLossesEarlierYrs` = full opening pool (STCG+LTCL); `AdjTotBFLossInBFLA` = amount set off; `CurrentAYloss` = created this year; `TotalLossCFSummary` = remaining after set-off.

- [ ] **Step 1: Write the failing tests** (hand cases):

```python
def test_prev_year_stcl_lands_in_prev_year_block():
    cfl = build_schedule_cfl(
        current_ay="2026-27",
        brought_forward=[BroughtForwardLoss("STCL", "2025-26", 50_000, 50_000, "2025-07-31")],
        setoff_stcl=20_000, setoff_ltcl=0, created_stcl=0, created_ltcl=0,
    )
    blk = cfl["LossCFFromPrevYrToAY"]["CarryFwdLossDetail"]
    assert blk["TotalSTCGPTILossCF"] == 50_000 and blk["DateOfFiling"] == "2025-07-31"
    assert cfl["TotalOfBFLossesEarlierYrs"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 50_000
    assert cfl["AdjTotBFLossInBFLA"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 20_000
    assert cfl["TotalLossCFSummary"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 30_000


def test_third_year_ago_uses_plain_detail_block():
    # AY 2026-27 minus AY 2023-24 = 3rd block; must be a CarryFwdLossDetail shape.
    cfl = build_schedule_cfl(
        current_ay="2026-27",
        brought_forward=[BroughtForwardLoss("LTCL", "2023-24", 10_000, 10_000, "2023-07-31")],
        setoff_stcl=0, setoff_ltcl=0, created_stcl=0, created_ltcl=0,
    )
    assert "LossCFFromPrev3rdYearFromAY" in cfl
    assert cfl["LossCFFromPrev3rdYearFromAY"]["CarryFwdLossDetail"]["TotalLTCGPTILossCF"] == 10_000


def test_expired_loss_is_dropped():
    cfl = build_schedule_cfl(
        current_ay="2026-27",
        brought_forward=[BroughtForwardLoss("STCL", "2017-18", 5_000, 5_000, "2017-07-31")],
        setoff_stcl=0, setoff_ltcl=0, created_stcl=0, created_ltcl=0,
    )
    assert cfl["TotalOfBFLossesEarlierYrs"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 0
```

- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Implement** the pure builder (block-index mapping, Two shapes, integer rupees).
- [ ] **Step 4: Run to verify it passes.**
- [ ] **Step 5: Commit** `feat(itr): ScheduleCFL pure builder with prior-AY blocks`.

### Task E3: `schedule_bfla` + builder wiring for CFL/BFLA + validator tie

**Files:**
- Create: `backend/app/engine/itr/schedule_bfla.py`
- Modify: `backend/app/engine/itr/builders/itr2_ay2026.py` (`_schedule_cfl`, new `_schedule_bfla`)
- Modify: `backend/app/engine/itr/schema_validation.py` (tie CFL↔BFLA via `AdjTotBFLossInBFLA`)
- Test: `backend/tests/unit/test_itr_schedule_bfla.py`, extend `test_itr2_builder_ay2026.py`, `test_itr_schema_validation.py`

**Interfaces:**
- Consumes: `draft.setoff`, `draft.carryforward.brought_forward` (now a list of per-AY dicts), `draft.gross`.
- Produces: `build_schedule_bfla(*, stcg_111a, stcg_slab, ltcg_112a, ltcg_other, setoff) -> dict` producing the `ScheduleBFLA` node: fills `STCG20Per.IncBFLA` (`IncOfCurYrUndHeadFromCYLA` = STCG111A **before** b/f set-off; `BFlossPrevYrUndSameHeadSetoff` = b/f STCL applied here), `STCGAppRate`, `LTCG12_5Per`, and `TotalBFLossSetOff.IncBFLA` (STCL+LTCL applied); `IncomeOfCurrYrAftCYLABFLA` = sum after both.

**Validator change (justified):** rules 234/235 tie BFLA set-off to CFL's *adjusted* b/f total. Change `_check_cfl_bfla_tie` to compare `AdjTotBFLossInBFLA` (falling back to `TotalOfBFLossesEarlierYrs` when `AdjTotBFLossInBFLA` is absent) against `ScheduleBFLA.TotalBFLossSetOff`. Update the existing test that asserted the old cell.

- [ ] **Step 1: Write the failing tests** — `build_schedule_bfla` hand case: STCG 111A 15,000 with b/f STCL 5,000 → `STCG20Per.IncBFLA.IncOfCurYrUndHeadFromCYLA==15000`, `BFlossPrevYrUndSameHeadSetoff==5000`, `IncOfCurYrAfterSetOffBFLosses==10000`, `TotalBFLossSetOff.IncBFLA.IncOfCurYrUndHeadFromCYLA==5000`.
- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Implement** `schedule_bfla.py`; wire `_schedule_bfla` into `build()`; switch `_schedule_cfl` to the E2 builder; adjust the validator tie.
- [ ] **Step 4: Run** the builder + validation tests, then the full suite.
- [ ] **Step 5: Commit** `feat(itr): ScheduleBFLA + full CFL wiring; fix 234/235 tie cell`.

### Task E4: seed prior blocks + idempotent write-back at generate time

**Files:**
- Modify: `backend/app/services/itr_service.py` (`_seed_fixed_blocks`, new `write_back_carryforwards`)
- Modify: `backend/app/services/itr_json_service.py` (call write-back after a successful generate)
- Modify: `backend/app/services/itr_assembler.py` (`_apply_setoff` returns **current-year-only** `new_cf`; carry b/f per-AY)
- Test: `backend/tests/unit/test_itr_assembler.py`, `backend/tests/integration/test_itr_carryforward.py`

**Interfaces:**
- `ItrService.write_back_carryforwards(return_id) -> None` — reads the persisted draft, and for each of STCL/LTCL calls `set_amount(member, fy, type, created_this_year, expires, date_of_filing=today)` when > 0, else `delete`s a stale current-fy row. Idempotent per AY.
- `_seed_fixed_blocks` additionally copies prior `foreign.fa_asset_overrides` **opening balances** only (assets carried forward), never prior-year gains. (Consumed by F1.)
- `assemble_draft`'s `carryforward.brought_forward` becomes a list of `{loss_type, ay_label, amount, remaining, filing_date}` so E2's builder can place per-AY blocks.

- [ ] **Step 1: Write the failing tests**

```python
def test_assemble_brought_forward_is_per_ay(db, client):  # integration helper seeds a prior-year STCL row
    ...
    assert draft["cf"]["brought_forward"] == [
        {"loss_type": "STCL", "ay_label": "2025-26", "amount": 50000.0,
         "remaining": 50000.0, "filing_date": "2025-07-31"}
    ]


def test_setoff_new_cf_is_current_year_only():
    # b/f STCL 80,000 with only 20,000 of gains -> created_this_year.stcl == 0,
    # and the b/f remainder (60,000) is NOT re-created.
    ...


def test_generate_writes_back_once(client, db):
    # generate twice; assert exactly one carry-forward row for (member, fy, STCL)
    # with the draft's value (not doubled).
    ...


def test_write_back_clears_stale_row_when_no_loss(client, db):
    ...
```

- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Implement** the assembler `new_cf` fix (current-year only), `write_back_carryforwards`, the generate hook, and the seeding extension.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** `feat(itr): per-AY carry-forward + idempotent write-back on generate`.

### Task E5: AY-parametrised ITR-2 builder + schema-gated AY 2025-26

**Files:**
- Modify: `backend/app/engine/itr/builders/itr2_ay2026.py` → extract `Itr2Builder` base; keep `Itr2BuilderAY2026`
- Create: `backend/app/engine/itr/builders/itr2_ay2025.py`
- Modify: `backend/app/services/itr_json_service.py` (map `MissingItrSchemaError` → `ValidationError`)
- Test: `backend/tests/unit/test_itr2_builder_ay2026.py` (unchanged green = the refactor is behaviour-preserving); `backend/tests/unit/test_itr2_builder_registry.py`

**Interfaces:**
- `Itr2Builder` base exposes AY-specific class attrs (`ay_label`, `assessment_year`, `filing_due_date`, `sw_created_by`) and a `creation_floor` date used by `_creation_info`.
- `Itr2BuilderAY2025` sets `ay_label="2025-26"`, `assessment_year="2025"`, `filing_due_date="2025-07-31"`, `creation_floor=date(2025,4,1)`.
- Its build path is **schema-gated**: `load_itr_schema("2025-26","ITR-2")` raises `MissingItrSchemaError` until the official file is dropped in; `build_document` translates that to a clear 422.

- [ ] **Step 1: Write the failing tests** — registry resolves `("ITR-2","2025-26")`; building raises `ValidationError` mentioning the missing bundled schema; a monkeypatched schema dir makes it build (guards the wiring).

- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Implement** the base extraction + subclass + error mapping.
- [ ] **Step 4: Run** the full suite (AY-2026 tests must stay green untouched).
- [ ] **Step 5: Commit** `feat(itr): AY-parametrised ITR-2 builder + AY 2025-26 stub`.

---

## Phase F — Foreign assets & income

### Task F1: Country-code lookup + `schedule_fa` pure builder

**Files:**
- Create: `backend/app/engine/itr/schedule_fa.py`
- Test: `backend/tests/unit/test_itr_schedule_fa.py`

**Interfaces:**
- Produces:
  - `country_code(name: str, *, excluding_india: bool = True) -> str` — reads the enum from `load_itr_schema(ay, "ITR-2")`; uses a small **explicit** name→dialing-code map for supported countries (`"UNITED STATES OF AMERICA" -> "1"`) and asserts the result is in the schema enum; raises `ValueError` for an unsupported/absent code (never ISO-guesses).
  - `ForeignAssetRow` dataclass (entity, country, zip, nature, acquire_date, initial, peak, closing, gross_paid, gross_proceeds).
  - `build_schedule_fa(rows, *, calendar_year: int, overrides: list[dict]) -> dict | None` — one `DtlsForeignEquityDebtInterest` row per asset; returns `None` when there are no rows (so the builder omits the schedule).
  - `calendar_year_window(fy_label) -> tuple[date, date]` — ScheduleFA is the **calendar year** ending in the FY.

- [ ] **Step 1: Write the failing tests**

```python
def test_us_maps_to_dialing_code_one():
    assert country_code("UNITED STATES OF AMERICA") == "1"   # in the schema enum, not ISO 840


def test_unknown_country_is_refused():
    with pytest.raises(ValueError):
        country_code("ATLANTIS")


def test_calendar_year_window():
    assert calendar_year_window("2025-26") == (date(2025,1,1), date(2025,12,31))


def test_fa_row_is_complete():
    fa = build_schedule_fa([ForeignAssetRow(...)], calendar_year=2025, overrides=[])
    row = fa["DtlsForeignEquityDebtInterest"][0]
    assert row["CountryCodeExcludingIndia"] == "1"
    assert row["ClosingBalance"] == ... and row["PeakBalanceDuringPeriod"] == ...


def test_no_rows_returns_none():
    assert build_schedule_fa([], calendar_year=2025, overrides=[]) is None
```

- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Implement** the lookup + builder (all 12 required fields; `NatureOfEntity` default `"LISTED FOREIGN COMPANY"`).
- [ ] **Step 4: Run.**
- [ ] **Step 5: Commit** `feat(itr): ScheduleFA builder + schema-read country codes`.

### Task F2: Wire ScheduleFA into the builder + derive rows from STOCK_US

**Files:**
- Modify: `backend/app/services/itr_assembler.py` (derive FA rows from the summary; honour `foreign.fa_asset_overrides`)
- Modify: `backend/app/engine/itr/builders/itr2_ay2026.py` (`_schedule_fa`, and set `AssetOutIndiaFlag`)
- Test: extend `test_itr_assembler.py`, `test_itr2_builder_ay2026.py`

**Interfaces:**
- Assembler emits `draft.foreign_assets: list[dict]` (one per foreign holding) and `draft.has_foreign_assets: bool`.
- Builder overlays `ScheduleFA` (omitting it when empty) and sets `AssetOutIndiaFlag = "YES"` iff the flag is true — so rule 746 becomes satisfiable.

- [ ] **Step 1: Failing tests**: a US holding that was **not sold** this year (only opening/closing via `fa_asset_overrides`) produces a FA row (Review Focus #3); `AssetOutIndiaFlag=="YES"` and rule 746 passes; with no foreign assets the flag is `"NO"` and ScheduleFA is absent.
- [ ] **Step 2–4:** implement, run, verify.
- [ ] **Step 5: Commit** `feat(itr): populate ScheduleFA from foreign holdings`.

### Task F3: `ScheduleFSI` + foreign tax credit + foreign dividends

**Files:**
- Create: `backend/app/engine/itr/schedule_fsi.py`
- Modify: `backend/app/schemas/itr_models.py` (`ForeignIncomeIn`: add `country`, `tax_identification_no`, `dividend_country`), assembler, builder
- Test: `backend/tests/unit/test_itr_schedule_fsi.py`, extend builder tests

**Interfaces:**
- `build_schedule_fsi(*, country, country_code, tin, dividends, tax_paid_abroad, tax_payable_inr) -> dict | None` where `TaxReliefinInd = min(TaxPaidOutsideInd, TaxPayableinInd)` and `IncOthSrc.IncFrmOutsideInd = dividends`.
- Foreign dividends also raise `ScheduleOS` other income (slab) and `AssetOutIndiaFlag`.

- [ ] **Step 1: Failing tests**: credit = lower of foreign tax and Indian tax; `IncFrmOutsideInd` ties to the declared dividends; no foreign income ⇒ `None`.
- [ ] **Step 2–4:** implement, run, verify.
- [ ] **Step 5: Commit** `feat(itr): ScheduleFSI + foreign tax credit`.

### Task F4: Rule 115 SBI TTBR rate table + conversion

**Files:**
- Create: `backend/app/config/fx/sbi_ttbr.yaml` (per-month rates, documented source)
- Create: `backend/app/engine/itr/fx.py`
- Modify: `backend/app/services/tax/strategies/*` or the assembler to convert US gains at TTBR, with override
- Test: `backend/tests/unit/test_itr_fx.py`

**Interfaces:**
- `ttbr_rate(currency: str, on: date) -> float` (falls back to the closest earlier month; raises for a currency/month with no entry). `convert_inr(amount, currency, on, *, override=None)`.
- Documented gap (spec risk #2): the app's monthly rate may differ from TTBR; an explicit override wins.

- [ ] **Step 1: Failing tests**: a mid-month sale uses the month's rate; a month with no entry uses the prior month; an override wins; an unknown currency raises.
- [ ] **Step 2–4:** implement, run, verify.
- [ ] **Step 5: Commit** `feat(itr): Rule 115 TTBR FX conversion with override`.

---

## Phase G — Old regime, ITR-1, UI, docs

### Task G1: Old-regime tax path (+ comparison)

**Files:**
- Modify: `backend/app/config/tax_rates/2024-25.yaml`, `2025-26.yaml`, `2026-27.yaml` (add an `old_regime:` block: slabs, 87A, Chapter VI-A caps)
- Modify: `backend/app/engine/itr/tax_compute.py` (`compute_return_tax(buckets, fy, regime)`)
- Modify: `backend/app/schemas/itr_models.py` (`ChapterVIAIn`)
- Test: `backend/tests/unit/test_itr_tax_compute_old.py`

**Interfaces:**
- `IncomeTaxConfig`-like `old_regime` block; `compute_return_tax(..., regime="old")` uses old slabs + old 87A (₹5L / ₹12,500, total-income ≤ ₹5L) and **no** marginal relief; Chapter VI-A deductions reduce normal income before slabs.
- `compare_regimes(buckets, fy) -> dict` returning `{new: {...}, old: {...}, better: "new"|"old", saving_inr: float}`.

- [ ] **Step 1: Failing tests**: old slabs hand case; old 87A applies to total tax incl. special-rate gains (unlike new); Chapter VI-A capped; `better`/`saving_inr` correct; an unknown regime label raises (Review Focus #5).
- [ ] **Step 2–4:** implement, run, verify.
- [ ] **Step 5: Commit** `feat(itr): old-regime computation + regime comparison`.

### Task G2: Expose the comparison on the draft + API

**Files:**
- Modify: `backend/app/services/itr_assembler.py` (add `draft.regime_comparison`), `backend/app/schemas/itr.py`, `backend/app/api/itr.py`
- Test: extend `test_itr_assembler.py`, `test_itr_api.py`

**Interfaces:**
- `ReturnDraft.regime_comparison: dict`; `ItrDraftResponse.regime_comparison`; assemble returns both regimes' totals regardless of the chosen `regime`.

- [ ] **Step 1: Failing tests**: assemble returns `regime_comparison` with both totals; the chosen regime drives `tax`.
- [ ] **Step 2–4:** implement, run, verify.
- [ ] **Step 5: Commit** `feat(itr): expose old-vs-new regime comparison`.

### Task G3: `Itr1Builder` (schema-gated)

**Files:**
- Create: `backend/app/engine/itr/builders/itr1_ay2026.py`
- Test: `backend/tests/unit/test_itr1_builder.py`

**Interfaces:**
- Registered as `("ITR-1","2026-27")`; builds the ITR-1 `{"ITR":{"ITR1":{...}}}` skeleton from the bundled ITR-1 schema; refuses (ValidationError) when the ITR-1 schema is absent. ITR-1 has no capital gains — if the selector routed to ITR-1 the draft is inherently simple (salary + other income + ≤1 HP).

- [ ] **Step 1: Failing tests**: registry resolves `("ITR-1","2026-27")`; absent schema → clear ValidationError; with a monkeypatched ITR-1 schema, a simple salary+interest return builds + validates.
- [ ] **Step 2–4:** implement, run, verify.
- [ ] **Step 5: Commit** `feat(itr): schema-gated ITR-1 builder`.

### Task G4: Frontend `/itr` page

**Files:**
- Create: `frontend/app/itr/page.tsx`, `frontend/lib/api.ts` additions (or a new module), `frontend/types/itr.ts`
- Test: `frontend` build/typecheck (repo convention)

**Interfaces:** prepare (PAN+FY) → upload Form 16 → review warnings → edit input → assemble → review draft (incl. regime comparison) → generate → download. PAN rendered **masked** (`maskPan`). Copy states the Common Offline Utility import.

- [ ] **Step 1: Failing check** — a component test / typecheck naming the new page fails because the page does not exist.
- [ ] **Step 2–4:** implement against existing `lib/api.ts` patterns; run typecheck/build.
- [ ] **Step 5: Commit** `feat(itr): /itr review + generate page`.

### Task G5: Docs + offline-utility caveat

**Files:**
- Modify: `CLAUDE.md`, `CONTEXT.md`, `docs/taxation_rules.md`, `docs/superpowers/specs/2026-10-16-itr-preparation-design.md` (mark E–G shipped; record new risks)
- Test: none (docs) — but the offline-utility copy check lives in the E2E/CLI tests.

- [ ] **Step 1: Update docs** (module map, phasing table, risks; ITR section).
- [ ] **Step 2: Commit** `docs(itr): document phases E–G`.

---

## Execution log

- **Phase E — complete.** E1 `ae1989d`, E2 `a02c147`, E3 `3485c8e`, E4 `aea2e79`, E5 `958874b`.
  Deviations from the steps above:
  - E3 (not E4) also fixed `_apply_setoff`'s `new_cf` to current-year-only and changed
    `carryforward.brought_forward` to the per-AY list, because the CFL builder needs it.
  - E3 corrected the CFL↔BFLA tie cell: `ScheduleCFL.AdjTotBFLossInBFLA` ↔
    `ScheduleBFLA.TotalBFLossSetOff.TotBFLossSetoff` (the old
    `TotalOfBFLossesEarlierYrs` comparison was structurally always 0 on the BFLA side).
  - `_record_carryforward` (tax summary path) now uses idempotent `set_amount`, so
    assemble + generate never double a loss (Review Focus #1).
  - Foreign opening-balance seeding moved to **F2** (needs the FA data model).
- **Phase F — complete.** F1 `b5ce00e`, F2 `3b68504`, F3+F4 `a24c55d`.
  Deviations from the steps above:
  - F1's `build_schedule_fa` took `calendar_year` only; the overrides belong to the
    assembler, which owns the fallbacks, so the parameter was dropped.
  - F2 derives FA rows from `fa_asset_overrides` (the portfolio has no rupee balances
    for a foreign holding) and instead **warns** about foreign activity with no
    override — fabricating balances would be worse than asking.
  - F2 sets `AssetOutIndiaFlag` from the presence of FA rows (not from foreign
    dividends), which is what rule 746 actually requires; dividends alone used to
    set `YES` with no `ScheduleFA`, breaking 746.
  - F3 caps the credit by the Indian tax on the foreign income *and* by the
    whole-liability cap, so Schedule FSI, Schedule TR1 and `TaxRelief` always agree;
    Schedule TR1 is omitted when no credit is claimed. The schedule builders own the
    allowance henceforward.
  - F4 ships `sbi_ttbr.yaml` **empty** (no bundlable official rate) and refuses to
    guess: a missing month raises and surfaces as a 422 unless the entry pins
    `fx_rate`. `ForeignIncomeIn` gained `country`/`tin`/`relief_section` for FSI/TR1.
- **Phase G — complete.** G1 `5190b44`, G2 `7c1bd91`, G3 `e8478df`, G4 `8ec808b`,
  G5 (this commit).
  Deviations from the steps above:
  - **G1** added `income_tax.old_regime:` blocks to all three FY configs and a
    `regime=` parameter to `load_income_tax_config` / `compute_return_tax`;
    `compute_rebate_87a` already had exactly the old-regime semantics (whole-tax,
    no marginal relief) and is reused unchanged. `compare_regimes` returns
    `{"new","old","better","saving_inr"}`; `chapter_via_inr` is a parameter but
    **no new Chapter VI-A input surface** was added at that point.
  - **G2** exposed `regime_comparison` on `ReturnDraft` + `ItrDraftResponse` and
    passes `ftc_inr=tax.ftc_inr` so the chosen side ties to the filed figure; each
    regime caps the credit at its own liability (documented approximation).
  - **G3** did two things the original step did not anticipate, because they are
    one coherent unit:
    1. **ITR-1 was previously unbuildable.** A salary-only taxpayer was routed to
       ITR-1 and then failed with "No ITR builder for form 'ITR1'". G3 bundles the
       authoritative AY 2026-27 ITR-1 schema (V1.1, downloaded at dev time from the
       e-filing portal; runtime stays offline) and implements `Itr1BuilderAY2026`
       against it. `_guard_eligibility` re-checks and **refuses** (422) facts ITR-1
       has no cell for (STCG, CG other than 112A, 112A > ₹1.25L, foreign
       assets/income, surcharge, FTC, carry-forward).
    2. **Chapter VI-A had to be wired end-to-end in the same commit.** The builder
       fails loud when the declared claim ≠ the figure the engine applied, so the
       assembler must pass the Form 16 claim into the engine and ITR-2 must emit
       `ScheduleVIA` + `PartB-TI.DeductionsUnderScheduleVIA` (reducing
       `TotalIncome`/`AggregateIncome`). Otherwise an old-regime ITR-2 return would
       compute a lower tax with no ScheduleVIA. New-regime returns omit
       `ScheduleVIA` (s.115BAC forgoes it). The assembler also warns when a claim
       is forgone under the new regime and the old regime would have cost less.
    - Unknown Chapter VI-A section names are refused (the schema property names are
      the contract); a partially-allowable claim is refused rather than silently
      trimmed (see spec risk #9). `chapter_via` on `Form16SummaryIn` is the surface;
      the **Form 16 parser still does not extract it**.
    - ITR-1 specifics: `Verification.Place` is required (ITR-2's is not);
      `AllwncExemptUs10` is an object with its own total, emitted only when non-zero;
      `DeductionUs16ia` ≤ 75k and `ProfessionalTaxUs16iii` ≤ 5k are clamped (schema
      maxima); `TaxesPaid` needs the full block; `EmployerCategory` is `OTH`/`NA`.
  - **G4** is a real page (`app/itr/page.tsx`) — prepare → Form 16 upload → edit
    input/regime → assemble (with the regime comparison) → validate → generate →
    download. No JS test framework exists in the repo, so the phase's "failing
    check" is `npx tsc --noEmit` + `npm run build` (both green; `/itr` emitted).
    `maskPan` moved to `lib/formatters.ts` (dedup with the tax page). Ten
    **pre-existing** lint errors remain in untouched files (`app/page.tsx`,
    `FDDetailCard`, `DarkModeContext`, `PrivateModeContext`) — the new files are
    lint-clean.

## Self-Review notes

- **Spec coverage:** §8 (CFL/BFLA/FA/FSI shapes) → E2/E3/F1/F3; §9 (write-back, seed) → E4; §12 (E/F/G deliveries) → all; §13 risk #2 (Rule 115) → F4, #3 (FA completeness) → F1/F2, #5 (Act 2025 boundary) → unchanged, documented in G5.
- **Schema-gated tasks (E5, G3):** correctness is proven against a monkeypatched fixture schema; shipping the official file activates them. This is the offline-safe choice.
- **Deviations already logged:** the CFL↔BFLA tie cell (E3) corrects an over-strict check committed in D2.
