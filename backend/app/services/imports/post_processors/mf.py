"""
MFPostProcessor — stores the CAS closing balance of a fund and sets its open/closed status.
"""
from typing import ClassVar
import logging

logger = logging.getLogger(__name__)


class MFPostProcessor:
    asset_types: ClassVar[list[str]] = ["MF"]

    def process(self, asset, import_result, uow) -> None:
        # One section per folio: a fund held in two folios is only closed when both are empty.
        sections = [s for s in import_result.snapshots or []
                    if s.isin == asset.identifier or s.asset_name == asset.name]
        if not sections:
            return
        latest = max(sections, key=lambda s: s.date)
        closing_units = sum(s.closing_units for s in sections)

        previous = uow.cas_snapshots.get_latest_by_asset_id(asset.id)
        if previous is not None:
            if latest.date < previous.date:
                return      # an older statement says nothing about today
        # Set before create(): its flush saves the status together with the balance.
        asset.is_active = closing_units > 0
        if (previous is not None and latest.date == previous.date
                and abs(previous.closing_units - closing_units) < 0.0005):
            return          # same balance already on record

        uow.cas_snapshots.create(
            asset_id=asset.id,
            date=latest.date,
            closing_units=closing_units,
            nav_price_inr=round(latest.nav_price_inr * 100),
            market_value_inr=round(sum(s.market_value_inr for s in sections) * 100),
            total_cost_inr=round(sum(s.total_cost_inr for s in sections) * 100),
        )
        logger.info("CAS snapshot saved for asset id=%s: units=%.3f active=%s",
                    asset.id, closing_units, asset.is_active)
