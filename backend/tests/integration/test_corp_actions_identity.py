"""A corporate action belongs to a holding, not to its ISIN: ISINs change, and two members can hold one share."""
from datetime import date

import pytest

from app.models.asset import Asset, AssetClass, AssetType
from app.models.transaction import Transaction, TransactionType
from app.services.corp_actions_service import CorpActionsService
from tests.factories import make_member

ACTIONS = [{"exDate": "01-JUN-2021", "subject": "Bonus 1:1"},
           {"exDate": "01-APR-2022", "subject": "Sub-Division / Split From Rs 10/- To Rs 2/-"},
           {"exDate": "01-AUG-2022", "subject": "Dividend - Rs 3 Per Share"}]


def hold(db, member, units=10.0):
    a = Asset(name="ACME", identifier="INE000A01010", asset_type=AssetType.STOCK_IN, asset_class=AssetClass.EQUITY,
              currency="INR", is_active=True, member_id=member.id)
    db.add(a); db.flush()
    db.add(Transaction(txn_id=f"buy_{member.id}", asset_id=a.id, type=TransactionType.BUY, date=date(2020, 1, 1), units=units,
                       price_per_unit=100.0, amount_inr=-100000, charges_inr=0))
    db.commit()
    return a


def fetch(db, asset):
    svc = CorpActionsService(db)
    svc.fetcher.fetch = lambda *a: ACTIONS
    svc.process_asset(asset)
    db.commit()
    return sorted((str(t.date), t.type.value, t.units, t.amount_inr) for t in db.query(Transaction).filter_by(asset_id=asset.id))


@pytest.fixture
def asha(db):
    return make_member(db)


def test_corrected_isin_does_not_apply_anything_twice(db, asha):
    asset = hold(db, asha)
    before = fetch(db, asset)
    assert ("2022-08-01", "DIVIDEND", 100.0, 30000) in before
    asset.identifier = "INE000A01028"
    db.commit()
    assert fetch(db, asset) == before


def test_two_members_with_the_same_share_each_get_theirs(db, asha):
    mine, theirs = hold(db, asha), hold(db, make_member(db, pan="PQRSX6789Z", name="Ravi"), units=4.0)
    before = fetch(db, mine)
    got = fetch(db, theirs)
    assert ("2022-08-01", "DIVIDEND", 40.0, 12000) in got and len(got) == 4
    assert fetch(db, mine) == before and fetch(db, theirs) == got
