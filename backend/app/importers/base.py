from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import ClassVar, Protocol, Optional, Any


@dataclass
class ValidationResult:
    """Result of importer validation.
    
    Attributes:
        is_valid: True if validation passed, False otherwise
        errors: List of user-facing error messages
        required_inputs: Dict of helpful hints for user input correction, 
                        e.g. {"required_months": ["2025-03"], "provided_months": ["2025-01"]}
    """
    is_valid: bool
    errors: list[str] = field(default_factory=list)  # User-facing error messages
    required_inputs: dict[str, Any] = field(default_factory=dict)  # Hints for user, e.g., {"required_months": ["2025-03"]}


@dataclass
class ParsedTransaction:
    """Represents a single parsed transaction from an import source."""
    source: str                    # "zerodha", "nps", "cas"
    asset_name: str                # human-readable name
    asset_identifier: str          # ISIN for stocks, scheme name for NPS
    asset_type: str                # "STOCK_IN", "NPS", "MF", etc.
    txn_type: str                  # "BUY", "SELL", "CONTRIBUTION", etc.
    date: date
    units: Optional[float] = None
    price_per_unit: Optional[float] = None
    amount_inr: float = 0.0       # signed: negative=outflow, positive=inflow
    charges_inr: float = 0.0
    txn_id: str = ""               # unique, either native or SHA-256 hash
    former_txn_id: Optional[str] = None     # how the row was stored before; counts only with the same date and type
    lot_id: Optional[str] = None
    notes: Optional[str] = None
    # Extra metadata for asset creation
    isin: Optional[str] = None
    exchange: Optional[str] = None
    mfapi_scheme_code: Optional[str] = None
    scheme_category: Optional[str] = None
    asset_class: Optional[str] = None     # e.g. "EQUITY", "DEBT" — overrides ASSET_CLASS_MAP if set
    forex_rate: Optional[float] = None    # USD/INR rate used for conversion
    # CAS only: the row as printed (unsigned), whose PAN it belongs to, and the unit
    # ratio of a face-value change (new units per old unit).
    stated_amount_inr: Optional[float] = None
    stated_units: Optional[float] = None
    holder_pan: Optional[str] = None
    split_ratio: Optional[float] = None


@dataclass
class ParsedFundSnapshot:
    """Closing balance summary extracted from a CAS PDF per fund."""
    isin: str
    asset_name: str
    date: date                  # NAV date from CAS
    closing_units: float
    nav_price_inr: float        # INR per unit (not paise)
    market_value_inr: float     # total INR
    total_cost_inr: float       # cost basis INR
    holder_pan: Optional[str] = None


@dataclass(frozen=True)
class ParsedDeposit:
    """The terms printed on a fixed deposit advice."""
    bank: str
    account: str
    principal_inr: float
    rate_pct: float
    start_date: date
    maturity_date: date
    maturity_inr: float
    compounding: str = "QUARTERLY"

    @property
    def identifier(self) -> str:
        # A renewal keeps the account number, but is a new deposit.
        return f"{self.bank}:{self.account}:{self.start_date}"


@dataclass(frozen=True)
class ClosingUnits:
    """Units of one holding at the end of a statement, as printed."""
    name: str
    day: date
    units: float


@dataclass(frozen=True)
class EPFClosing:
    """Balances printed on an EPF passbook, which cover its rows up to `day`."""
    account: str
    day: date
    epf_inr: float              # employee and employer together
    pension_inr: float
    with_interest: bool = True  # False: printed before the interest of its year was credited


@dataclass(frozen=True)
class DematHolding:
    """Units of one security in a demat account, as printed."""
    isin: str
    name: str
    day: date
    units: float


@dataclass
class ImportResult:
    """Result of parsing a file."""
    source: str
    transactions: list[ParsedTransaction] = field(default_factory=list)
    snapshots: list[ParsedFundSnapshot] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)       # something may be wrong
    risks: list[str] = field(default_factory=list)          # warnings, and what a trial import showed
    notices: list[str] = field(default_factory=list)        # worth showing, nothing wrong
    notes: list[str] = field(default_factory=list)          # shown with what a trial import showed
    duplicate_count: int = 0
    # Every parsed txn_id before deduplication (superset of transactions'
    # ids). Snapshot sources (fidelity_open) use it to tell unchanged rows
    # (dedup-skipped, still current) apart from stale rows (absent, prune).
    all_txn_ids: list[str] = field(default_factory=list)
    # CAS only: (id of a stored row, the same row as parsed now). Commit refreshes these
    # in place instead of inserting a second copy.
    superseded: list[tuple[int, ParsedTransaction]] = field(default_factory=list)
    # Rows the deduplicator left out because their txn_id is already stored.
    recognised: list[ParsedTransaction] = field(default_factory=list)
    # NPS only.
    closing_units: list[ClosingUnits] = field(default_factory=list)
    # EPF only.
    epf_closing: Optional[EPFClosing] = None
    # CDSL only: compared with the tracker, never imported.
    demat: list[DematHolding] = field(default_factory=list)
    # Paasa weekly snapshot: the account's holdings (isin is the ticker), compared with the Paasa trades stored.
    account: list[DematHolding] = field(default_factory=list)
    statement_start: Optional[date] = None
    # Fidelity only: the share it is about, and whether another file may settle its warnings.
    ticker: str = ""
    needs_another_file: bool = False
    # FD advices only: the terms, and the stored FD they are about if there is one.
    deposit: Optional[ParsedDeposit] = None
    deposit_asset_id: Optional[int] = None
    # First and last transaction dates in the file, duplicates included.
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    closing_valuation_inr: Optional[float] = None
    closing_valuation_date: Optional[date] = None
    closing_valuation_source: Optional[str] = None
    closing_valuation_notes: Optional[str] = None


class LegacyBaseImporter(Protocol):
    def parse(self, file_bytes: bytes, filename: str = "") -> ImportResult: ...


class BaseImporter(ABC):
    """
    Abstract base class for all file importers.

    Class variables (must be set on each concrete subclass):
        source:     identifier string, e.g. "zerodha", "cas", "groww"
        asset_type: string asset type, e.g. "STOCK_IN", "MF"
        format:     file format, e.g. "csv", "pdf"

    Adding a new provider: create a new subclass, decorate with @register_importer.
    No other files need to change.
    """
    source: ClassVar[str]
    asset_type: ClassVar[str]
    format: ClassVar[str]

    @abstractmethod
    def parse(self, file_bytes: bytes) -> "ImportResult": ...

    def validate(self, result: "ImportResult") -> ValidationResult:
        """Post-parse validation hook. Default: always passes. Override for custom checks.
        
        This method is called after parse() completes. Subclasses can override to validate
        parsed results or check for required inputs (e.g., exchange_rates completeness).
        
        Args:
            result: ImportResult from parse()
        
        Returns:
            ValidationResult with is_valid, errors, and optional required_inputs hints
        """
        return ValidationResult(is_valid=True, errors=[], required_inputs={})
