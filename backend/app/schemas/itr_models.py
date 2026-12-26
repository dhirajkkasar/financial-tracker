"""Typed per-year ITR input document.

``ReturnInput`` is the reusable artefact persisted on ``itr_returns.input_json``:
everything the portfolio data cannot supply (identity, bank accounts, salary from
Form 16, savings/dividend income, foreign income/overrides, challans). Next
year's return is seeded by copying the fixed blocks from the prior year.
"""
from __future__ import annotations

from datetime import date as Day
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class AddressIn(BaseModel):
    line1: str = ""                     # flat / door / block
    building: str = ""
    road: str = ""
    line2: str = ""                     # area / locality
    city: str = ""
    state_code: str = ""
    pin: Optional[int] = None
    country_code: str = "91"
    mobile: Optional[str] = None
    email: Optional[str] = None


class BankAccountIn(BaseModel):
    bank_name: str = ""
    account_number: str = ""
    ifsc: str = ""
    account_type: Literal["SBA", "CA", "CC", "OD", "NRO", "NRE", "OTH"] = "SBA"
    is_refund_account: bool = False


class Form16SummaryIn(BaseModel):
    """Deterministic parse of one Form 16 (one employer)."""

    employer_name: str = ""
    employer_tan: str = ""
    employer_address: str = ""
    employer_city: str = ""
    employer_state_code: str = ""
    employer_pin: Optional[int] = None
    employee_pan: str = ""
    employee_name: str = ""
    period_from: Optional[str] = None
    period_to: Optional[str] = None
    gross_salary: float = 0.0
    exemptions_10: float = 0.0
    # Part of it still exempt under s.115BAC (gratuity, leave encashment); None = not stated
    exemptions_10_new_regime: Optional[float] = None
    standard_deduction: float = 0.0
    professional_tax: float = 0.0
    perquisites: float = 0.0
    basic_salary: Optional[float] = Field(default=None, ge=0)    # with dearness allowance; only in some employers' annexure
    profits_in_lieu: float = 0.0
    total_taxable_income: float = 0.0
    chapter_via: dict[str, float] = Field(default_factory=dict)
    tds: float = 0.0
    opted_out_115bac: bool = False
    warnings: list[str] = Field(default_factory=list)
    source: Literal["", "prefill"] = ""     # made from the pre-filled file: a Form 16 takes its place


class OtherIncomeIn(BaseModel):
    savings_interest: float = 0.0
    term_deposit_interest_override: Optional[float] = None
    other_interest: float = 0.0
    interest_on_it_refund: float = 0.0
    dividends: float = 0.0
    dividend_quarters: dict[str, float] = Field(default_factory=dict)


class PaymentIn(BaseModel):
    """One payment claimed under section 80C."""

    reference: str = ""                 # policy, account or receipt number
    amount: float = Field(default=0.0, ge=0)


class HealthInsuranceIn(BaseModel):
    """Section 80D."""

    self_premium: float = Field(default=0.0, ge=0)      # self, spouse, children
    self_insurer: str = ""
    self_policy: str = ""
    self_checkup: float = Field(default=0.0, ge=0)
    parents_premium: float = Field(default=0.0, ge=0)
    parents_insurer: str = ""
    parents_policy: str = ""
    parents_checkup: float = Field(default=0.0, ge=0)
    parents_senior: bool = False


class DeductionsIn(BaseModel):
    """Chapter VI-A claims made directly, with or without a Form 16."""

    section_80c: list[PaymentIn] = Field(default_factory=list)
    health: HealthInsuranceIn = Field(default_factory=HealthInsuranceIn)
    other: dict[str, float] = Field(default_factory=dict)      # schema section name -> amount


class EmployerIn(BaseModel):
    """An employer's address, remembered from year to year by TAN."""

    tan: str = ""
    address: str = ""
    city: str = ""
    state_code: str = ""
    pin: Optional[int] = None


class PropertyIn(BaseModel):
    description: str = ""
    line1: str = ""
    area: str = ""
    city: str = ""
    state_code: str = ""
    pin: Optional[int] = None
    amount: float = Field(default=0.0, ge=0)


class AssetsLiabilitiesIn(BaseModel):
    """Schedule AL, at cost on 31 March."""

    immovable: list[PropertyIn] = Field(default_factory=list)
    deposits: float = Field(default=0.0, ge=0)
    savings: Optional[float] = Field(default=None, ge=0)    # savings accounts; nothing knows them, so asked each year
    shares: float = Field(default=0.0, ge=0)
    insurance: float = Field(default=0.0, ge=0)
    loans_given: float = Field(default=0.0, ge=0)
    cash: float = Field(default=0.0, ge=0)
    jewellery: float = Field(default=0.0, ge=0)
    art: float = Field(default=0.0, ge=0)
    vehicles: float = Field(default=0.0, ge=0)
    liabilities: float = Field(default=0.0, ge=0)
    typed: list[str] = Field(default_factory=list)          # changed by hand: the tracker does not replace them
    confirmed_fy: str = ""              # carried to later years, which must confirm it again


class AisIncomeIn(BaseModel):
    """What the last uploaded AIS reported, to compare with what is declared."""

    savings_interest: float = 0.0
    deposit_interest: float = 0.0
    other_interest: float = 0.0
    refund_interest: float = 0.0
    dividends: float = 0.0


class ForeignIncomeIn(BaseModel):
    # Schedule FSI/TR1 are country-wise; this app targets one jurisdiction at a
    # time (the country the US-broker holdings sit in, by default).
    country: str = "UNITED STATES OF AMERICA"
    tin: str = ""                       # foreign tax identification number
    dividends: float = 0.0
    tax_paid_abroad: float = 0.0        # tax withheld/paid in the foreign country
    relief_section: Literal["90", "90A", "91"] = "90"
    fa_asset_overrides: list[dict] = Field(default_factory=list)


class TdsCreditIn(BaseModel):
    """Tax deducted by someone other than an employer (Form 26AS / Form 16A)."""

    deductor_name: str = ""
    tan: str = ""
    section: str = "194A"               # as printed in Form 26AS
    gross_amount: float = Field(default=0.0, ge=0)
    tds: float = Field(default=0.0, ge=0)
    source: Literal["", "26AS", "prefill"] = ""     # rows read from a document are replaced on re-upload


class TcsCreditIn(BaseModel):
    """Tax collected at source, e.g. on a foreign remittance."""

    collector_name: str = ""
    tan: str = ""
    amount: float = Field(default=0.0, ge=0)
    source: Literal["", "26AS"] = ""


class ChallanIn(BaseModel):
    """Advance tax (paid within the year) or self-assessment tax (paid after it)."""

    bsr_code: str = ""
    date: str = ""
    serial: str = ""
    amount: float = Field(default=0.0, ge=0)

    @field_validator("date")
    @classmethod
    def _as_the_form_wants_it(cls, v: str) -> str:
        """"20260315" becomes "2026-03-15". What is not a date stays, and the return says so."""
        try:
            return Day.fromisoformat(v.strip()).isoformat()
        except ValueError:
            return v


class BroughtForwardLossIn(BaseModel):
    loss_type: Literal["STCL", "LTCL"]
    ay_label: str                       # the year it arose in
    amount: float = Field(default=0.0, ge=0)
    filing_date: str = ""


class PrefillIn(BaseModel):
    """What the department's pre-filled file reported, kept to compare with the return."""

    salary: list[Form16SummaryIn] = Field(default_factory=list)
    savings_interest: float = 0.0
    deposit_interest: float = 0.0
    other_interest: float = 0.0
    refund_interest: float = 0.0
    dividends: float = 0.0
    tds: list[TdsCreditIn] = Field(default_factory=list)
    challans: list[ChallanIn] = Field(default_factory=list)
    losses: list[BroughtForwardLossIn] = Field(default_factory=list)
    has_losses: bool = False            # the file states them, even if none are left
    deductions: dict[str, float] = Field(default_factory=dict)     # offered, never claimed by themselves


class SettledIn(BaseModel):
    """A difference the taxpayer decided on. It opens again when either figure changes."""

    ours: float
    theirs: float
    reason: str = ""


class FilingIn(BaseModel):
    kind: Literal["original", "late", "revised"] = "original"
    receipt_no: str = ""                # of the first return, when this one revises it
    filed_on: str = ""


class ReturnInput(BaseModel):
    member_id: int
    fy_label: str
    ay_label: str
    regime: Literal["new", "old"] = "new"
    residential_status: Literal["RES", "NRI", "NOR"] = "RES"
    residence_condition: str = Field(default="", pattern=r"^[1-9]?$")     # the form's own code; empty = the usual one
    company_director: bool = False
    unlisted_shares: bool = False
    pan: str = ""
    name: str = ""
    first_name: str = ""
    middle_name: str = ""
    last_name: str = ""                 # the parts, when known; else ``name``
    dob: Optional[str] = None
    aadhaar: str = ""
    address: AddressIn = Field(default_factory=AddressIn)
    bank_accounts: list[BankAccountIn] = Field(default_factory=list)
    salary: list[Form16SummaryIn] = Field(default_factory=list)
    other_income: OtherIncomeIn = Field(default_factory=OtherIncomeIn)
    ais: Optional[AisIncomeIn] = None
    prefill: Optional[PrefillIn] = None
    settled: dict[str, SettledIn] = Field(default_factory=dict)
    own_losses: list[Literal["stcl", "ltcl"]] = Field(default_factory=list)    # used instead of the department's
    filing: FilingIn = Field(default_factory=FilingIn)
    employers: list[EmployerIn] = Field(default_factory=list)
    assets_liabilities: Optional[AssetsLiabilitiesIn] = None
    deductions: DeductionsIn = Field(default_factory=DeductionsIn)
    foreign: ForeignIncomeIn = Field(default_factory=ForeignIncomeIn)
    tds_credits: list[TdsCreditIn] = Field(default_factory=list)
    tcs_credits: list[TcsCreditIn] = Field(default_factory=list)
    challans: list[ChallanIn] = Field(default_factory=list)
    verification: dict[str, str] = Field(default_factory=dict)
    creation: dict[str, str] = Field(default_factory=dict)

    @property
    def full_name(self) -> str:
        parts = (self.first_name, self.middle_name, self.last_name)
        return (" ".join(p.strip() for p in parts if p.strip()) if self.last_name.strip() else self.name).strip()

    @property
    def is_huf(self) -> bool:
        """The 4th character of a PAN is the holder type: H = Hindu Undivided Family."""
        return self.pan.strip().upper()[3:4] == "H"
