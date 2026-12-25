"""ITR-1 (Sahaj) JSON builder.

ITR-1 is for a **resident individual** with salary, at most one house property and
other income, plus LTCG u/s 112A within the Rs 1.25L exemption — no capital-gains
schedules, no foreign assets/income, no carry-forward losses and total income up
to Rs 50L. Those limits are the form selector's job; this builder re-checks them
and *refuses* rather than emitting a form that cannot hold the facts (see
:meth:`Itr1Builder._guard_eligibility`).

The form has no surcharge or foreign-relief cell at all, which is exactly why the
guard exists: a silent fit would lose tax.

Like the ITR-2 builder, everything is overlaid onto the schema-derived skeleton
(``builders/common.py``), so a schema revision shows up as a zero to fill in
rather than a validation failure. The field paths below are the bundled AY 2026-27
ITR-1 schema's own (``ITR1_IncomeDeductions``/``ITR1_TaxComputation``), not
guesses.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from app.engine.itr import filing as filing_type
from app.engine.itr.builders.base import ItrBuilder, register_builder
from app.engine.itr.builders.common import (
    build_skeleton,
    chapter_via_blocks,
    mobile,
    rupees,
    safe_pan,
    state_code,
    zero,
)
from app.engine.itr import deductions, identity, schedule_taxes_paid
from app.engine.itr.salary import salary_parts
from app.engine.itr.schema_loader import load_itr_schema
from app.engine.itr.tax_compute import round_to_ten
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import ReturnDraft

FORM_KEY = "ITR1"

ITR1_LTCG_112A_LIMIT = 125_000.0


class Itr1Builder(ItrBuilder):
    form = "ITR-1"
    schema_ver = "Ver1.0"      # literal in the schema
    form_ver = "Ver1.0"
    sw_created_by = "SW00000000"

    # AY-specific — every concrete subclass must set these.
    ay_label = ""
    assessment_year = ""
    filing_due_date = ""
    creation_floor = date(1900, 1, 1)

    # ── entry point ───────────────────────────────────────────────────────────

    def build(
        self,
        draft: ReturnDraft,
        input_doc: ReturnInput,
        *,
        generated_on: Optional[date] = None,
    ) -> dict:
        self._guard_eligibility(draft)
        self._schema = load_itr_schema(self.ay_label, self.form)
        doc = build_skeleton(self._schema, FORM_KEY)
        body = doc["ITR"][FORM_KEY]

        self._creation_info(body, generated_on)
        self._form(body)
        self._personal_info(body, input_doc)
        self._filing_status(body, input_doc)
        self._income_deductions(body, draft, input_doc)
        self._tax_computation(body, draft)
        self._tax_paid(body, draft, input_doc)
        self._ltcg_112a(body, draft)
        if (draft.tax or {}).get("regime") == "old":
            body.update(deductions.schedules(input_doc))
        self._verification(body, input_doc)
        return doc

    # ── eligibility guard ─────────────────────────────────────────────────────

    def _guard_eligibility(self, draft: ReturnDraft) -> None:
        """Refuse facts ITR-1 has no cell for.

        The selector should already have routed these to ITR-2; if it did not, an
        emitted ITR-1 would silently drop tax (no surcharge, no relief, no CG
        schedules), so this is a hard stop with an actionable message.
        """
        gross = draft.gross or {}
        tax = draft.tax or {}
        problems: list[str] = []
        if gross.get("stcg_111a", 0.0) or gross.get("stcg_slab", 0.0):
            problems.append("short-term capital gains")
        if gross.get("ltcg_other_12_5", 0.0):
            problems.append("capital gains other than LTCG u/s 112A")
        if gross.get("ltcg_112a", 0.0) > ITR1_LTCG_112A_LIMIT:
            problems.append("LTCG u/s 112A above the Rs 1.25L ITR-1 limit")
        if draft.foreign_assets or draft.foreign_income:
            problems.append("foreign assets/income (Schedule FA/FSI)")
        if tax.get("surcharge_inr", 0.0):
            problems.append("surcharge (total income above Rs 50L)")
        if tax.get("ftc_inr", 0.0):
            problems.append("foreign tax credit (Schedule TR1)")
        carry = (draft.carryforward or {}).get("created_this_year") or {}
        if carry.get("stcl", 0.0) or carry.get("ltcl", 0.0):
            problems.append("losses to carry forward")
        if problems:
            raise ValueError(
                "ITR-1 cannot report " + ", ".join(problems)
                + " — this return needs ITR-2 (re-assemble after correcting the form)"
            )

    # ── metadata ──────────────────────────────────────────────────────────────

    def _creation_info(self, body: dict, generated_on: Optional[date]) -> None:
        created = generated_on or date.today()
        if created < self.creation_floor:
            created = self.creation_floor
        body["CreationInfo"] = {
            "SWVersionNo": "1.0",
            "SWCreatedBy": self.sw_created_by,
            "JSONCreatedBy": self.sw_created_by,
            "JSONCreationDate": created.isoformat(),
            "IntermediaryCity": "NA",
            "Digest": "-",
        }

    def _form(self, body: dict) -> None:
        body["Form_ITR1"] = {
            "FormName": "ITR-1",
            "Description": "ITR-1",
            "AssessmentYear": self.assessment_year,
            "SchemaVer": self.schema_ver,
            "FormVer": self.form_ver,
        }

    # ── Part A: identity + filing status ──────────────────────────────────────

    def _personal_info(self, body: dict, inp: ReturnInput) -> None:
        addr = inp.address
        personal = body["PersonalInfo"]
        personal["AssesseeName"] = identity.assessee_name(inp)
        extra_personal, extra_address = identity.optional_cells(inp)
        personal.update(extra_personal)
        personal["PAN"] = safe_pan(inp.pan)
        personal["Address"] = {
            "ResidenceNo": addr.line1 or "NA",
            "LocalityOrArea": addr.line2 or "NA",
            "CityOrTownOrDistrict": addr.city or "NA",
            "StateCode": state_code(addr.state_code),
            "CountryCode": addr.country_code or "91",
            "CountryCodeMobile": 91,
            "MobileNo": mobile(addr.mobile),
            "EmailAddress": addr.email or "a@b.co",
            **extra_address,
        }
        personal.update(identity.same_second_address(personal))
        personal["DOB"] = inp.dob or "1990-01-01"
        personal["EmployerCategory"] = "OTH" if inp.salary else "NA"

    def _filing_status(self, body: dict, inp: ReturnInput) -> None:
        filing = body["FilingStatus"]
        filing.update(filing_type.cells(inp))
        filing["AsseseeRepFlg"] = "N"
        filing["ItrFilingDueDate"] = self.filing_due_date

    # ── Part B-TI: income ─────────────────────────────────────────────────────

    def _income_deductions(
        self, body: dict, draft: ReturnDraft, inp: ReturnInput
    ) -> None:
        buckets = draft.buckets or {}
        ti = body["ITR1_IncomeDeductions"]

        pay = salary_parts(inp, (draft.tax or {}).get("regime", "new"))
        income_from_sal = rupees(buckets.get("salary", 0.0))
        other_src = rupees(
            buckets.get("other_interest", 0.0) + buckets.get("dividends", 0.0)
        )
        gross_tot = income_from_sal + other_src
        ltcg_112a = rupees((draft.schedule_112a or {}).get("balance", 0))

        total_chap_via = self._chapter_via(ti, draft, inp)

        ti["Salary"] = pay.gross
        ti["GrossSalary"] = pay.gross
        # AllwncExemptUs10 is a detail block with its own total, not a number, and
        # it is optional — so it only appears when the Form 16 reports exemptions.
        if pay.exempt:
            node = zero(self._schema, self._schema["definitions"]["ITR1_IncomeDeductions"]
                        ["properties"]["AllwncExemptUs10"])
            node["TotalAllwncExemptUs10"] = pay.exempt
            ti["AllwncExemptUs10"] = node
        else:
            ti.pop("AllwncExemptUs10", None)
        ti["NetSalary"] = pay.gross - pay.exempt
        ti["DeductionUs16ia"] = pay.standard
        ti["EntertainmentAlw16ii"] = 0
        ti["ProfessionalTaxUs16iii"] = pay.professional
        ti["DeductionUs16"] = pay.standard + pay.professional
        ti["IncomeFromSal"] = income_from_sal
        ti["IncomeOthSrc"] = other_src
        self._other_sources(ti, draft, inp, other_src)
        ti["GrossTotIncome"] = gross_tot
        ti["GrossTotIncomeIncLTCG112A"] = gross_tot + ltcg_112a
        ti["TotalIncome"] = max(0, gross_tot + ltcg_112a - total_chap_via)

    @staticmethod
    def _other_sources(ti: dict, draft: ReturnDraft, inp: ReturnInput, total: int) -> None:
        """Itemise the total; interest the user did not itemise is from deposits."""
        oi = inp.other_income
        amounts = {
            "SAV": rupees(oi.savings_interest), "TAX": rupees(oi.interest_on_it_refund),
            "OTH": rupees(oi.other_interest + draft.bond_interest), "DIV": rupees((draft.buckets or {}).get("dividends", 0.0)),
            "10(12)(iP)": rupees(draft.provident_fund_interest),
        }
        amounts["IFD"] = max(0, total - sum(amounts.values()))
        rows = []
        for nature, amount in amounts.items():
            if not amount:
                continue
            row = {"OthSrcNatureDesc": nature, "OthSrcOthAmount": amount}
            if nature == "OTH":
                row["OthSrcOthNatOfInc"] = "Other interest"
            if nature == "DIV" and draft.dividend_periods:
                row["DividendInc"] = {"DateRange": dict(draft.dividend_periods)}
            rows.append(row)
        if rows:
            ti["OthersInc"] = {"OthersIncDtlsOthSrc": rows}

    def _chapter_via(self, ti: dict, draft: ReturnDraft, inp: ReturnInput) -> int:
        """Fill both Chapter VI-A blocks; return the deduction the form reports."""
        tax = draft.tax or {}
        applied = rupees(tax.get("chapter_via_inr", 0.0))
        regime = tax.get("regime", "new")
        if not applied and not deductions.allowed_for(inp, regime):
            return 0
        node = self._schema["definitions"]["DeductUndChapVIAType"]
        ti["UsrDeductUndChapVIA"], ti["DeductUndChapVIA"] = chapter_via_blocks(
            self._schema, self._schema["definitions"]["UsrDeductUndChapVIAType"], node, inp, regime, applied,
            form="ITR-1",
        )
        return applied

    # ── Part B-TTI: tax ───────────────────────────────────────────────────────

    def _tax_computation(self, body: dict, draft: ReturnDraft) -> None:
        tax = draft.tax or {}
        on_total = rupees(
            tax.get("normal_tax_inr", 0.0)
            + tax.get("stcg_111a_tax_inr", 0.0)
            + tax.get("ltcg_112a_tax_inr", 0.0)
            + tax.get("ltcg_other_tax_inr", 0.0)
        )
        rebate = rupees(tax.get("rebate_87a_inr", 0.0))
        surcharge = rupees(tax.get("surcharge_inr", 0.0))
        cess = rupees(tax.get("cess_inr", 0.0))
        net = rupees(tax.get("total_tax_inr", 0.0))

        tc = body["ITR1_TaxComputation"]
        tc["TotalTaxPayable"] = on_total
        tc["Rebate87A"] = rebate
        tc["TaxPayableOnRebate"] = on_total - rebate
        tc["EducationCess"] = cess
        tc["GrossTaxLiability"] = on_total - rebate + surcharge + cess
        tc["Section89"] = 0
        tc["NetTaxLiability"] = net
        tc["TotalIntrstPay"] = 0
        tc["TotTaxPlusIntrstPay"] = net

    def _tax_paid(self, body: dict, draft: ReturnDraft, inp: ReturnInput) -> None:
        schedules, paid = schedule_taxes_paid.build(inp, self.form)
        body.update(schedules)
        body["TaxPaid"]["TaxesPaid"].update(paid)

        balance = rupees(body["ITR1_TaxComputation"]["TotTaxPlusIntrstPay"]) - paid["TotalTaxesPaid"]
        body["TaxPaid"]["BalTaxPayable"] = rupees(round_to_ten(max(0, balance)))   # s.288B
        body["Refund"]["RefundDue"] = rupees(round_to_ten(max(0, -balance)))
        if inp.bank_accounts:
            body["Refund"]["BankAccountDtls"] = {"AddtnlBankDetails": identity.bank_rows(inp.bank_accounts)}

    def _ltcg_112a(self, body: dict, draft: ReturnDraft) -> None:
        """The one-page 112A summary ITR-1 carries (row detail lives in ITR-2)."""
        schedule = draft.schedule_112a or {}
        balance = int(schedule.get("balance", 0) or 0)
        if balance <= 0:
            body.pop("LTCG112A", None)
            return
        body["LTCG112A"] = {
            "TotSaleCnsdrn": int(schedule.get("sale_value", 0) or 0),
            "TotCstAcqisn": int(schedule.get("cost_acq_without_indx", 0) or 0),
            "LongCap112A": balance,
        }

    # ── Verification ──────────────────────────────────────────────────────────

    def _verification(self, body: dict, inp: ReturnInput) -> None:
        decl = body["Verification"]["Declaration"]
        decl["AssesseeVerName"] = inp.verification.get("name") or inp.full_name or "NA"
        decl["FatherName"] = inp.verification.get("father_name") or "NA"
        decl["AssesseeVerPAN"] = safe_pan(inp.pan)
        body["Verification"]["Capacity"] = inp.verification.get("capacity") or "S"
        # ITR-1's Verification (unlike ITR-2's) has a required Place.
        body["Verification"]["Place"] = (
            inp.verification.get("place") or inp.address.city or "NA"
        )


@register_builder
class Itr1BuilderAY2026(Itr1Builder):
    """ITR-1 for AY 2026-27 (FY 2025-26)."""

    ay_label = "2026-27"
    assessment_year = "2026"
    filing_due_date = "2026-07-31"
    creation_floor = date(2026, 4, 1)
