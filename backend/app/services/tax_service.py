import logging
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import app.services.tax.strategies  # noqa: F401 — triggers @register_tax_strategy decorators
from app.engine.capital_gains import (
    BUCKETS,
    LTCG_112A_EXEMPTION_INR,
    LTCG_PCT,
    STCG_111A_PCT,
    apply_setoff,
    bucket_for,
)
from app.engine.income_tax import IncomeTaxConfig
from app.engine.itr.tax_compute import ItrRates, load_itr_rates
from app.engine.lot_engine import _STCG_DAYS, EQUITY_STCG_DAYS, compute_lot_unrealised
from app.engine.lot_helper import LotHelper
from app.engine.tax_engine import (
    TaxRuleResolver,
    next_advance_tax_date,
    parse_fy,
)
from app.engine.tax_estimate import ADVANCE_TAX_FROM_INR, TaxEstimate, YearIncome, estimate_tax
from app.engine.tax_harvest import loss_opportunities, profit_opportunities
from app.models.tax_loss_carryforward import LossType
from app.middleware.error_handler import NotFoundError
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.tax import MemberIncomeUpdate, TaxPaymentCreate, TaxPaymentResponse
from app.services.tax.other_income import UNSPLIT, IncomeLine, other_income
from app.services.tax.strategies.base import AssetTaxGainsResult, TaxStrategyRegistry

logger = logging.getLogger(__name__)

SKIPPED_ASSET_TYPES = {"PPF"}
INTEREST_ASSET_TYPES = {"FD", "RD", "EPF"}      # interest income, never capital gains
LOT_ASSET_TYPES = {"STOCK_IN", "STOCK_US", "MF", "GOLD", "SGB", "RSU", "NPS"}
ASSET_CLASS_ORDER = ["EQUITY", "DEBT", "GOLD", "REAL_ESTATE"]

LTCG_NEAR_THRESHOLD = 125_000.0
LTCG_NEAR_PCT = 0.10


@dataclass(frozen=True)
class YearFacts:
    """What the holdings brought in one year."""

    results: list[AssetTaxGainsResult]
    identifiers: dict[int, str]
    dividends: list[dict]
    carryforward_opening: dict[LossType, list[dict]]    # losses of earlier years; the ITR applies them itself

    @property
    def interest_paid(self) -> list[tuple[AssetTaxGainsResult, float]]:
        """Holdings with interest, and how much. An SGB can have gains as well."""
        paid = [(r, r.st_gain if r.asset_type in INTEREST_ASSET_TYPES else r.interest) for r in self.results]
        return [(r, amount) for r, amount in paid if amount > 0]

    @property
    def interest(self) -> float:
        return sum(amount for _, amount in self.interest_paid)

    def income(self, lines: list[IncomeLine]) -> YearIncome:
        """All of the year's income; a typed total's remainder counts as salary."""
        given = {line.kind: line.taxable_inr for line in lines}
        gains, losses = TaxService._buckets(TaxService._capital_gains_only(self.results))
        forward = {lt: sum(r["remaining_inr"] for r in rows) for lt, rows in self.carryforward_opening.items()}
        return YearIncome(
            salary=given.get("SALARY", 0.0) + given.get(UNSPLIT, 0.0),
            slab={"rent": given.get("RENT", 0.0), "other": given.get("OTHER", 0.0),
                  "interest": max(0.0, self.interest), "dividends": sum(d["amount_inr"] for d in self.dividends)},
            gains=gains, losses=losses, cf_stcl=forward[LossType.STCL], cf_ltcl=forward[LossType.LTCL])

    @property
    def tracked(self) -> float:
        """Interest, dividends and gains after losses."""
        y = self.income([])
        stcg, ltcg, *_ = apply_setoff(y.gains, y.losses, y.cf_stcl, y.cf_ltcl)
        return sum((*y.slab.values(), *stcg.values(), *ltcg.values()))


class TaxService:
    def __init__(
        self,
        uow_factory: IUnitOfWorkFactory,
        resolver: TaxRuleResolver | None = None,
        read_factory: IUnitOfWorkFactory | None = None,
    ):
        """``read_factory`` gives what figures are worked out from: a PortfolioReader, or else a UnitOfWork."""
        self._uow_factory = uow_factory
        self._read_factory = read_factory or uow_factory
        self._registry = TaxStrategyRegistry()
        self._resolver = resolver

    # ── Income ──────────────────────────────────────────────────────────────────

    def set_income(self, body: MemberIncomeUpdate) -> dict:
        """The two ways to give a year's income replace each other."""
        fy = self._usual_label(body.fy)
        with self._uow_factory() as uow:
            if uow.members.get_by_id(body.member_id) is None:
                raise NotFoundError(f"Member {body.member_id} not found")
            uow.income_items.replace_year(body.member_id, fy, {k: round(v * 100) for k, v in (body.other_income or {}).items()})
            if body.total_income_inr is None:
                uow.member_tax_profiles.delete(body.member_id, fy)
            else:
                uow.member_tax_profiles.upsert(body.member_id, fy, body.total_income_inr)
        return {**body.model_dump(exclude_none=True), "fy": fy}

    @staticmethod
    def _usual_label(fy: str) -> str:
        """"2025-2026" is kept as "2025-26", the name everything else uses."""
        start = parse_fy(fy)[0].year
        return f"{start}-{(start + 1) % 100:02d}"

    def _year_facts(self, uow, member_id: int | None, fy_label: str) -> YearFacts:
        fy_start, fy_end = parse_fy(fy_label)
        member_ids = [member_id] if member_id else None
        results, identifiers = self._gains_per_asset(uow, fy_label, member_ids)
        return YearFacts(results, identifiers, self._dividends_per_asset(uow, fy_start, fy_end, member_ids),
                         self._get_carryforwards(uow, member_id, fy_label))

    def _other_income(self, uow, member_id: int | None, fy_label: str, facts: YearFacts) -> list[IncomeLine]:
        if member_id is None:
            return []
        return other_income(uow, member_id, fy_label, tracked=lambda year: (
            facts if year == fy_label else self._year_facts(uow, member_id, year)).tracked)

    def _estimate(self, income: YearIncome, fy_label: str, individual: bool) -> TaxEstimate:
        rates = load_itr_rates(fy_label) if self._resolver is not None else ItrRates()
        return estimate_tax(income, self._get_income_tax_config(fy_label), rates, individual)

    @staticmethod
    def _is_individual(uow, member_id: int | None) -> bool:
        """The 87A rebate is for individuals; an HUF gets none."""
        member = uow.members.get_by_id(member_id) if member_id is not None else None
        return member is None or str(member.pan)[3:4].upper() != "H"

    # ── Tax already paid ────────────────────────────────────────────────────────

    def add_payment(self, body: TaxPaymentCreate) -> TaxPaymentResponse:
        with self._uow_factory() as uow:
            if uow.members.get_by_id(body.member_id) is None:
                raise NotFoundError(f"Member {body.member_id} not found")
            data = body.model_dump(exclude={"fy"})
            data["amount_inr"] = round(data["amount_inr"] * 100)
            return self._payment(uow.tax_payments.create(fy_label=self._usual_label(body.fy), **data))

    def delete_payment(self, payment_id: int) -> None:
        with self._uow_factory() as uow:
            row = uow.tax_payments.get(payment_id)
            if row is None:
                raise NotFoundError(f"Payment {payment_id} not found")
            uow.tax_payments.delete(row)

    @staticmethod
    def _payment(row) -> TaxPaymentResponse:
        return TaxPaymentResponse(id=row.id, kind=row.kind, description=row.description, paid_on=row.paid_on,
                                  reference=row.reference, amount_inr=row.amount_inr / 100)

    def _get_income_tax_config(self, fy_label: str) -> IncomeTaxConfig:
        """Load income tax config for FY."""
        if self._resolver is not None:
            return self._resolver.get_income_tax_config(fy_label)
        # Fallback: no resolver — zero tax
        from app.engine.income_tax import IncomeTaxConfig
        return IncomeTaxConfig(
            slabs=[],
            surcharge_bands=[],
            cess_pct=0.0,
            rebate_87a=None,
        )

    # ── Carry-forward tracking ──────────────────────────────────────────────────

    def _get_carryforwards(
        self, uow, member_id: int | None, fy_label: str
    ) -> dict[LossType, list[dict]]:
        """Losses brought forward *into* ``fy_label``, grouped by type.

        This year's own loss, later years' losses and expired ones are not
        available for set-off here. (FY labels sort chronologically.)
        """
        if member_id is None:
            return {LossType.STCL: [], LossType.LTCL: []}
        records = uow.tax_loss_carryforwards.list_by_member(member_id)
        result = {LossType.STCL: [], LossType.LTCL: []}
        for r in records:
            if r.fy_label >= fy_label or r.expires_fy_label < fy_label:
                continue
            result[r.loss_type].append({
                "fy_label": r.fy_label,
                "amount_inr": r.amount_inr,
                "remaining_inr": r.remaining_inr,
                "expires_fy_label": r.expires_fy_label,
                "date_of_filing": getattr(r, "date_of_filing", None),
            })
        # Sort by FY (oldest first — FIFO absorption)
        for lt in result:
            result[lt].sort(key=lambda x: x["fy_label"])
        return result

    def _record_carryforward(self, uow, member_id: int, fy_label: str,
                             loss_type: LossType, amount: float) -> None:
        """Record this year's carry-forward loss (idempotent — replaces any prior
        value for the same member/FY/type, so re-running the summary is safe)."""
        if member_id is None or amount <= 0:
            return
        # A filed return settles the losses up to its year; our estimate must not.
        if fy_label <= (uow.itr_returns.filed_through(member_id) or ""):
            return
        # 8-year carry-forward: expires 8 FYs after the loss FY
        fy_start_year = int(fy_label.split("-")[0])
        expires_fy = f"{fy_start_year + 8}-{str(fy_start_year + 9)[-2:]}"
        uow.tax_loss_carryforwards.set_amount(
            member_id=member_id,
            fy_label=fy_label,
            loss_type=loss_type,
            amount_inr=amount,
            expires_fy_label=expires_fy,
        )

    def _absorb_carryforward(self, uow, member_id: int | None, fy_label: str,
                             carryforwards: dict, loss_type: LossType,
                             gains: float) -> tuple[float, float]:
        """
        Absorb carry-forward losses of given type against gains.
        Returns (absorbed_amount, remaining_gains).
        """
        if gains <= 0:
            return 0.0, gains
        absorbed = 0.0
        remaining = gains
        for cf in carryforwards.get(loss_type, []):
            if remaining <= 0:
                break
            take = min(cf["remaining_inr"], remaining)
            cf["remaining_inr"] -= take
            absorbed += take
            remaining -= take
        return absorbed, remaining

    # ── Realised gains ────────────────────────────────────────────────────────

    def get_tax_summary(self, fy_label: str, member_id: int | None = None) -> dict:
        with self._read_factory() as uow:
            facts = self._year_facts(uow, member_id, fy_label)
            lines = self._other_income(uow, member_id, fy_label, facts)
            individual = self._is_individual(uow, member_id)
            entered = {} if member_id is None else {
                i.kind: i.amount_inr / 100 for i in uow.income_items.list_by_member(member_id) if i.fy_label == fy_label}
            payments = [] if member_id is None else [
                self._payment(p).model_dump() for p in uow.tax_payments.list(member_id, fy_label)]

        carryforward_opening = {
            lt.value.lower(): [dict(cf) for cf in rows if cf["remaining_inr"] > 0]
            for lt, rows in facts.carryforward_opening.items()
        }
        income, facts_tracked = facts.income(lines), facts.tracked
        estimate = self._estimate(income, fy_label, individual)
        carryforwards = facts.carryforward_opening      # the set-off below consumes these in place
        dividends = facts.dividends
        cg_results = self._capital_gains_only(facts.results)

        # ── Aggregate raw gains/losses ───────────────────────────────────────────
        total_st_gain = sum(r.st_gain for r in cg_results)
        total_lt_gain = sum(r.lt_gain for r in cg_results)

        # ── Loss set-off ────────────────────────────────────────────────────────
        # STCL offsets STCG first, then LTCG. LTCL offsets LTCG only.
        st_loss = -min(0.0, total_st_gain)  # positive number if net ST loss
        lt_loss = -min(0.0, total_lt_gain)  # positive number if net LT loss

        # Absorb carry-forward STCL against current STCG, then LTCG
        stcg_after_cf = max(0.0, total_st_gain)
        ltcg_after_cf = max(0.0, total_lt_gain)

        # Current-year STCL absorbs carry-forward STCL? No — current losses
        # absorb carry-forward first (current-year losses are used first).
        # Actually: current-year losses offset current-year gains first,
        # then absorb carry-forward. Unabsorbed current losses → new carry-forward.

        # Step 1: Current-year STCL offsets current STCG
        stcl_used_on_stcg = min(st_loss, stcg_after_cf)
        stcg_after_stcl = stcg_after_cf - stcl_used_on_stcg
        stcl_remaining = st_loss - stcl_used_on_stcg

        # Step 2: Remaining current-year STCL offsets current LTCG
        stcl_used_on_ltcg = min(stcl_remaining, ltcg_after_cf)
        ltcg_after_stcl = ltcg_after_cf - stcl_used_on_ltcg
        stcl_remaining -= stcl_used_on_ltcg

        # Step 3: Current-year LTCL offsets current LTCG
        ltcl_used_on_ltcg = min(lt_loss, ltcg_after_stcl)
        ltcg_after_ltcl = ltcg_after_stcl - ltcl_used_on_ltcg
        ltcl_remaining = lt_loss - ltcl_used_on_ltcg

        # Step 4: carry-forward STCL against STCG; LTCL against LTCG (its only use);
        # then whatever STCL is left against LTCG.
        cf_stcl_absorbed_stcg, stcg_final = self._absorb_carryforward_in_memory(
            carryforwards, LossType.STCL, stcg_after_stcl
        )
        cf_ltcl_absorbed, ltcg_final = self._absorb_carryforward_in_memory(
            carryforwards, LossType.LTCL, ltcg_after_ltcl
        )
        cf_stcl_absorbed_ltcg, ltcg_final = self._absorb_carryforward_in_memory(
            carryforwards, LossType.STCL, ltcg_final
        )

        # Step 5: Record new carry-forwards for unabsorbed current losses
        if member_id is not None:
            with self._uow_factory() as uow:
                if stcl_remaining > 0:
                    self._record_carryforward(uow, member_id, fy_label, LossType.STCL, stcl_remaining)
                if ltcl_remaining > 0:
                    self._record_carryforward(uow, member_id, fy_label, LossType.LTCL, ltcl_remaining)

        # ── Build per-asset breakdown ───────────────────────────────────────────
        stcg_assets = []
        for r in cg_results:
            if r.st_gain == 0 and not r.st_sale_value:
                continue
            stcg_assets.append({
                "asset_id": r.asset_id,
                "asset_name": r.asset_name,
                "asset_type": r.asset_type,
                "gain": r.st_gain,
                "sale_value": r.st_sale_value,
                "dated": list(r.st_dated),
                "is_slab": r.has_slab,
            })

        ltcg_assets = []
        for r in cg_results:
            if r.lt_gain == 0 and not r.lt_sale_value:
                continue
            ltcg_assets.append({
                "asset_id": r.asset_id,
                "asset_name": r.asset_name,
                "asset_type": r.asset_type,
                "gain": r.lt_gain,
                "sale_value": r.lt_sale_value,
                "dated": list(r.lt_dated),
                "is_slab": r.ltcg_slab,
                "ltcg_exempt_eligible": r.ltcg_exempt_eligible,
                "ltcg_lots": list(r.ltcg_lots),
                "isin": facts.identifiers.get(r.asset_id, ""),
            })

        interest_assets = [
            {
                "asset_id": r.asset_id,
                "asset_name": r.asset_name,
                "asset_type": r.asset_type,
                "interest": amount,
            }
            for r, amount in facts.interest_paid
        ]

        def slab_row(key: str, holdings: list[dict]) -> dict:
            return {"key": key, "rate_pct": estimate.slab_pct, "is_slab": True, "amount_inr": income.slab[key],
                    "taxable_inr": estimate.taxable[key], "tax_inr": estimate.tax[key], "holdings": holdings}

        behind = {"interest": [{**{k: a[k] for k in ("asset_id", "asset_name", "asset_type")}, "amount_inr": a["interest"]}
                               for a in interest_assets], "dividends": dividends}
        rows = self._gain_rows(cg_results, income, estimate)
        rows += [slab_row(key, behind.get(key, [])) for key, amount in income.slab.items() if amount > 0]
        paid = round(sum(p["amount_inr"] for p in payments), 2)
        total_tax = estimate.total
        next_date = next_advance_tax_date(date.today()) if fy_label == self._current_fy_label() else None
        deducted = sum(p["amount_inr"] for p in payments if p["kind"] in ("TDS", "TCS"))

        # Carry-forward summary
        cf_summary = {
            "stcl": [
                {"fy_label": cf["fy_label"], "remaining_inr": cf["remaining_inr"],
                 "expires_fy_label": cf["expires_fy_label"],
                 "date_of_filing": cf.get("date_of_filing")}
                for cf in carryforwards.get(LossType.STCL, []) if cf["remaining_inr"] > 0
            ],
            "ltcl": [
                {"fy_label": cf["fy_label"], "remaining_inr": cf["remaining_inr"],
                 "expires_fy_label": cf["expires_fy_label"],
                 "date_of_filing": cf.get("date_of_filing")}
                for cf in carryforwards.get(LossType.LTCL, []) if cf["remaining_inr"] > 0
            ],
        }

        return {
            "fy": fy_label,
            "member_id": member_id,
            "total_income_inr": round(estimate.total_income, 2),
            "tracked_income_inr": round(facts_tracked, 2),
            "other_income": {
                "lines": [vars(line) for line in lines],
                "entered": entered or None,             # typed for this very year, before any deduction
            },
            "stcg": {
                "total_gain": total_st_gain,
                "net_gain_after_setoff": stcg_final,
                "assets": stcg_assets,
            },
            "ltcg": {
                "total_gain": total_lt_gain,
                "net_gain_after_setoff": ltcg_final,
                "ltcg_exemption_used": estimate.exemption_used,
                "assets": ltcg_assets,
            },
            "interest": {
                "total_interest": facts.interest,
                "assets": interest_assets,
            },
            # What the tax page shows: tax per kind of income, surcharge and cess included
            "estimate": {
                "rows": rows,
                "rebate_inr": round(estimate.rebate, 2),
                "exemption_used_inr": estimate.exemption_used,
                "total_tax_inr": round(total_tax, 2),
                "payments": payments,
                "paid_inr": paid,
                "still_to_pay_inr": round(total_tax - paid, 2),      # negative: more was paid than is due
                "advance_tax_applies": total_tax - deducted >= ADVANCE_TAX_FROM_INR,
                "next_advance_tax_date": next_date and next_date.isoformat(),
            },
            "total_tax": total_tax,
            "setoff_summary": {
                "stcl_applied": stcl_used_on_stcg + stcl_used_on_ltcg,
                "ltcl_applied": ltcl_used_on_ltcg,
                "stcl_carryforward_remaining": stcl_remaining,
                "ltcl_carryforward_remaining": ltcl_remaining,
            },
            "carryforward_balances": cf_summary,
            "carryforward_opening": carryforward_opening,
        }

    # ── Helper methods ───────────────────────────────────────────────────────────

    def _absorb_carryforward_in_memory(
        self, carryforwards: dict, loss_type: LossType, gains: float
    ) -> tuple[float, float]:
        """Absorb carry-forward losses in memory. Returns (absorbed, remaining_gains)."""
        if gains <= 0:
            return 0.0, gains
        absorbed = 0.0
        remaining = gains
        for cf in carryforwards.get(loss_type, []):
            if remaining <= 0:
                break
            take = min(cf["remaining_inr"], remaining)
            cf["remaining_inr"] -= take
            absorbed += take
            remaining -= take
        return absorbed, remaining

    def _gains_per_asset(
        self, uow, fy_label: str, member_ids: list[int] | None
    ) -> tuple[list[AssetTaxGainsResult], dict[int, str]]:
        """Realised gains of the year per asset, and each asset's identifier."""
        fy_start, fy_end = parse_fy(fy_label)
        results: list[AssetTaxGainsResult] = []
        identifiers: dict[int, str] = {}
        for asset in uow.assets.list(active=None, member_ids=member_ids):
            atype = asset.asset_type.value
            if atype in SKIPPED_ASSET_TYPES:
                continue
            strategy = self._registry.get(atype, asset.asset_class.value)
            if strategy is None:
                continue
            identifiers[asset.id] = asset.identifier
            try:
                results.append(strategy.compute(asset, uow, fy_label, fy_start, fy_end))
            except Exception as e:
                logger.warning("Tax gains error for asset %d: %s", asset.id, str(e))
        return results, identifiers

    @staticmethod
    def _capital_gains_only(results: list[AssetTaxGainsResult]) -> list[AssetTaxGainsResult]:
        return [r for r in results if r.asset_type not in INTEREST_ASSET_TYPES
                and (r.st_gain or r.lt_gain or r.st_sale_value or r.lt_sale_value)]

    @staticmethod
    def _buckets(results: list[AssetTaxGainsResult]) -> tuple[dict, dict]:
        """(gains, losses) per rate bucket."""
        gains, losses = dict.fromkeys(BUCKETS, 0.0), dict.fromkeys(BUCKETS, 0.0)
        for r in results:
            for gain, short, slab in ((r.st_gain, True, r.has_slab), (r.lt_gain, False, r.ltcg_slab)):
                (gains if gain >= 0 else losses)[bucket_for(short, slab, r.ltcg_exempt_eligible)] += abs(gain)
        return gains, losses

    @staticmethod
    def _gain_rows(results: list[AssetTaxGainsResult], income: YearIncome, estimate: TaxEstimate) -> list[dict]:
        """One row per rate bucket with any gain or loss, and the holdings behind it."""
        behind: dict[str, dict[int, dict]] = {b: {} for b in BUCKETS}
        for r in results:
            for gain, short, slab in ((r.st_gain, True, r.has_slab), (r.lt_gain, False, r.ltcg_slab)):
                if not gain:
                    continue
                row = behind[bucket_for(short, slab, r.ltcg_exempt_eligible)].setdefault(r.asset_id, {
                    "asset_id": r.asset_id, "asset_name": r.asset_name, "asset_type": r.asset_type, "amount_inr": 0.0})
                row["amount_inr"] += gain
        rates = {"stcg_111a": STCG_111A_PCT, "stcg_slab": estimate.slab_pct, "ltcg_112a": LTCG_PCT, "ltcg_other_12_5": LTCG_PCT}
        return [{
            "key": b, "rate_pct": rates[b], "is_slab": b == "stcg_slab",
            "amount_inr": income.gains[b] - income.losses[b],
            "taxable_inr": estimate.taxable[b],
            "tax_inr": estimate.tax[b],
            "holdings": sorted(behind[b].values(), key=lambda h: -h["amount_inr"]),
        } for b in BUCKETS if behind[b]]

    @staticmethod
    def _dividends_per_asset(uow, fy_start: date, fy_end: date, member_ids: list[int] | None) -> list[dict]:
        rows = []
        for asset in uow.assets.list(active=None, member_ids=member_ids):
            if asset.asset_type.value not in LOT_ASSET_TYPES:
                continue
            amount = sum(t.amount_inr for t in uow.transactions.list_by_asset(asset.id)
                         if t.type.value == "DIVIDEND" and fy_start <= t.date <= fy_end) / 100
            if amount > 0:
                rows.append({"asset_id": asset.id, "asset_name": asset.name, "asset_type": asset.asset_type.value,
                             "amount_inr": amount})
        return sorted(rows, key=lambda d: -d["amount_inr"])

    # ── Unrealised gains ──────────────────────────────────────────────────────

    def _current_fy_label(self) -> str:
        today = date.today()
        start_yr = today.year if today.month >= 4 else today.year - 1
        return f"{start_yr}-{str(start_yr + 1)[-2:]}"

    def _build_lots_for_asset(self, asset, uow) -> tuple[list, list]:
        """Build open lots and matched sells for a single FIFO-tracked asset."""
        asset_id = asset.id
        asset_type = asset.asset_type.value
        transactions = uow.transactions.list_by_asset(asset_id)
        # Resolve per-lot: use buy_date to get correct stcg_days for each lot
        if self._resolver is not None:
            fy_label = self._current_fy_label()
            rule = self._resolver.resolve(
                fy_label, asset_type,
                asset_class=asset.asset_class.value,
                isin=asset.identifier,
            )
            stcg_days = rule.stcg_days
        else:
            stcg_days = _STCG_DAYS.get(asset_type, EQUITY_STCG_DAYS)
        helper = LotHelper(stcg_days=stcg_days)
        lots, sells = helper.build_lots_sells(transactions)
        matched = helper.match(lots, sells)

        sold_units: dict[str, float] = {}
        for m in matched:
            sold_units[m["lot_id"]] = sold_units.get(m["lot_id"], 0.0) + m["units_sold"]

        price_cache = uow.price_cache.get_by_asset_id(asset_id)
        current_price = (price_cache.price_inr / 100.0) if price_cache else None

        open_lots = []
        for lot in lots:
            units_remaining = lot.units - sold_units.get(lot.lot_id, 0.0)
            if units_remaining <= 1e-6:     # float noise after matching
                continue

            # Resolve per-lot rule using buy_date for correct stcg_days
            if self._resolver is not None:
                fy_label = self._current_fy_label()
                lot_rule = self._resolver.resolve(
                    fy_label, asset_type,
                    asset_class=asset.asset_class.value,
                    isin=asset.identifier,
                    buy_date=lot.buy_date,
                )
                lot_stcg_days = lot_rule.stcg_days
                treatment = {
                    "ltcg_exempt_eligible": lot_rule.ltcg_exempt_eligible,
                    "stcg_slab": lot_rule.stcg_rate_pct is None,
                    "ltcg_slab": lot_rule.ltcg_rate_pct is None,
                }
            else:
                lot_stcg_days = stcg_days
                treatment = {"ltcg_exempt_eligible": False, "stcg_slab": False, "ltcg_slab": False}

            entry = {
                "lot_id": lot.lot_id,
                "buy_date": lot.buy_date,
                "units": units_remaining,
                "buy_price_per_unit": lot.buy_price_per_unit,
                "buy_amount_inr": lot.buy_amount_inr,
                **treatment,
            }
            if current_price is not None:
                unrealised = compute_lot_unrealised(lot, current_price, stcg_days=lot_stcg_days)
                scale = units_remaining / lot.units if lot.units else 0
                entry.update({
                    "current_value": current_price * units_remaining,
                    "unrealised_gain": unrealised["unrealised_gain"] * scale,
                    "holding_days": unrealised["holding_days"],
                    "is_short_term": unrealised["is_short_term"],
                })
            else:
                holding_days = (date.today() - lot.buy_date).days
                entry.update({
                    "current_value": None,
                    "unrealised_gain": None,
                    "holding_days": holding_days,
                    "is_short_term": holding_days < lot_stcg_days,
                })
            open_lots.append(entry)

        return open_lots, matched

    def get_unrealised_summary(self, member_id: int | None = None) -> dict:
        with self._read_factory() as uow:
            return self._unrealised(uow, member_id)

    def _unrealised(self, uow, member_id: int | None) -> dict:
        all_lots: list[dict] = []
        member_ids = [member_id] if member_id else None
        for asset in uow.assets.list(active=True, member_ids=member_ids):
            atype = asset.asset_type.value
            if atype not in LOT_ASSET_TYPES:
                continue
            try:
                open_lots, _ = self._build_lots_for_asset(asset, uow)
                for lot in open_lots:
                    all_lots.append({
                        **lot,
                        "asset_id": asset.id,
                        "asset_name": asset.name,
                        "asset_type": atype,
                        "asset_class": asset.asset_class.value,
                    })
            except Exception as e:
                logger.warning("Error building lots for asset %d: %s", asset.id, str(e))

        total_st = 0.0
        total_lt = 0.0
        enriched = []
        for lot in all_lots:
            gain = lot.get("unrealised_gain") or 0.0
            is_st = lot.get("is_short_term", True)
            atype = lot["asset_type"]
            near_threshold = (
                not is_st
                and 0 < gain <= LTCG_NEAR_THRESHOLD
                and atype in {"STOCK_IN", "MF"}
                and (LTCG_NEAR_THRESHOLD - gain) <= LTCG_NEAR_THRESHOLD * LTCG_NEAR_PCT
            )
            if is_st:
                total_st += gain
            else:
                total_lt += gain
            entry = dict(lot)
            if not isinstance(entry.get("buy_date"), str):
                entry["buy_date"] = str(entry["buy_date"])
            entry["near_ltcg_threshold"] = near_threshold
            enriched.append(entry)

        return {
            "lots": enriched,
            "totals": {
                "total_st_unrealised": total_st,
                "total_lt_unrealised": total_lt,
                "total_unrealised": total_st + total_lt,
                "near_threshold_count": sum(1 for l in enriched if l["near_ltcg_threshold"]),
            },
        }

    # ── Available fiscal years ────────────────────────────────────────────────

    def get_available_fys(self) -> list[str]:
        """Return sorted list of fiscal year labels from config/tax_rates/*.yaml filenames."""
        config_dir = Path("app/config/tax_rates")
        fys = sorted(
            p.stem for p in config_dir.glob("*.yaml")
            if p.stem != "__init__"
        )
        return fys

    # ── Harvest opportunities ─────────────────────────────────────────────────

    def get_harvest_opportunities(self, member_id: int | None = None) -> dict:
        """What can still be sold this tax year to save tax: losses to set off, and
        long-term equity gains that fit in the unused part of the 112A exemption."""
        fy_label = self._current_fy_label()
        with self._read_factory() as uow:
            facts = self._year_facts(uow, member_id, fy_label)
            income = facts.income(self._other_income(uow, member_id, fy_label, facts))
            individual = self._is_individual(uow, member_id)
            lots = self._unrealised(uow, member_id)["lots"]

        def tax_with(extra: dict[str, float]) -> TaxEstimate:
            """The year's tax after more losses per bucket; a negative loss is a gain."""
            gains, losses = dict(income.gains), dict(income.losses)
            for bucket, loss in extra.items():
                if loss >= 0:
                    losses[bucket] += loss
                else:
                    gains[bucket] -= loss
            return self._estimate(replace(income, gains=gains, losses=losses), fy_label, individual)

        now = tax_with({})
        left = LTCG_112A_EXEMPTION_INR - now.exemption_used

        def tax_later(gain: float) -> float:
            """Tax on the gain once the allowance is used."""
            return tax_with({"ltcg_112a": -left - gain}).total - tax_with({"ltcg_112a": -left}).total

        loss_rows = loss_opportunities(lots, lambda extra: now.total - tax_with(extra).total)
        everything: dict[str, float] = {}
        for row in loss_rows:
            for bucket, loss in row.pop("buckets").items():
                everything[bucket] = everything.get(bucket, 0.0) + loss
        return {
            "fy": fy_label,
            "opportunities": loss_rows,
            "loss_totals": {
                "loss": round(sum(r["unrealised_loss"] for r in loss_rows), 2),
                "tax_saved": round(now.total - tax_with(everything).total, 2),
            },
            "profit": {
                "exemption_limit": LTCG_112A_EXEMPTION_INR,
                "exemption_used": round(now.exemption_used, 2),
                "exemption_remaining": round(left, 2),
                "opportunities": profit_opportunities(lots, left, tax_later, date.today()),
            },
        }
