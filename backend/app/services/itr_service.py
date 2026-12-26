"""ITR service — assemble and persist per-member, per-AY returns.

This phase covers the foundation: prepare (create + seed), read, and update of
the ``ReturnInput`` document. Income assembly and JSON generation are added in
later phases.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import Optional

import pydantic

from app.engine.itr import comparison, filing
from app.engine.itr.ay import ay_to_fy, fy_to_ay
from app.engine.itr.identity import missing_facts
from app.engine.itr.prefill import merge_prefill, parse_prefill, wrong_year
from app.engine.itr.schedule_taxes_paid import merge_26as, merge_ais, merge_challan
from app.engine.tax_engine import fy_name
from app.importers.helpers.pdf_password import LOCKED_PDF, is_locked
from app.middleware.error_handler import NotFoundError, ValidationError
from app.models.itr_return import ItrReturn
from app.models.tax_loss_carryforward import LossType
from app.repositories.unit_of_work import IUnitOfWorkFactory, UnitOfWork
from app.schemas.itr_models import EmployerIn, FilingIn, ReturnInput
from app.services.foreign_market_data import IForeignMarketData
from app.services.itr_archive import ItrArchive
from app.services.itr_portfolio import portfolio_facts

logger = logging.getLogger(__name__)

# Blocks that carry across years unchanged (identity + fixed blocks). These are
# copied into a new AY's return; prior-year income/gains/challans are NOT.
_SEED_BLOCKS = ("first_name", "middle_name", "last_name", "dob", "aadhaar", "address",
                "bank_accounts", "verification", "creation", "regime", "residential_status", "residence_condition",
                "employers", "assets_liabilities")


class ItrService:
    def __init__(self, uow_factory: IUnitOfWorkFactory, tax_service=None,
                 market_data: Optional[IForeignMarketData] = None, archive: Optional[ItrArchive] = None):
        self._uow_factory = uow_factory
        self._tax_service = tax_service
        self._market_data = market_data
        self._archive = archive or ItrArchive(None)

    # ── prepare / read ─────────────────────────────────────────────────────────

    def prepare(self, member_id: int, fy_label: str) -> ItrReturn:
        """Create (or return the existing) return for member + FY, seeding the
        input document from the member's identity and the prior AY's fixed blocks."""
        try:
            fy_label = fy_name(fy_label)
            ay_label = fy_to_ay(fy_label)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        with self._uow_factory() as uow:
            member = uow.members.get_by_id(member_id)
            if member is None:
                raise NotFoundError(f"Member {member_id} not found")

            existing = uow.itr_returns.get_by_member_ay(member_id, ay_label)
            if existing is not None:
                return existing

            record = uow.itr_returns.get_or_create(member_id, fy_label, ay_label)

            inp = ReturnInput(
                member_id=member_id,
                fy_label=fy_label,
                ay_label=ay_label,
                pan=member.pan or "",
                name=member.name or "",
            )
            self._seed_fixed_blocks(uow, inp, member_id, ay_label)
            uow.itr_returns.save_input(record.id, inp.model_dump_json())
            return record

    def _seed_fixed_blocks(
        self, uow: UnitOfWork, inp: ReturnInput, member_id: int, ay_label: str
    ) -> None:
        prior_ay = ay_to_fy(ay_label)  # previous AY shares the prior FY's label
        prior = uow.itr_returns.get_by_member_ay(member_id, prior_ay)
        if prior is None or not prior.input_json:
            return
        try:
            prior_input = ReturnInput.model_validate_json(prior.input_json)
        except Exception:  # pragma: no cover - corrupt row, don't block prepare
            logger.warning("Ignoring unparseable prior ReturnInput for member %s", member_id)
            return
        update = {block: getattr(prior_input, block) for block in _SEED_BLOCKS}
        if al := update["assets_liabilities"]:
            update["assets_liabilities"] = al.model_copy(update={"savings": None, "typed": []})     # that year's only
        merged = ReturnInput.model_validate(
            {**inp.model_dump(mode="json"), **update}
        )
        for field in ReturnInput.model_fields:
            setattr(inp, field, getattr(merged, field))

    # ── filed returns ──────────────────────────────────────────────────────────

    def import_filed(self, member_id: int, file_bytes: bytes) -> tuple[ItrReturn, list[str]]:
        """Store an officially filed JSON and carry its lasting facts forward.

        The filed return is the authority for that year: it is kept read-only, its
        identity and bank details seed later years, and its Schedule CFL replaces
        whatever losses the app had worked out for the years it covers.
        """
        from app.engine.itr.filed_return import parse_filed_return

        try:
            filed = parse_filed_return(file_bytes)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        with self._uow_factory() as uow:
            member = uow.members.get_by_id(member_id)
            if member is None:
                raise NotFoundError(f"Member {member_id} not found")
            if filed.pan.upper() != (member.pan or "").upper():
                raise ValidationError("This return belongs to a different PAN than the selected member")

            record = uow.itr_returns.get_or_create(member_id, filed.fy_label, filed.ay_label)
            if filed.revised and record.status == "filed" and not self._revises(record):
                record = uow.itr_returns.add_revision(record)       # the first return stays as it was filed
            elif not filed.revised and record.revision:
                record = next(r for r in uow.itr_returns.list_by_member(member_id)
                              if r.ay_label == filed.ay_label and not r.revision)
            current = self._load_input(record).model_dump(mode="json")
            inp = ReturnInput.model_validate(
                _deep_merge(current, {**filed.identity, "pan": filed.pan})
            )
            uow.itr_returns.save_filed(
                record.id, inp.model_dump_json(), json.dumps(filed.document), filed.form
            )
            self._fill_next_year(uow, inp, member_id, filed.fy_label)
            if uow.itr_returns.filed_through(member_id) == filed.fy_label:
                self._replace_losses(uow, member_id, filed)
            warnings = filed.warnings + self._schema_notes(filed)
        self._archive.save(filed.pan.upper(), filed.ay_label, "filed", filed.form, file_bytes.decode())
        return record, warnings

    @staticmethod
    def _schema_notes(filed) -> list[str]:
        """Note a file unlike the official format. Places only: its values are personal."""
        from app.engine.itr.schema_loader import MissingItrSchemaError
        from app.engine.itr.schema_validation import validate_itr_json

        try:
            report = validate_itr_json(filed.document, filed.ay_label, f"ITR-{filed.form[-1]}")
        except MissingItrSchemaError:
            return []          # an older year, whose format is not bundled
        places = sorted({i.path.split("/")[2] if i.path.count("/") > 1 else i.path for i in report.issues
                         if i.rule == "schema"})
        if not places:
            return []
        return ["The file does not fully match the official format; check it is the filed one. Differs in: "
                + ", ".join(places)]

    def _fill_next_year(self, uow: UnitOfWork, filed: ReturnInput, member_id: int, fy_label: str) -> None:
        """Fill the blanks of a next-year return that was opened before the import."""
        nxt = uow.itr_returns.get_by_member_ay(member_id, fy_to_ay(fy_to_ay(fy_label)))
        if nxt is None or nxt.status == "filed":
            return
        source = filed.model_dump(mode="json", include=set(_SEED_BLOCKS))
        merged = _fill_blanks(self._load_input(nxt).model_dump(mode="json"), source)
        uow.itr_returns.save_input(nxt.id, ReturnInput.model_validate(merged).model_dump_json())

    @staticmethod
    def _replace_losses(uow: UnitOfWork, member_id: int, filed) -> None:
        for row in uow.tax_loss_carryforwards.list_by_member(member_id):
            if row.fy_label <= filed.fy_label:
                uow.tax_loss_carryforwards.delete_for_fy(member_id, row.fy_label, row.loss_type)
        for loss in filed.losses:
            uow.tax_loss_carryforwards.set_amount(
                member_id=member_id,
                fy_label=loss.fy_label,
                loss_type=LossType[loss.loss_type],
                amount_inr=loss.remaining,
                expires_fy_label=loss.expires_fy_label,
                date_of_filing=loss.date_of_filing,
            )

    @staticmethod
    def _revises(record: ItrReturn) -> bool:
        from app.engine.itr.filed_return import parse_filed_return

        return bool(record.output_json) and parse_filed_return(record.output_json.encode()).revised

    def revise(self, return_id: int) -> ItrReturn:
        """A copy of a filed return to correct and file again; the filed one is left as it is."""
        from app.engine.itr.filed_return import parse_filed_return

        with self._uow_factory() as uow:
            record = uow.itr_returns.get(return_id)
            if record is None:
                raise NotFoundError(f"ITR return {return_id} not found")
            latest = uow.itr_returns.get_by_member_ay(record.member_id, record.ay_label)
            if latest.status != "filed":
                if latest.revision:
                    return latest
                raise ValidationError("Only a filed return can be revised. Add the filed JSON first")
            inp = self._load_input(latest)
            filed_on = parse_filed_return(latest.output_json.encode()).filed_on or ""
            first = inp.filing if inp.filing.kind == "revised" else FilingIn(filed_on=filed_on)
            inp.filing = FilingIn(kind="revised", receipt_no=first.receipt_no, filed_on=first.filed_on)
            copy = uow.itr_returns.add_revision(latest)
            uow.itr_returns.save_input(copy.id, inp.model_dump_json())
            return copy

    @staticmethod
    def _require_editable(record: ItrReturn) -> None:
        if record.status == "filed":
            raise ValidationError(
                f"The AY {record.ay_label} return is already filed and is kept as filed"
            )

    # ── Form 16 ────────────────────────────────────────────────────────────────

    def attach_form16(self, return_id: int, file_bytes: bytes) -> tuple[ReturnInput, list[str]]:
        """Parse a Form 16 PDF and merge it into the return's salary list.

        Deduped by (employer TAN, period): re-uploading the same employer's Form 16
        replaces the prior entry instead of appending a duplicate. Returns the
        updated input document plus the parser's warnings (fields the user must fix).
        """
        from app.engine.form16_parser import parse_form16_pdf

        with self._uow_factory() as uow:
            record = uow.itr_returns.get(return_id)
            if record is None:
                raise NotFoundError(f"ITR return {return_id} not found")
            self._require_editable(record)
            try:
                summary = parse_form16_pdf(file_bytes)
            except Exception as exc:  # pdfplumber raises a variety of parse errors
                raise ValidationError(LOCKED_PDF if is_locked(exc) else f"Could not read Form 16 PDF: {exc}") from exc
            current = self._load_input(record)
            member = uow.members.get_by_id(record.member_id)
            summary.warnings.extend(
                self._form16_mismatches(summary, current.pan or member.pan, record.fy_label)
            )
            if summary.basic_salary is None:        # not every Form 16 states it: what was typed stays
                summary.basic_salary = next((f.basic_salary for f in current.salary
                                             if f.employer_tan == summary.employer_tan and f.basic_salary is not None), None)
            current.salary = [f for f in current.salary
                              if f.source != "prefill" or f.employer_tan != summary.employer_tan]
            key = (summary.employer_tan, summary.period_from, summary.period_to)
            for idx, existing in enumerate(current.salary):
                if (existing.employer_tan, existing.period_from, existing.period_to) == key:
                    current.salary[idx] = summary
                    break
            else:
                current.salary.append(summary)
            _recall_employers(current)
            uow.itr_returns.save_input(return_id, current.model_dump_json())
            return current, list(summary.warnings)

    # ── Form 26AS / challan receipts ──────────────────────────────────────────

    def attach_tax_statement(self, return_id: int, file_bytes: bytes) -> tuple[ReturnInput, list[str]]:
        """Fill the return from a Form 26AS, an AIS or a challan receipt PDF."""
        from app.engine.tax_statement_parser import AnnualInformation, Form26AS, parse_tax_statement

        try:
            statement = parse_tax_statement(file_bytes)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        with self._uow_factory() as uow:
            record = uow.itr_returns.get(return_id)
            if record is None:
                raise NotFoundError(f"ITR return {return_id} not found")
            self._require_editable(record)
            current = self._load_input(record)
            if statement.pan != current.pan.strip().upper():
                raise ValidationError("This document belongs to a different PAN than this return")
            if statement.fy_label != record.fy_label:
                raise ValidationError(f"This document is not for FY {record.fy_label}")
            if isinstance(statement, Form26AS):
                warnings = merge_26as(current, statement)
            elif isinstance(statement, AnnualInformation):
                warnings = merge_ais(current, statement)
                warnings += self._portfolio_notes(uow, record, statement)
            else:
                warnings = []
                merge_challan(current, statement)
            uow.itr_returns.save_input(return_id, current.model_dump_json())
            return current, warnings

    # ── the department's pre-filled file ──────────────────────────────────────

    def attach_prefill(self, return_id: int, file_bytes: bytes) -> tuple[ReturnInput, list[str]]:
        """Fill the return's blanks from the pre-filled JSON, and keep its figures to compare."""
        try:
            file = parse_prefill(file_bytes)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        with self._uow_factory() as uow:
            record = uow.itr_returns.get(return_id)
            if record is None:
                raise NotFoundError(f"ITR return {return_id} not found")
            self._require_editable(record)
            current = self._load_input(record)
            if file.pan != current.pan.strip().upper():
                raise ValidationError("This file belongs to a different PAN than this return")
            if problem := wrong_year(file, record.ay_label):
                raise ValidationError(problem)
            _recall_employers(current)
            notes = merge_prefill(current, file)
            if file.ay_label is None:
                notes.append(f"The file does not say which year it is for: make sure it is assessment year {record.ay_label}")
            _recall_employers(current)
            uow.itr_returns.save_input(return_id, current.model_dump_json())
            return current, notes

    def settle_difference(self, return_id: int, key: str, use: str, amount: Optional[float], reason: str) -> ReturnInput:
        """Decide about one figure that differs from the department's."""
        record = self.get(return_id)
        if record is None:
            raise NotFoundError(f"ITR return {return_id} not found")
        self._require_editable(record)
        inp = self.get_input(return_id)
        draft = self._build_draft(record, inp)
        row = next((r for r in draft.comparison if r["key"] == key), None)
        if row is None:
            raise NotFoundError(f"There is nothing to compare for {key!r}")
        try:
            comparison.settle(inp, row, use, amount, reason, draft.bond_interest)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        with self._uow_factory() as uow:
            uow.itr_returns.save_input(return_id, inp.model_dump_json())
        return inp

    @staticmethod
    def _portfolio_notes(uow, record: ItrReturn, ais) -> list[str]:
        """Where the AIS and the portfolio disagree. Either one may be wrong."""
        year = int(record.fy_label[:4])
        start, end = date(year, 4, 1), date(year + 1, 3, 31)
        sold = 0.0
        dividends: dict[str, float] = {}
        for a in uow.assets.list(active=None, member_ids=[record.member_id]):
            if a.asset_type.value not in {"STOCK_IN", "MF", "GOLD", "SGB"}:
                continue
            for t in uow.transactions.list_by_asset(a.id):
                if not start <= t.date <= end:
                    continue
                if t.type.value in {"SELL", "REDEMPTION", "SWITCH_OUT"}:
                    sold += t.amount_inr / 100
                elif t.type.value == "DIVIDEND":
                    dividends[a.name] = dividends.get(a.name, 0.0) + t.amount_inr / 100
        notes = []
        own = sum(dividends.values())
        if own and abs(own - ais.dividends) > 1:
            notes.append(
                f"The AIS reports Rs {ais.dividends:,.0f} of dividends but your portfolio has Rs {own:,.0f}. "
                "Either may be wrong. Your portfolio's: "
                + ", ".join(f"{name} Rs {v:,.0f}" for name, v in dividends.items())
            )
        reported = ais.sales
        if not reported and not sold:
            return notes
        # Charges and rounding differ slightly between the two.
        if abs(reported - sold) <= max(100, 0.005 * reported):
            return notes + [f"Share and fund sales of Rs {reported:,.0f} in the AIS match your portfolio"]
        return notes + [
            f"The AIS reports Rs {reported:,.0f} of share and fund sales but your portfolio has Rs {sold:,.0f}: "
            "check which one is right"
        ]

    @staticmethod
    def _form16_mismatches(summary, pan: str, fy_label: str) -> list[str]:
        """Is this Form 16 for this person and this year?"""
        issues = []
        if summary.employee_pan and pan and summary.employee_pan != pan.upper():
            issues.append("This Form 16's employee PAN is not the PAN of this return")
        start = int(fy_label[:4])
        if any(
            d and not f"{start}-04-01" <= d <= f"{start + 1}-03-31"
            for d in (summary.period_from, summary.period_to)
        ):
            issues.append(f"This Form 16 is not for FY {fy_label}")
        return issues

    def _load_input(self, record: ItrReturn) -> ReturnInput:
        if not record.input_json:
            return ReturnInput(
                member_id=record.member_id,
                fy_label=record.fy_label,
                ay_label=record.ay_label,
            )
        return ReturnInput.model_validate_json(record.input_json)

    # ── assemble ──────────────────────────────────────────────────────────────

    def assemble(self, return_id: int):
        """Build the ITR draft from portfolio gains + the return input document."""
        record = self.get(return_id)
        if record is None:
            raise NotFoundError(f"ITR return {return_id} not found")
        self._require_editable(record)
        draft = self._build_draft(record, self.get_input(return_id))
        with self._uow_factory() as uow:
            uow.itr_returns.save_draft(
                return_id, json.dumps(draft.to_json_dict()), form_type=draft.form
            )
        return draft

    def _build_draft(self, record: ItrReturn, inp: ReturnInput):
        from app.services.itr_assembler import assemble_draft

        if self._tax_service is None:
            raise RuntimeError("ItrService.assemble requires a TaxService")
        summary = self._tax_service.get_tax_summary(
            record.fy_label, member_id=record.member_id
        )
        holdings = self._foreign_holdings(record.member_id, record.fy_label)
        with self._uow_factory() as uow:
            portfolio = portfolio_facts(uow, record.member_id, record.fy_label)
        try:
            draft = assemble_draft(inp, summary, foreign_holdings=holdings, portfolio=portfolio)
        except ValueError as exc:
            # e.g. a foreign amount needing a TT Buy rate that is not in the table.
            raise ValidationError(f"Cannot assemble the draft: {exc}") from exc
        # Outstanding taxpayer details stop generation, never a draft.
        draft.blockers.extend(missing_facts(inp))
        due = _due_date(record.ay_label)
        stops = filing.problems(inp, due)
        draft.blockers.extend(stops)
        draft.warnings.extend(stops + filing.notes(inp, due, date.today(), self._first_regime(record)))
        return draft

    def _first_regime(self, record: ItrReturn) -> Optional[str]:
        """The regime of the filed return this one revises, when it is on record."""
        with self._uow_factory() as uow:
            earlier = [r for r in uow.itr_returns.list_by_member(record.member_id)
                       if r.ay_label == record.ay_label and r.revision < record.revision]
            return self._load_input(earlier[-1]).regime if earlier else None

    def readiness(self, return_id: int) -> dict:
        """What is still missing, without saving or stopping anything."""
        record = self.get(return_id)
        if record is None:
            raise NotFoundError(f"ITR return {return_id} not found")
        self._require_editable(record)
        inp = self.get_input(return_id)
        with self._uow_factory() as uow:
            portfolio = portfolio_facts(uow, record.member_id, record.fy_label)
        missing = []
        if not inp.salary and (inp.employers or portfolio["vests"] or portfolio["vested"]):
            missing.append("Attach the Form 16: this PAN has had an employer")
        suggestions = []
        if inp.prefill is None:
            suggestions.append(
                "Add the department's pre-filled file: it fills in most of the return, brings the losses to carry "
                "forward, and shows where your figures differ from theirs"
            )
        try:
            missing.extend(self._build_draft(record, inp).blockers)
        except ValidationError as exc:
            missing.append(str(exc))
        return {"ready": not missing, "missing": missing, "suggestions": suggestions, "sold": portfolio["sold"]}

    def _foreign_holdings(self, member_id: int, fy_label: str) -> list[dict]:
        """Foreign shares held in the Schedule FA window, sold or not."""
        from app.engine.itr.foreign_holdings import FOREIGN_ASSET_TYPES, detect_foreign_holding

        with self._uow_factory() as uow:
            found = [
                detect_foreign_holding(
                    a.id, a.name, a.identifier, uow.transactions.list_by_asset(a.id), fy_label
                )
                for a in uow.assets.list(active=None, member_ids=[member_id])
                if a.asset_type.value in FOREIGN_ASSET_TYPES
            ]
        return [h for h in found if h]

    def fill_foreign_values(self, return_id: int) -> tuple[ReturnInput, list[str]]:
        """Work out Schedule FA's peak and closing values from prices and SBI rates.

        Fills blanks, and replaces what an earlier run filled; typed values stay.
        """
        from app.engine.itr.foreign_valuation import value_holding
        from app.engine.itr.schedule_fa import calendar_year_window

        if self._market_data is None:
            raise RuntimeError("ItrService.fill_foreign_values requires market data")
        record = self.get(return_id)
        if record is None:
            raise NotFoundError(f"ITR return {return_id} not found")
        self._require_editable(record)
        start, end = calendar_year_window(record.fy_label)
        if date.today() <= end:
            raise ValidationError(
                f"Schedule FA needs the value on 31 December {end.year}, which has not passed yet"
            )
        holdings = self._foreign_holdings(record.member_id, record.fy_label)
        inp = self.get_input(return_id)
        if not holdings:
            return inp, [f"No foreign shares were held in {end.year}"]
        try:
            rates = self._market_data.usd_rates()
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        with self._uow_factory() as uow:
            txns = {h["asset_id"]: uow.transactions.list_by_asset(h["asset_id"]) for h in holdings}
        notes: list[str] = []
        rows = inp.foreign.fa_asset_overrides
        for h in holdings:
            matches = [r for r in rows if _describes(r, h)]
            if len(matches) > 1 or any(str(r.get("currency") or "INR").upper() != "INR" for r in matches):
                notes.append(f"{h['name']}: left as you entered it")
                continue
            try:
                market = self._market_data.history(h["identifier"] or h["name"], start)
                value = value_holding(txns[h["asset_id"]], record.fy_label, market, rates)
            except ValueError as exc:
                notes.append(f"{h['name']}: {exc}. Enter its values by hand")
                continue
            if not matches:
                matches = [{"asset": h["name"], "country": "UNITED STATES OF AMERICA"}]
                rows.append(matches[0])
            _fill_fa_row(matches[0], h, market, value)
            notes.append(
                f"{h['name']}: peak Rs {value.peak_inr:,.0f} on {value.peak_on:%d %b %Y}, "
                f"closing Rs {value.closing_inr:,.0f}"
            )
            if value.dividends_inr:
                notes.append(
                    f"{h['name']}: about Rs {value.dividends_inr:,.0f} of dividends in {end.year}. They are taxable: "
                    "enter the financial year's foreign dividends from your broker's statement"
                )
        with self._uow_factory() as uow:
            uow.itr_returns.save_input(return_id, inp.model_dump_json())
        return inp, notes

    def get_available_fys(self) -> list[str]:
        """Sorted FY labels that have a tax-rules config file."""
        config_dir = Path("app/config/tax_rates")
        return sorted(
            p.stem for p in config_dir.glob("*.yaml") if p.stem != "__init__"
        )

    def get(self, return_id: int) -> Optional[ItrReturn]:
        with self._uow_factory() as uow:
            return uow.itr_returns.get(return_id)

    def list_for_member(self, member_id: int) -> list[ItrReturn]:
        with self._uow_factory() as uow:
            return uow.itr_returns.list_by_member(member_id)

    def get_input(self, return_id: int) -> ReturnInput:
        with self._uow_factory() as uow:
            record = uow.itr_returns.get(return_id)
            if record is None:
                raise NotFoundError(f"ITR return {return_id} not found")
            return self._load_input(record)

    def get_draft(self, return_id: int):
        """The persisted :class:`ReturnDraft`, or ``None`` if never assembled."""
        from app.services.itr_assembler import ReturnDraft

        record = self.get(return_id)
        if record is None:
            raise NotFoundError(f"ITR return {return_id} not found")
        if not record.draft_json:
            return None
        return ReturnDraft(**json.loads(record.draft_json))

    def write_back_carryforwards(self, return_id: int, filed_on: Optional[date] = None) -> None:
        """Persist this year's unabsorbed losses as carry-forwards.

        Idempotent per AY: each (member, FY, type) is *replaced* with the draft's
        current-year loss, or removed when the year produced none — so generating
        (or re-generating) the same return never doubles a loss.
        """
        record = self.get(return_id)
        if record is None:
            raise NotFoundError(f"ITR return {return_id} not found")
        draft = self.get_draft(return_id)
        if draft is None:
            return
        created = (draft.carryforward or {}).get("created_this_year") or {}
        fy_start_year = int(record.fy_label.split("-")[0])
        expires_fy = f"{fy_start_year + 8}-{str(fy_start_year + 9)[-2:]}"
        filed = (filed_on or date.today()).isoformat()
        with self._uow_factory() as uow:
            if record.fy_label <= (uow.itr_returns.filed_through(record.member_id) or ""):
                return     # a filed return already settled this year's losses
            for loss_type, key in ((LossType.STCL, "stcl"), (LossType.LTCL, "ltcl")):
                amount = float(created.get(key, 0.0) or 0.0)
                if amount > 0:
                    uow.tax_loss_carryforwards.set_amount(
                        member_id=record.member_id,
                        fy_label=record.fy_label,
                        loss_type=loss_type,
                        amount_inr=amount,
                        expires_fy_label=expires_fy,
                        date_of_filing=filed,
                    )
                else:
                    uow.tax_loss_carryforwards.delete_for_fy(
                        record.member_id, record.fy_label, loss_type
                    )

    # ── update ─────────────────────────────────────────────────────────────────

    def update_input(self, return_id: int, patch: dict) -> ReturnInput:
        """Deep-merge ``patch`` into the stored input document and persist it."""
        with self._uow_factory() as uow:
            record = uow.itr_returns.get(return_id)
            if record is None:
                raise NotFoundError(f"ITR return {return_id} not found")
            self._require_editable(record)
            current = (
                json.loads(record.input_json)
                if record.input_json
                else {
                    "member_id": record.member_id,
                    "fy_label": record.fy_label,
                    "ay_label": record.ay_label,
                }
            )
            try:
                merged = ReturnInput.model_validate(_deep_merge(current, patch))
            except pydantic.ValidationError as exc:
                # The field and the rule only: the value may be private
                first = exc.errors(include_input=False)[0]
                raise ValidationError(f"{' '.join(str(p) for p in first['loc'])}: {first['msg']}") from None
            _recall_employers(merged)
            uow.itr_returns.save_input(return_id, merged.model_dump_json())
            return merged


def _due_date(ay_label: str) -> Optional[date]:
    from app.engine.itr.builders import UnsupportedFormError, get_builder

    try:
        return date.fromisoformat(get_builder("ITR-2", ay_label).filing_due_date)
    except UnsupportedFormError:
        return None


def _recall_employers(inp: ReturnInput) -> None:
    """Fill a blank employer address from the last one used for that TAN, and remember new ones."""
    known = {e.tan: e for e in inp.employers}
    for f in inp.salary:
        tan = f.employer_tan.strip().upper()
        if not tan:
            continue
        old = known.get(tan, EmployerIn(tan=tan))
        f.employer_address = f.employer_address or old.address
        f.employer_city = f.employer_city or old.city
        f.employer_state_code = f.employer_state_code or old.state_code
        f.employer_pin = f.employer_pin or old.pin
        if f.employer_address:
            known[tan] = EmployerIn(tan=tan, address=f.employer_address, city=f.employer_city,
                                    state_code=f.employer_state_code, pin=f.employer_pin)
    inp.employers = list(known.values())


def _describes(row: dict, holding: dict) -> bool:
    """Is this Schedule FA row about this portfolio holding?"""
    names = {str(row.get(k) or "").strip().lower() for k in ("asset", "entity", "name")} - {""}
    return bool(names & {holding["name"].strip().lower(), holding["identifier"].strip().lower()})


def _fill_fa_row(row: dict, holding: dict, market, value) -> None:
    """Fill the row's blanks; ``derived`` lists what we filled, so a re-run may redo it."""
    ours = set(row.get("derived") or [])
    if str(row.get("entity") or "").strip().lower() in {holding["name"].lower(), holding["identifier"].lower()}:
        ours.add("entity")       # a bare ticker is not the company's name
    row["asset"] = row.get("asset") or holding["name"]
    facts = {
        "peak": round(value.peak_inr), "closing": round(value.closing_inr),
        "gross_paid": round(value.dividends_inr),
        "entity": market.name or holding["name"], "address": market.address, "zip_code": market.zip_code,
        "nature": "EXCHANGE TRADED FUND" if market.is_fund else "LISTED FOREIGN COMPANY",
    }
    filled = [k for k, v in facts.items() if k in ours or not row.get(k)]
    row.update({k: facts[k] for k in filled})
    row["derived"] = filled


def _fill_blanks(base: dict, source: dict) -> dict:
    """``base`` with its empty values taken from ``source``; what the user typed wins."""
    out = dict(base)
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _fill_blanks(out[key], value)
        elif not out.get(key):
            out[key] = value
    return out


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out
