"""ITR-2 JSON builder.

``Itr2Builder`` holds all the AY-independent logic (schema-derived skeleton +
overlays). Each assessment year is a thin subclass that only fixes the AY
metadata — form version, assessment year, filing due date and the earliest valid
JSON creation date — so a new AY is a handful of constants, not a new builder.

The base is not registered; only the concrete AY subclasses are. A subclass whose
official schema is not bundled still registers, but its ``build`` raises
:class:`MissingItrSchemaError` (surfaced as a 422 by the JSON service) until the
schema file is added under ``app/config/itr_schemas/AY<ay>/``.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from app.engine.itr import filing as filing_type
from app.engine.itr.builders.base import ItrBuilder, register_builder
from app.engine.itr.builders.common import (
    build_skeleton,
    deref,
    mobile as _mobile_digits,
    rupees,
    safe_pan as _safe_pan_value,
    state_code as _state_code_value,
    template,
)
from app.engine.itr import assets_liabilities, deductions, identity, schedule_taxes_paid
from app.engine.itr.salary import salary_parts
from app.engine.itr.schema_loader import load_itr_schema
from app.engine.itr.tax_compute import round_to_ten
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import ReturnDraft

FORM_KEY = "ITR2"


def _r(x: float) -> int:
    """Round to the nearest rupee, half-up (the Common Offline Utility's convention)."""
    return rupees(x)


def _foreign_tax_relief(draft: ReturnDraft, tax: dict) -> tuple[int, int, int]:
    """(total, under s.90/90A, under s.91) of the foreign tax credit claimed.

    The total is the credit the tax computation actually allowed (so it ties to
    NetTaxLiability); the s.90/s.91 split comes from the rows. The ITR has a single
    s.90 cell, so a s.90A credit lands there too; only s.91 is separated.
    """
    from app.engine.itr.schedule_fsi import ForeignIncomeRow, relief_for

    sec90 = sec91 = 0.0
    for r in (draft.foreign_income or []):
        amount = relief_for(ForeignIncomeRow(**r))
        if r.get("relief_section") == "91":
            sec91 += amount
        else:
            sec90 += amount
    allowed = _r((tax or {}).get("ftc_inr", sec90 + sec91) or 0.0)
    row_total = sec90 + sec91
    if not allowed:
        return 0, 0, 0
    if row_total <= 0:
        return allowed, allowed, 0
    relief_90 = _r(sec90 * allowed / row_total)
    relief_91 = allowed - relief_90            # the remainder, so the total is exact
    return allowed, relief_90, relief_91


class Itr2Builder(ItrBuilder):
    form = "ITR-2"
    schema_ver = "Ver1.0"      # literal in the schema ("Ver1.0"), despite the V1.2 file name
    form_ver = "Ver1.0"
    sw_created_by = "SW00000000"

    # AY-specific — every concrete subclass must set these.
    ay_label = ""
    assessment_year = ""
    filing_due_date = ""
    creation_floor = date(1900, 1, 1)

    # Optional schedules this builder populates (they are not in ITR2.required).
    EXTRA_SCHEDULES = (
        "ScheduleS",
        "ScheduleOS",
        "ScheduleCGFor23",
        "Schedule112A",
        "ScheduleSI",
        "ScheduleVIA",
        "ScheduleCFL",
    )

    # ── entry point ───────────────────────────────────────────────────────────

    def build(
        self,
        draft: ReturnDraft,
        input_doc: ReturnInput,
        *,
        generated_on: Optional[date] = None,
    ) -> dict:
        self._schema = load_itr_schema(self.ay_label, self.form)
        doc = build_skeleton(self._schema, FORM_KEY, self.EXTRA_SCHEDULES)
        body = doc["ITR"][FORM_KEY]

        self._creation_info(body, generated_on)
        self._form(body)
        self._part_a(body, input_doc)
        self._schedule_s(body, draft, input_doc)
        self._schedule_os(body, draft, input_doc)
        self._schedule_cg(body, draft)
        self._schedule_112a(body, draft)
        self._schedule_cyla(body, draft)
        self._schedule_si(body, draft)
        self._schedule_via(body, draft, input_doc)
        self._part_b_ti(body, draft, input_doc)
        self._part_b_tti(body, draft, input_doc)
        self._schedule_cfl(body, draft)
        self._schedule_bfla(body, draft)
        self._schedule_fa(body, draft)
        self._schedule_fsi(body, draft)
        if draft.needs_assets_liabilities and input_doc.assets_liabilities:
            body["ScheduleAL"] = assets_liabilities.schedule(input_doc.assets_liabilities)
        self._verification(body, input_doc)
        return doc

    # ── helpers ───────────────────────────────────────────────────────────────

    def _def(self, name: str) -> dict:
        return deref(self._schema, self._schema["definitions"][name])

    @staticmethod
    def _safe_pan(pan: str) -> str:
        return _safe_pan_value(pan)

    @staticmethod
    def _state_code(code: str) -> str:
        return _state_code_value(code)

    @staticmethod
    def _mobile(mobile: Optional[str]) -> int:
        return _mobile_digits(mobile)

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
        body["Form_ITR2"] = {
            "FormName": "ITR-2",
            "Description": "ITR-2",
            "AssessmentYear": self.assessment_year,
            "SchemaVer": self.schema_ver,
            "FormVer": self.form_ver,
        }

    # ── Part A: identity + filing status ──────────────────────────────────────

    def _part_a(self, body: dict, inp: ReturnInput) -> None:
        addr = inp.address
        personal = body["PartA_GEN1"]["PersonalInfo"]
        personal["AssesseeName"] = identity.assessee_name(inp)
        extra_personal, extra_address = identity.optional_cells(inp)
        personal.update(extra_personal)
        personal["PAN"] = self._safe_pan(inp.pan)
        personal["Address"] = {
            "ResidenceNo": addr.line1 or "NA",
            "LocalityOrArea": addr.line2 or "NA",
            "CityOrTownOrDistrict": addr.city or "NA",
            "StateCode": self._state_code(addr.state_code),
            "CountryCode": addr.country_code or "91",
            "CountryCodeMobile": 91,
            "MobileNo": self._mobile(addr.mobile),
            "EmailAddress": addr.email or "a@b.co",
            **extra_address,
        }
        personal.update(identity.same_second_address(personal))
        personal["DOB"] = inp.dob or "1990-01-01"
        personal["Status"] = "H" if inp.is_huf else "I"

        filing = body["PartA_GEN1"]["FilingStatus"]
        filing.update(filing_type.cells(inp))
        filing["SeventhProvisio139"] = "N"
        filing["ResidentialStatus"] = inp.residential_status
        # Optional in the schema, but the utility does not confirm Part A without them.
        if condition := identity.residence_condition(inp):
            filing["ConditionsResStatus"] = condition
        filing["CompDirectorPrvYrFlg"] = "Y" if inp.company_director else "N"
        filing["HeldUnlistedEqShrPrYrFlg"] = "Y" if inp.unlisted_shares else "N"
        for flag in ("FiiFpiFlag", "AsseseeRepFlg", "PortugeseCC5A", "BenefitUs115HFlg"):
            filing[flag] = "N"
        filing["ItrFilingDueDate"] = self.filing_due_date

    # ── Schedule S: salary ────────────────────────────────────────────────────

    def _schedule_s(self, body: dict, draft: ReturnDraft, inp: ReturnInput) -> None:
        if not inp.salary:
            # ScheduleS.Salaries has minItems 1, so omit the schedule entirely
            # when there is no salary income (it is not a required schedule).
            body.pop("ScheduleS", None)
            return

        items_node = self._def("ScheduleS")["properties"]["Salaries"]["items"]
        rows = []
        for f, nps in zip(inp.salary, deductions.employer_nps(inp)):
            row = template(self._schema, items_node)
            row["NameOfEmployer"] = f.employer_name or "NA"
            row["NatureOfEmployment"] = "OTH"
            if f.employer_tan:
                row["TANofEmployer"] = f.employer_tan
            row["AddressDetail"] = {
                **row["AddressDetail"],
                "AddrDetail": (f.employer_address or "NA")[:200],
                "CityOrTownOrDistrict": (f.employer_city or "NA")[:50],
                "StateCode": f.employer_state_code.zfill(2) if f.employer_state_code else "99",
                **({"PinCode": f.employer_pin} if f.employer_pin else {}),
            }
            row["Salarys"] = {
                **row["Salarys"],
                "GrossSalary": round(f.gross_salary),
                # GrossSalary is the total of 17(1) salary, perquisites and profits in lieu.
                "Salary": max(
                    0, round(f.gross_salary) - round(f.perquisites) - round(f.profits_in_lieu)
                ),
                "ValueOfPerquisites": round(f.perquisites),
                "ProfitsinLieuOfSalary": round(f.profits_in_lieu),
                "IncomeNotified89A": 0,
                "IncomeNotifiedOther89A": 0,
            }
            # Form 16 states only the totals, so each is described by the section it comes from.
            left, split = row["Salarys"]["Salary"], []
            if f.basic_salary is not None:      # the utility limits the employer's NPS by these lines
                for code, part in (("1", rupees(f.basic_salary)), ("8", nps)):
                    if part := min(part, left):
                        split.append({"NatureDesc": code, "OthAmount": part})
                        left -= part
            for cell, nature, text in (
                ("Salary", "NatureOfSalary", "Salary as per section 17(1)"),
                ("ValueOfPerquisites", "NatureOfPerquisites", "Perquisites as per Form 12BA"),
                ("ProfitsinLieuOfSalary", "NatureOfProfitInLieuOfSalary", "Profits in lieu as per Form 12BA"),
            ):
                known, amount = (split, left) if cell == "Salary" else ([], row["Salarys"][cell])
                rest = [{"NatureDesc": "OTH", "OthNatOfInc": text, "OthAmount": amount}] if amount else []
                if known or rest:
                    row["Salarys"][nature] = {"OthersIncDtls": known + rest}
            rows.append(row)

        pay = salary_parts(inp, (draft.tax or {}).get("regime", "new"))
        schedule = body["ScheduleS"]
        schedule["Salaries"] = rows
        schedule["TotalGrossSalary"] = pay.gross
        schedule["AllwncExtentExemptUs10"] = pay.exempt
        schedule["NetSalary"] = pay.gross - pay.exempt
        schedule["DeductionUnderSection16ia"] = pay.standard
        schedule["ProfessionalTaxUs16iii"] = pay.professional
        schedule["DeductionUS16"] = pay.standard + pay.professional
        schedule["TotIncUnderHeadSalaries"] = pay.gross - pay.exempt - pay.standard - pay.professional

    # ── Schedule OS: other income ─────────────────────────────────────────────

    def _schedule_os(self, body: dict, draft: ReturnDraft, inp: ReturnInput) -> None:
        buckets = draft.buckets or {}
        oi = inp.other_income
        total_interest = buckets.get("other_interest", 0.0)
        # Dividends include foreign ones: they are taxed the same way and reported
        # here as part of total dividend income (Schedule FSI adds the country split).
        dividends = buckets.get("dividends", 0.0) + buckets.get("foreign_dividends", 0.0)
        # Split the assembled interest total across the OS lines; whatever the
        # user did not itemise (portfolio FD/RD interest) lands in term deposits.
        fd_interest = max(
            0.0,
            total_interest
            - oi.savings_interest
            - oi.interest_on_it_refund
            - oi.other_interest
            - draft.provident_fund_interest
            - draft.bond_interest,
        )

        os_sched = body["ScheduleOS"]
        if "IncOthThanOwnRaceHorse" not in os_sched:
            os_sched["IncOthThanOwnRaceHorse"] = template(
                self._schema, self._def("ScheduleOS")["properties"]["IncOthThanOwnRaceHorse"]
            )
        other = os_sched["IncOthThanOwnRaceHorse"]
        other["IntrstFrmSavingBank"] = _r(oi.savings_interest)
        other["IntrstFrmTermDeposit"] = _r(fd_interest)
        other["IntrstFrmIncmTaxRefund"] = _r(oi.interest_on_it_refund)
        other["IntrstFrmOthers"] = _r(oi.other_interest + draft.bond_interest)
        # EPF is a recognised fund: s.10(12), first proviso (own contributions above the limit).
        other["IntrstSec10XIIFirstProviso"] = _r(draft.provident_fund_interest)
        other["InterestGross"] = _r(total_interest)
        other["DividendGross"] = _r(dividends)
        if draft.dividend_periods:
            os_sched["DividendIncUs115BBDA"] = {"DateRange": dict(draft.dividend_periods)}

        balance = _r(total_interest + dividends)
        other["DividendOthThan22e"] = _r(dividends)
        other["GrossIncChrgblTaxAtAppRate"] = balance
        other["BalanceNoRaceHorse"] = balance
        os_sched["TotOthSrcNoRaceHorse"] = balance
        os_sched["IncChargeable"] = balance

    # ── Schedule CG ───────────────────────────────────────────────────────────

    @staticmethod
    def _cg_net(draft: ReturnDraft) -> dict[str, int]:
        """Signed net gain per bucket (gains less losses of the same bucket)."""
        g = draft.gross or {}
        net = g.get("net") or g
        out = {k: _r(net.get(k, 0.0))
               for k in ("stcg_111a", "stcg_slab", "ltcg_112a", "ltcg_other_12_5")}
        # The 112A figure must tie to Schedule 112A (rule 134).
        if (draft.schedule_112a or {}).get("rows"):
            out["ltcg_112a"] = _r(draft.schedule_112a["balance"])
        return out

    @staticmethod
    def _cg_sale(draft: ReturnDraft, bucket: str, net: int) -> tuple[int, int, int]:
        """(consideration, cost, foreign-share consideration) behind a net gain."""
        known = ((draft.gross or {}).get("sales") or {}).get(bucket) or {}
        sale = max(_r(known.get("sale", 0.0)), net, 0)
        return sale, sale - net, _r(known.get("foreign", 0.0))

    def _income_after_current_losses(self, draft: ReturnDraft) -> dict[str, int]:
        source = draft.cyl or {k: max(0, v) for k, v in self._cg_net(draft).items()}
        return {k: _r(source.get(k, 0.0))
                for k in ("stcg_111a", "stcg_slab", "ltcg_112a", "ltcg_other_12_5")}

    def _special_rate_income(self, draft: ReturnDraft) -> dict[str, int]:
        """What is left to tax at special rates after every set-off."""
        b, tax = draft.buckets or {}, draft.tax or {}
        return {
            "stcg_111a": _r(tax.get("stcg_111a_taxable", b.get("stcg_111a", 0.0))),
            "ltcg_112a": _r(tax.get("ltcg_112a_taxable", 0.0)),
            "ltcg_other": _r(tax.get("ltcg_other_taxable", b.get("ltcg_other_12_5", 0.0))),
        }

    @staticmethod
    def _deduct_sec48(acquisition_cost: int) -> dict:
        return {
            "AquisitCost": acquisition_cost,
            "ImproveCost": 0,
            "ExpOnTrans": 0,
            "TotalDedn": acquisition_cost,
        }

    def _schedule_cg(self, body: dict, draft: ReturnDraft) -> None:
        net = self._cg_net(draft)
        stcg_111a, stcg_slab = net["stcg_111a"], net["stcg_slab"]
        ltcg_112a, ltcg_other = net["ltcg_112a"], net["ltcg_other_12_5"]

        sched = body["ScheduleCGFor23"]
        stcg = sched["ShortTermCapGainFor23"]
        # 111A: listed equity / equity MF STCG at 20% ("1A" per the schema notes).
        sale, cost, _ = self._cg_sale(draft, "stcg_111a", stcg_111a)
        if sale or cost:
            stcg["EquityMFonSTT"] = [{
                "MFSectionCode": "1A",
                "EquityMFonSTTDtls": {
                    "FullConsideration": sale,
                    "DeductSec48": self._deduct_sec48(cost),
                    "BalanceCG": stcg_111a,
                    "LossSec94of7Or94of8": 0,
                    "CapgainonAssets": stcg_111a,
                },
            }]
        # Slab-rate short-term gains: other assets.
        row = self._other_asset_row(draft, "stcg_slab", stcg_slab)
        if row:
            stcg["SaleOnOtherAssets"] = {**row, "LossSec94of7Or94of8": 0}
        stcg["TotalSTCG"] = stcg_111a + stcg_slab

        ltcg = sched["LongTermCapGain23"]
        # B3a — long-term gains on listed equity / equity MF u/s 112A.
        if ltcg_112a:
            ltcg["SaleOfEquityShareUs112A"] = {
                "BalanceCG": ltcg_112a,
                "DeductionUs54F": 0,
                "CapgainonAssets": ltcg_112a,
            }
        row = self._other_asset_row(draft, "ltcg_other_12_5", ltcg_other)
        if row:
            ltcg["SaleofAssetNADtls"] = {"SaleofAssetNA": {**row, "DeductionUs54F": 0}}
        ltcg["TotalLTCG"] = ltcg_112a + ltcg_other

        after = self._income_after_current_losses(draft)
        total = sum(after.values())
        sched["SumOfCGIncm"] = total
        sched["TotScheduleCGFor23"] = total
        self._current_year_losses(sched["CurrYrLosses"], draft, after)
        # Table F: when what is left after losses arose
        for cell, key in (("ShortTermUnder20Per", "stcg_111a"), ("ShortTermUnderAppRate", "stcg_slab"),
                          ("LongTermUnder12_5Per", "ltcg")):
            sched["AccruOrRecOfCG"][cell]["DateRange"].update((draft.gain_periods or {}).get(key, {}))

    def _other_asset_row(self, draft: ReturnDraft, bucket: str, net: int) -> dict | None:
        """A sale of assets with no section of their own.

        Foreign shares go in the "unquoted shares" cells: they are not quoted on an
        Indian exchange. Their market value is the price received.
        """
        sale, cost, foreign = self._cg_sale(draft, bucket, net)
        if not (sale or cost):
            return None
        foreign = min(foreign, sale)
        return {
            "FullValueConsdRecvUnqshr": foreign,
            "FairMrktValueUnqshr": foreign,
            "FullValueConsdSec50CA": foreign,
            "FullValueConsdOthUnqshr": sale - foreign,
            "FullConsideration": sale,
            "DeductSec48": self._deduct_sec48(cost),
            "BalanceCG": net,
            "CapgainonAssets": net,
        }

    def _current_year_losses(self, curr: dict, draft: ReturnDraft, after: dict) -> None:
        """Table E: which class of loss was set off against which class of gain."""
        setoff = draft.setoff or {}
        created = (draft.carryforward or {}).get("created_this_year") or {}
        cross = setoff.get("cross") or {}
        income = setoff.get("class_income") or {}
        c20, capp = cross.get("stcg_111a") or {}, cross.get("stcg_slab") or {}
        ltcl_left = created.get("ltcl", 0.0)
        ltcg_after = after["ltcg_112a"] + after["ltcg_other_12_5"]

        def used(c: dict) -> float:
            return c.get("stcg", 0.0) + c.get("ltcg", 0.0)

        curr["InLossSetOff"] = self._loss_row(
            c20.get("loss", 0.0), capp.get("loss", 0.0), ltcl_left)
        curr["TotLossSetOff"] = self._loss_row(used(c20), used(capp), 0.0)
        curr["LossRemainSetOff"] = self._loss_row(
            c20.get("left", 0.0), capp.get("left", 0.0), ltcl_left)
        curr["InStcg20Per"].update(
            CurrYearIncome=_r(income.get("stcg_111a", after["stcg_111a"])),
            StclSetoffAppRate=_r(capp.get("stcg", 0.0)),
            CurrYrCapGain=after["stcg_111a"],
        )
        curr["InStcgAppRate"].update(
            CurrYearIncome=_r(income.get("stcg_slab", after["stcg_slab"])),
            StclSetoff20Per=_r(c20.get("stcg", 0.0)),
            CurrYrCapGain=after["stcg_slab"],
        )
        curr["InLtcg12_5Per"].update(
            CurrYearIncome=_r(income.get("ltcg", ltcg_after)),
            StclSetoff20Per=_r(c20.get("ltcg", 0.0)),
            StclSetoffAppRate=_r(capp.get("ltcg", 0.0)),
            CurrYrCapGain=ltcg_after,
        )

    @staticmethod
    def _loss_row(stcl_20: float, stcl_app: float, ltcl: float) -> dict:
        return {
            "StclSetoff20Per": _r(stcl_20),
            "StclSetoff30Per": 0,
            "StclSetoffAppRate": _r(stcl_app),
            "StclSetoffDTAARate": 0,
            "LtclSetOff12_5Per": _r(ltcl),
            "LtclSetOffDTAARate": 0,
        }

    # ── Schedule 112A ─────────────────────────────────────────────────────────

    def _schedule_112a(self, body: dict, draft: ReturnDraft) -> None:
        s = draft.schedule_112a or {}
        rows = s.get("rows", [])
        if not rows:
            body.pop("Schedule112A", None)
            return
        node = body["Schedule112A"]
        node["Schedule112ADtls"] = [
            {
                "ShareOnOrBefore": r["share_on_or_before"],
                "ISINCode": r.get("isin") or "INNOTREQUIRD",
                "ShareUnitName": r.get("name") or "CONSOLIDATED",
                "NumSharesUnits": r["units"],
                "SalePricePerShareUnit": r["sale_price_per_unit"],
                "TotSaleValue": _r(r["tot_sale_value"]),
                "CostAcqWithoutIndx": _r(r["cost_acq_without_indx"]),
                "AcquisitionCost": _r(r["acquisition_cost"]),
                "LTCGBeforelowerB1B2": _r(r["ltcg_before_lower"]),
                "FairMktValuePerShareunit": r["fmv_per_unit"],
                "TotFairMktValueCapAst": _r(r["tot_fmv"]),
                "ExpExclCnctTransfer": _r(r["exp_transfer"]),
                "TotalDeductions": _r(r["total_deductions"]),
                "Balance": _r(r["balance"]),
            }
            for r in rows
        ]
        node["SaleValue112A"] = _r(s.get("sale_value", 0))
        node["CostAcqWithoutIndx112A"] = _r(s.get("cost_acq_without_indx", 0))
        node["AcquisitionCost112A"] = _r(s.get("acquisition_cost", 0))
        node["LTCGBeforelowerB1B2112A"] = _r(s.get("ltcg_before_lower", 0))
        node["FairMktValueCapAst112A"] = _r(s.get("tot_fmv", 0))
        node["ExpExclCnctTransfer112A"] = _r(s.get("exp_transfer", 0))
        node["Deductions112A"] = _r(s.get("deductions", 0))
        node["Balance112A"] = _r(s.get("balance", 0))
        node["TotalBalance112A"] = _r(s.get("total_balance", 0))

    # ── Schedule SI — income charged at special rates ─────────────────────────

    def _schedule_si(self, body: dict, draft: ReturnDraft) -> None:
        special = self._special_rate_income(draft)
        stcg_111a = special["stcg_111a"]
        ltcg_112a_taxable = special["ltcg_112a"]
        ltcg_other = special["ltcg_other"]

        lines = []
        if stcg_111a:
            lines.append({"SecCode": "1A", "SplRatePercent": 20.0,
                          "SplRateInc": stcg_111a,
                          "SplRateIncTax": _r(stcg_111a * 0.20)})
        if ltcg_112a_taxable:
            lines.append({"SecCode": "2A", "SplRatePercent": 12.5,
                          "SplRateInc": ltcg_112a_taxable,
                          "SplRateIncTax": _r(ltcg_112a_taxable * 0.125)})
        if ltcg_other:
            lines.append({"SecCode": "21", "SplRatePercent": 12.5,
                          "SplRateInc": ltcg_other,
                          "SplRateIncTax": _r(ltcg_other * 0.125)})

        si = body["ScheduleSI"]
        if not lines:
            # SplCodeRateTax has minItems 1; omit the schedule when nothing is
            # charged at a special rate (ScheduleSI is not a required schedule).
            body.pop("ScheduleSI", None)
            return
        si["SplCodeRateTax"] = lines
        si["TotSplRateInc"] = sum(l["SplRateInc"] for l in lines)
        si["TotSplRateIncTax"] = sum(l["SplRateIncTax"] for l in lines)

    @staticmethod
    def _other_sources(draft: ReturnDraft) -> int:
        b = draft.buckets or {}
        return _r(b.get("other_interest", 0.0)) + _r(
            b.get("dividends", 0.0) + b.get("foreign_dividends", 0.0))

    # ── Schedule CYLA ─────────────────────────────────────────────────────────

    def _schedule_cyla(self, body: dict, draft: ReturnDraft) -> None:
        """No house-property or other-source loss is supported, so nothing is set off."""
        cg = self._income_after_current_losses(draft)
        heads = {
            "Salary": _r((draft.buckets or {}).get("salary", 0.0)),
            "STCG20Per": cg["stcg_111a"],
            "STCGAppRate": cg["stcg_slab"],
            "LTCG12_5Per": cg["ltcg_112a"] + cg["ltcg_other_12_5"],
            "OthSrcExclRaceHorse": self._other_sources(draft),
        }
        for head, income in heads.items():
            body["ScheduleCYLA"][head] = {"IncCYLA": {
                "IncOfCurYrUnderThatHead": income, "IncOfCurYrAfterSetOff": income,
            }}

    # ── Part B-TI ─────────────────────────────────────────────────────────────

    def _part_b_ti(self, body: dict, draft: ReturnDraft, inp: ReturnInput) -> None:
        b = draft.buckets or {}
        tax = draft.tax or {}
        setoff = draft.setoff or {}
        cf = draft.carryforward or {}

        salary = _r(b.get("salary", 0.0))
        os_total = self._other_sources(draft)
        # Capital gains arrive here after the year's own capital losses (Schedule CG).
        cg_after = self._income_after_current_losses(draft)
        stcg = cg_after["stcg_111a"] + cg_after["stcg_slab"]
        ltcg = cg_after["ltcg_112a"] + cg_after["ltcg_other_12_5"]
        cg_total = stcg + ltcg
        special = self._special_rate_income(draft)

        applied_brought = _r(setoff.get("cf_stcl_used", 0.0)) + _r(setoff.get("cf_ltcl_used", 0.0))
        created = (cf.get("created_this_year") or {})
        carried_fwd = _r(created.get("stcl", 0.0)) + _r(created.get("ltcl", 0.0))

        total_ti = salary + cg_total + os_total
        gross_total_income = total_ti - applied_brought
        deductions = _r(tax.get("chapter_via_inr", 0.0))
        total_income = _r(round_to_ten(gross_total_income - deductions))   # s.288A

        ti = body["PartB-TI"]
        ti["Salaries"] = salary
        ti["IncomeFromHP"] = 0
        cg = ti["CapGain"]
        cg["ShortTerm"]["ShortTerm20Per"] = cg_after["stcg_111a"]
        cg["ShortTerm"]["ShortTermAppRate"] = cg_after["stcg_slab"]
        cg["ShortTerm"]["TotalShortTerm"] = stcg
        cg["LongTerm"]["LongTerm12_5Per"] = ltcg
        cg["LongTerm"]["TotalLongTerm"] = ltcg
        cg["ShortTermLongTermTotal"] = cg_total
        cg["TotalCapGains"] = cg_total

        ti["IncFromOS"]["OtherSrcThanOwnRaceHorse"] = os_total
        ti["IncFromOS"]["TotIncFromOS"] = os_total

        ti["TotalTI"] = total_ti
        # House-property and other-source losses only; neither is supported.
        ti["CurrentYearLoss"] = 0
        ti["BalanceAfterSetoffLosses"] = total_ti
        ti["BroughtFwdLossesSetoff"] = applied_brought
        ti["GrossTotalIncome"] = gross_total_income
        ti["IncChargeTaxSplRate111A112"] = special["stcg_111a"] + special["ltcg_112a"]
        ti["DeductionsUnderScheduleVIA"] = deductions
        ti["TotalIncome"] = total_income
        ti["IncChargeableTaxSplRates"] = sum(special.values())
        ti["NetAgricultureIncomeOrOtherIncomeForRate"] = 0
        ti["AggregateIncome"] = total_income
        ti["LossesOfCurrentYearCarriedFwd"] = carried_fwd
        ti["DeemedIncomeUs115JC"] = 0

    # ── Part B-TTI — computation of tax liability ─────────────────────────────

    def _part_b_tti(self, body: dict, draft: ReturnDraft, inp: ReturnInput) -> None:
        tax = draft.tax or {}
        normal = _r(tax.get("normal_tax_inr", 0.0))
        special = _r(
            tax.get("stcg_111a_tax_inr", 0.0)
            + tax.get("ltcg_112a_tax_inr", 0.0)
            + tax.get("ltcg_other_tax_inr", 0.0)
        )
        rebate = _r(tax.get("rebate_87a_inr", 0.0))
        surcharge = _r(tax.get("surcharge_inr", 0.0))
        cess = _r(tax.get("cess_inr", 0.0))
        before_relief = _r(tax.get("surcharge_before_relief_inr", tax.get("surcharge_inr", 0.0)))
        relief, relief_90, relief_91 = _foreign_tax_relief(draft, tax)
        # Added up from the rounded cells, so the form's own arithmetic holds.
        gross = normal + special - rebate + surcharge + cess
        total = max(0, gross - relief)

        tti = body["PartB_TTI"]
        # (The surcharge, cess and total directly under PartB_TTI are for alternate
        # minimum tax, s.115JC, which does not apply: they stay 0.)
        tti["AssetOutIndiaFlag"] = (
            "YES" if draft.foreign_assets or draft.foreign_income else "NO"
        )

        ctl = tti["ComputationOfTaxLiability"]
        tpo = ctl["TaxPayableOnTI"]
        tpo["TaxAtNormalRatesOnAggrInc"] = normal
        tpo["TaxAtSpecialRates"] = special
        tpo["RebateOnAgriInc"] = 0
        tpo["TaxPayableOnTotInc"] = normal + special
        ctl["Rebate87A"] = rebate
        ctl["TaxPayableOnRebate"] = normal + special - rebate
        ctl["SurchargeOnAboveCroreBeforeMarginal"] = before_relief
        ctl["SurchargeOnAboveCrore"] = surcharge
        ctl["TotalSurcharge"] = surcharge
        ctl["EducationCess"] = cess
        ctl["GrossTaxLiability"] = gross
        ctl["GrossTaxPayable"] = gross
        ctl["GrossTaxPay"] = {"TaxInc17": gross, "TaxDeferred17": 0, "TaxDeferredPayableCY": 0}
        ctl["CreditUS115JD"] = 0
        ctl["TaxPayAfterCreditUs115JD"] = gross
        ctl["NetTaxLiability"] = total
        ctl["AggregateTaxInterestLiability"] = total
        if relief:
            ctl["TaxRelief"] = {
                "Section89": 0, "Section90": relief_90, "Section91": relief_91,
                "TotTaxRelief": relief,
            }

        schedules, paid = schedule_taxes_paid.build(inp, self.form)
        body.update(schedules)
        tti["TaxPaid"]["TaxesPaid"].update(paid)
        taxes_paid = paid["TotalTaxesPaid"]
        tti["TaxPaid"]["BalTaxPayable"] = _r(round_to_ten(max(0, total - taxes_paid)))   # s.288B
        tti["Refund"]["RefundDue"] = _r(round_to_ten(max(0, taxes_paid - total)))
        if inp.bank_accounts:
            tti["Refund"]["BankAccountDtls"] = {
                "BankDtlsFlag": "Y", "AddtnlBankDetails": identity.bank_rows(inp.bank_accounts),
            }

    # ── Schedule VIA — Chapter VI-A deductions (those the regime allows) ──────────────

    def _schedule_via(self, body: dict, draft: ReturnDraft, inp: ReturnInput) -> None:
        from app.engine.itr.builders.common import chapter_via_blocks

        tax = draft.tax or {}
        applied, regime = _r(tax.get("chapter_via_inr", 0.0)), tax.get("regime", "new")
        if not applied and not deductions.allowed_for(inp, regime):
            # Nothing this regime allows: omit the schedule rather than emit zeros.
            body.pop("ScheduleVIA", None)
            return
        usr, allowed = chapter_via_blocks(
            self._schema,
            self._schema["definitions"]["UsrDeductUndChapVIA"],
            self._schema["definitions"]["DeductUndChapVIA"],
            inp, regime, applied, form="ITR-2",
        )
        body["ScheduleVIA"] = {"UsrDeductUndChapVIA": usr, "DeductUndChapVIA": allowed}
        if regime == "old":
            body.update(deductions.schedules(inp))

    # ── Schedule CFL / BFLA ───────────────────────────────────────────────────

    def _schedule_cfl(self, body: dict, draft: ReturnDraft) -> None:
        from app.engine.itr.schedule_cfl import BroughtForwardLoss, build_schedule_cfl

        cf = draft.carryforward or {}
        created = cf.get("created_this_year") or {}
        setoff = draft.setoff or {}
        brought = [
            BroughtForwardLoss(
                loss_type=r["loss_type"],
                ay_label=r["ay_label"],
                amount=r.get("amount", 0.0),
                remaining=r.get("remaining", 0.0),
                filing_date=r.get("filing_date") or "",
            )
            for r in (cf.get("brought_forward") or [])
        ]
        body["ScheduleCFL"] = build_schedule_cfl(
            current_ay=self.ay_label,
            brought_forward=brought,
            setoff_stcl=setoff.get("cf_stcl_used", 0.0),
            setoff_ltcl=setoff.get("cf_ltcl_used", 0.0),
            created_stcl=created.get("stcl", 0.0),
            created_ltcl=created.get("ltcl", 0.0),
        )

    def _schedule_bfla(self, body: dict, draft: ReturnDraft) -> None:
        from app.engine.itr.schedule_bfla import build_schedule_bfla

        body["ScheduleBFLA"] = build_schedule_bfla(
            cyl=self._income_after_current_losses(draft),
            final=draft.buckets or {},
            setoff=draft.setoff or {},
            gross_total_income=body["PartB-TI"].get("GrossTotalIncome", 0),
            salary=(draft.buckets or {}).get("salary", 0.0),
            other_sources=self._other_sources(draft),
        )

    # ── Schedule FA ───────────────────────────────────────────────────────────

    def _schedule_fa(self, body: dict, draft: ReturnDraft) -> None:
        from app.engine.itr.schedule_fa import (
            ForeignAssetRow,
            build_schedule_fa,
            calendar_year_window,
        )

        rows = [ForeignAssetRow(**r) for r in (draft.foreign_assets or [])]
        calendar_year = calendar_year_window(draft.fy_label)[0].year
        node = build_schedule_fa(rows, calendar_year=calendar_year, ay_label=self.ay_label)
        if node is None:
            body.pop("ScheduleFA", None)   # optional; omit rather than emit empty rows
        else:
            body["ScheduleFA"] = node

    # ── Schedule FSI / TR1 ────────────────────────────────────────────────────

    def _schedule_fsi(self, body: dict, draft: ReturnDraft) -> None:
        from app.engine.itr.schedule_fsi import ForeignIncomeRow, build_schedule_fsi, build_schedule_tr1

        rows = [ForeignIncomeRow(**r) for r in (draft.foreign_income or [])]
        fsi = build_schedule_fsi(rows, ay_label=self.ay_label)
        tr1 = build_schedule_tr1(rows, ay_label=self.ay_label)
        if fsi is None:
            body.pop("ScheduleFSI", None)
            body.pop("ScheduleTR1", None)
        else:
            body["ScheduleFSI"] = fsi
            if tr1 is None:
                body.pop("ScheduleTR1", None)
            else:
                body["ScheduleTR1"] = tr1

    # ── Verification ──────────────────────────────────────────────────────────

    def _verification(self, body: dict, inp: ReturnInput) -> None:
        decl = body["Verification"]["Declaration"]
        decl["AssesseeVerName"] = inp.verification.get("name") or inp.full_name or "NA"
        decl["FatherName"] = inp.verification.get("father_name") or "NA"
        decl["AssesseeVerPAN"] = self._safe_pan(
            inp.verification.get("pan") or inp.pan
        )
        body["Verification"]["Capacity"] = (
            "K" if inp.is_huf else inp.verification.get("capacity") or "S"
        )
        place = inp.verification.get("place") or inp.address.city
        if place:
            body["Verification"]["Place"] = place


@register_builder
class Itr2BuilderAY2026(Itr2Builder):
    """ITR-2 for AY 2026-27 (FY 2025-26)."""

    ay_label = "2026-27"
    assessment_year = "2026"
    filing_due_date = "2026-07-31"
    creation_floor = date(2026, 4, 1)
