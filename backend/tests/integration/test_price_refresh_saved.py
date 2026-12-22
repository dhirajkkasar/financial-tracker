"""Refreshing one asset's price must save it, not only return it."""
from datetime import datetime

from app.models.asset import AssetClass, AssetType
from app.models.price_cache import PriceCache
from app.repositories.unit_of_work import UnitOfWork
from app.services.price_feed import PriceResult
from app.services.price_service import PriceService
from tests.factories import make_member


class _Fetcher:
    def fetch(self, asset):
        return PriceResult(price_inr=49.64, source="test")


def test_refreshing_one_asset_saves_its_price(db):
    member = make_member(db)
    with UnitOfWork(db) as uow:
        asset_id = uow.assets.create(name="Fund", identifier="X", asset_type=AssetType.MF, asset_class=AssetClass.EQUITY,
                                     currency="INR", is_active=True, member_id=member.id).id
    db.add(PriceCache(asset_id=asset_id, price_inr=4953, source="test", fetched_at=datetime(2026, 1, 1), is_stale=False))
    db.commit()

    PriceService(db, fetchers={AssetType.MF: _Fetcher()}).refresh_asset(asset_id)
    db.rollback()       # what closing the request's session does to anything not saved

    assert db.query(PriceCache).filter_by(asset_id=asset_id).one().price_inr == 4964
