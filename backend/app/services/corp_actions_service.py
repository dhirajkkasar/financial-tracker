import re
import logging
import requests
from datetime import date, datetime, timedelta
from sqlalchemy.orm import Session
from app.models.asset import Asset, AssetType
from app.models.transaction import Transaction, TransactionType
from app.repositories.transaction_repo import TransactionRepository

logger = logging.getLogger(__name__)

NSE_BASE = "https://www.nseindia.com"
NSE_CORP_ACTIONS_URL = (
    NSE_BASE + "/api/corporates-corporateActions"
    "?index=equities&symbol={symbol}&from_date={from_dt}&to_date={to_dt}"
)
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
NSE_DATE_FORMAT_PARAM = "%d-%m-%Y"    # for query params: 01-01-2020
NSE_DATE_FORMAT_RESP  = "%d-%b-%Y"    # for response exDate: 09-JAN-2020

_DIVIDEND_AMOUNT = r"(?i)dividend.*?\br[se]\.?\s*(\d+(?:\.\d+)?)"


def parse_corp_action_subject(subject: str) -> dict | None:
    """Parse NSE corporate action subject string into a structured dict.

    Returns:
        {"kind": "BONUS", "ratio": float}  — new units per existing unit
        {"kind": "SPLIT", "ratio": float}  — new units per old unit (old_fv / new_fv)
        {"kind": "DIVIDEND", "per_share_inr": float}
        None — for unrecognised / unsupported actions (Buyback, Rights, etc.)
    """
    # BONUS: e.g. "Bonus 1:1", "Bonus Issue 2:1", "Bonus 1:2"
    bonus_match = re.search(r"(?i)bonus\b.*?(\d+)\s*:\s*(\d+)", subject)
    if bonus_match:
        new_shares = int(bonus_match.group(1))
        existing_shares = int(bonus_match.group(2))
        return {"kind": "BONUS", "ratio": new_shares / existing_shares}

    # SPLIT: e.g. "Sub-Division / Split From Rs 10/- To Rs 2/-"
    split_match = re.search(
        r"(?i)(?:sub.?division|split).*?from\s+rs\.?\s*([\d.]+).*?to\s+rs\.?\s*([\d.]+)",
        subject,
    )
    if split_match:
        old_fv = float(split_match.group(1))
        new_fv = float(split_match.group(2))
        return {"kind": "SPLIT", "ratio": old_fv / new_fv}

    # DIVIDEND: e.g. "Interim Dividend - Rs 3 Per Share", "Dividend Re. 1 Per Share"
    # Matches both "Rs." (≥₹1) and "Re." (sub-₹1) rupee notations used by NSE.
    # One notice can carry several, e.g. an interim and a special dividend.
    amounts = re.findall(_DIVIDEND_AMOUNT, subject)
    if amounts:
        return {"kind": "DIVIDEND", "per_share_inr": sum(map(float, amounts))}

    return None


def parse_corp_action_subjects(subject: str) -> list[dict]:
    """Every action in a notice: a bonus or split may be announced with a dividend."""
    first = parse_corp_action_subject(subject)
    if first is None or first["kind"] == "DIVIDEND":
        return [first] if first else []
    amounts = re.findall(_DIVIDEND_AMOUNT, subject)
    return [first] + ([{"kind": "DIVIDEND", "per_share_inr": sum(map(float, amounts))}] if amounts else [])


ADD_TYPES = {"BUY", "SIP", "VEST", "BONUS"}
SUB_TYPES = {"SELL", "REDEMPTION"}


def is_held_on_date(txns: list[Transaction], target_date: date) -> bool:
    """Return True if the asset was held (net positive units) at target_date."""
    net = 0.0
    for t in txns:
        if t.date > target_date:
            continue
        if t.type.value in ADD_TYPES:
            net += t.units or 0.0
        elif t.type.value in SUB_TYPES:
            net -= t.units or 0.0
    return net > 0


def units_held_at_date(txns: list[Transaction], target_date: date) -> float:
    """Return the net units held at (up to and including) target_date. Never negative."""
    net = 0.0
    for t in txns:
        if t.date > target_date:
            continue
        if t.type.value in ADD_TYPES:
            net += t.units or 0.0
        elif t.type.value in SUB_TYPES:
            net -= t.units or 0.0
    return max(0.0, net)


class NSECorpActionFetcher:
    def __init__(self):
        self._session = requests.Session()
        try:
            self._session.get(NSE_BASE, headers=NSE_HEADERS, timeout=10)
        except Exception as e:
            logger.warning("NSE session init failed: %s", e)

    def fetch(self, symbol: str, from_date: date, to_date: date) -> list[dict]:
        """Returns list of raw NSE corporate action dicts. Returns [] on any error."""
        url = NSE_CORP_ACTIONS_URL.format(
            symbol=symbol,
            from_dt=from_date.strftime(NSE_DATE_FORMAT_PARAM),
            to_dt=to_date.strftime(NSE_DATE_FORMAT_PARAM),
        )
        try:
            resp = self._session.get(url, headers=NSE_HEADERS, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list):
                return []
            return data
        except Exception as e:
            logger.warning("NSE corp actions fetch failed for %s: %s", symbol, e)
            return []

    @staticmethod
    def parse_ex_date(ex_date_str: str) -> date | None:
        """Parse NSE ex_date format '09-JAN-2020' → date(2020, 1, 9). Returns None on failure."""
        try:
            return datetime.strptime(ex_date_str.strip(), NSE_DATE_FORMAT_RESP).date()
        except (ValueError, AttributeError):
            return None


class CorpActionsService:
    def __init__(self, db: Session):
        self.db = db
        self.txn_repo = TransactionRepository(db)
        self.fetcher = NSECorpActionFetcher()

    def process_all_stocks(self) -> dict:
        """Fetch and apply corp actions for ALL STOCK_IN assets.

        Sold shares are included: they earned dividends while they were held.
        """
        assets = self.db.query(Asset).filter(
            Asset.asset_type == AssetType.STOCK_IN,
        ).all()
        result = _empty_result()
        for asset in assets:
            ar = self.process_asset(asset)
            for k in result:
                result[k] += ar[k]
        self.db.commit()
        return result

    def process_asset_by_id(self, asset_id: int) -> dict:
        """Fetch and apply corp actions for one asset by ID. Validates type."""
        from app.middleware.error_handler import NotFoundError, ValidationError
        asset = self.db.query(Asset).filter(Asset.id == asset_id).first()
        if not asset:
            raise NotFoundError(f"Asset {asset_id} not found")
        if asset.asset_type != AssetType.STOCK_IN:
            raise ValidationError("Corp actions only apply to STOCK_IN assets")
        result = self.process_asset(asset)
        self.db.commit()
        return result

    def process_asset(self, asset: Asset) -> dict:
        """Fetch and apply corp actions for one asset. Returns result dict."""
        result = _empty_result()
        isin = asset.identifier
        symbol = asset.name  # NSE uses ticker as symbol

        if not isin and not symbol:
            return result

        txns = self.txn_repo.list_by_asset(asset.id)
        if not txns:
            return result

        # Date range: earliest BUY to today (or latest SELL date if fully exited)
        buy_dates = [t.date for t in txns if t.type.value in {"BUY", "SIP", "VEST"}]
        if not buy_dates:
            return result
        from_date = min(buy_dates)
        to_date = date.today()

        raw_actions = self.fetcher.fetch(symbol, from_date, to_date)

        actions = []
        for action in raw_actions:
            ex_date = self.fetcher.parse_ex_date(action.get("exDate") or action.get("ex_date") or "")
            if ex_date:
                notice = action.get("subject") or action.get("purpose") or ""
                actions.extend((ex_date, parsed) for parsed in parse_corp_action_subjects(notice))
        # Dividends sharing an ex-date become one row; a repeated notice counts once.
        dividends: dict[date, set[float]] = {}
        for ex_date, parsed in actions:
            if parsed["kind"] == "DIVIDEND":
                dividends.setdefault(ex_date, set()).add(parsed["per_share_inr"])
        actions = [a for a in actions if a[1]["kind"] != "DIVIDEND"] + [
            (d, {"kind": "DIVIDEND", "per_share_inr": sum(amounts)}) for d, amounts in dividends.items()
        ]
        # Oldest first: each action changes the share count the next one applies to.
        actions.sort(key=lambda a: a[0])

        for ex_date, parsed in actions:
            # Shares must be held before the ex-date to qualify.
            if not is_held_on_date(txns, ex_date - timedelta(days=1)):
                continue

            kind = parsed["kind"]
            if kind == "BONUS":
                self._apply_bonus(asset, isin, txns, ex_date, parsed["ratio"], result)
                txns = self.txn_repo.list_by_asset(asset.id)
            elif kind == "SPLIT":
                self._apply_split(asset, isin, txns, ex_date, parsed["ratio"], result)
                # Reload txns so subsequent bonus/dividend in same batch see updated units.
                txns = self.txn_repo.list_by_asset(asset.id)
            elif kind == "DIVIDEND":
                # Applied splits rescaled the earlier purchases; undo those still to come.
                later_splits = 1.0
                for day, other in actions:
                    if other["kind"] == "SPLIT" and day > ex_date and self._recorded(asset, "split", day):
                        later_splits *= other["ratio"]
                held = units_held_at_date(txns, ex_date - timedelta(days=1)) / later_splits
                self._apply_dividend(asset, isin, held, ex_date, parsed["per_share_inr"], result)

        return result

    def _recorded(self, asset, kind: str, ex_date: date):
        """This holding's row for an action. Not looked up by ID: that has the ISIN of the time, which can change."""
        return next((t for t in self.txn_repo.list_by_asset(asset.id)
                     if t.date == ex_date and t.txn_id.startswith(f"corp_{kind}_")), None)

    def _new_id(self, kind: str, isin, ex_date: date) -> str:
        base = txn_id = f"corp_{kind}_{isin}_{ex_date.isoformat()}"
        n = 1
        while self.txn_repo.get_by_txn_id(txn_id):      # another member holds the same share
            n += 1
            txn_id = f"{base}_{n}"
        return txn_id

    def _apply_bonus(self, asset, isin, txns, ex_date, ratio, result):
        txn_id = self._new_id("bonus", isin, ex_date)
        # A bonus typed in by hand may carry the record or allotment date instead.
        if any(
            t.type == TransactionType.BONUS and abs((t.date - ex_date).days) <= 90 for t in txns
        ):
            result["bonus_skipped"] += 1
            return

        held = units_held_at_date(txns, ex_date - timedelta(days=1))
        bonus_units = round(held * ratio, 6)
        if bonus_units <= 0:
            return

        self.txn_repo.create(
            txn_id=txn_id,
            asset_id=asset.id,
            type=TransactionType.BONUS,
            date=ex_date,
            units=bonus_units,
            price_per_unit=0.0,
            amount_inr=0,
            charges_inr=0,
            notes=f"Corporate action: Bonus {ratio}:1 (NSE)",
        )
        result["bonus_created"] += 1
        logger.info(
            "BONUS created: %s isin=%s ex_date=%s units=%.4f",
            asset.name, isin, ex_date, bonus_units,
        )

    def _apply_split(self, asset, isin, txns, ex_date, ratio, result):
        if self._recorded(asset, "split", ex_date):
            result["split_skipped"] += 1
            return
        marker_id = self._new_id("split", isin, ex_date)

        updated = 0
        # Rescale all buy-side AND sell-side transactions before ex_date so that
        # unit counts remain consistent after the split (e.g. BUY 10 → 50 and
        # SELL 5 → 25 for a 5:1 split).
        for t in txns:
            if t.date >= ex_date:
                continue
            if t.type.value in ("BUY", "SIP", "VEST", "BONUS"):
                t.units = (t.units or 0.0) * ratio
                t.price_per_unit = (
                    (t.price_per_unit or 0.0) / ratio
                    if (t.price_per_unit or 0.0) > 0
                    else 0.0
                )
                updated += 1
            elif t.type.value in ("SELL", "REDEMPTION"):
                t.units = (t.units or 0.0) * ratio
                t.price_per_unit = (
                    (t.price_per_unit or 0.0) / ratio
                    if (t.price_per_unit or 0.0) > 0
                    else 0.0
                )
                updated += 1

        self.txn_repo.create(
            txn_id=marker_id,
            asset_id=asset.id,
            type=TransactionType.SPLIT,
            date=ex_date,
            units=None,
            price_per_unit=None,
            amount_inr=0,
            charges_inr=0,
            notes=(
                f"Corporate action: Split ratio {ratio}:1 (NSE). "
                f"Updated {updated} transactions."
            ),
        )
        # No commit here: an import calls this midway and must stay all-or-nothing.
        self.db.flush()
        result["split_applied"] += 1
        logger.info(
            "SPLIT applied: %s isin=%s ex_date=%s ratio=%.1f updated=%d",
            asset.name, isin, ex_date, ratio, updated,
        )

    def _apply_dividend(self, asset, isin, held, ex_date, per_share_inr, result):
        if held <= 0:
            return
        total_inr = held * per_share_inr
        amount_paise = round(total_inr * 100)
        notes = f"Corporate action: Dividend ₹{per_share_inr}/share (auto-imported from NSE)"

        existing = self._recorded(asset, "div", ex_date)
        if existing:
            if existing.amount_inr == amount_paise:
                result["dividend_skipped"] += 1
                return
            # Our own row, worked out from a share count or notice we have since corrected.
            logger.info("DIVIDEND corrected: %s ex_date=%s", asset.name, ex_date)
            self.txn_repo.update(
                existing, units=held, price_per_unit=per_share_inr, amount_inr=amount_paise, notes=notes
            )
            result["dividend_updated"] += 1
            return

        self.txn_repo.create(
            txn_id=self._new_id("div", isin, ex_date),
            asset_id=asset.id,
            type=TransactionType.DIVIDEND,
            date=ex_date,
            units=held,
            price_per_unit=per_share_inr,
            amount_inr=amount_paise,
            charges_inr=0,
            notes=notes,
        )
        result["dividend_created"] += 1
        logger.info(
            "DIVIDEND created: %s isin=%s ex_date=%s per_share=%.2f total=%.2f",
            asset.name, isin, ex_date, per_share_inr, total_inr,
        )


def _empty_result() -> dict:
    return {
        "bonus_created": 0, "bonus_skipped": 0,
        "split_applied": 0, "split_skipped": 0,
        "dividend_created": 0, "dividend_updated": 0, "dividend_skipped": 0,
    }
