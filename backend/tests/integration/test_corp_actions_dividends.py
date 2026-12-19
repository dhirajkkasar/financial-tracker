"""Dividends must use the shares actually held, and wrong rows must heal on a re-run."""
from datetime import date

import pytest

from app.models.asset import AssetType
from app.models.transaction import Transaction, TransactionType as T
from app.services.corp_actions_service import CorpActionsService, parse_corp_action_subject
from tests.factories import make_member
from tests.integration.test_itr_losses_and_foreign_assets import _asset


def _run(db, *actions):
    asset = db.query(Transaction).filter_by(type=T.BUY).first().asset_id
    svc = CorpActionsService(db)
    svc.fetcher.fetch = lambda *_: [{"exDate": d, "subject": s} for d, s in actions]
    return svc.process_asset_by_id(asset)


def _dividends(db):
    rows = db.query(Transaction).filter_by(type=T.DIVIDEND).order_by(Transaction.date)
    return [(r.units, r.amount_inr / 100) for r in rows]


@pytest.fixture
def ten(db):
    _asset(db, make_member(db, pan="ABCPE1234F"), AssetType.STOCK_IN, [(T.BUY, "2020-01-01", 10, -1_000)])


@pytest.mark.parametrize("order", [1, -1])
def test_bonus_shares_earn_later_dividends_in_any_feed_order(db, ten, order):
    actions = [("01-Mar-2021", "Dividend - Rs 2 Per Share"), ("01-Jun-2021", "Bonus 1:1"),
               ("01-Sep-2021", "Dividend - Rs 3 Per Share")]
    _run(db, *actions[::order])
    assert _dividends(db) == [(10, 20), (20, 60)]


def test_special_dividend_in_the_same_notice_is_added():
    assert parse_corp_action_subject("Interim Dividend Rs 11 Per Share/ Special Dividend Rs 46 Per Share") == {
        "kind": "DIVIDEND", "per_share_inr": 57}


def test_a_wrong_dividend_is_corrected_once(db, ten):
    act = ("01-Mar-2021", "Dividend - Rs 2 Per Share")
    _run(db, act)
    row = db.query(Transaction).filter_by(type=T.DIVIDEND).one()
    row.units, row.amount_inr = 5, 1_000
    db.flush()
    assert _run(db, act)["dividend_updated"] == 1
    assert _dividends(db) == [(10, 20)]
    again = _run(db, act)
    assert (again["dividend_updated"], again["dividend_skipped"]) == (0, 1)


def test_dividends_before_a_split_keep_the_old_share_count(db, ten):
    actions = [("01-Mar-2021", "Dividend - Rs 10 Per Share"),
               ("01-Jun-2021", "Split From Rs 10/- To Rs 2/-"),
               ("01-Sep-2021", "Dividend - Rs 2 Per Share")]
    for _ in range(2):
        _run(db, *actions)
        assert _dividends(db) == [(10, 100), (50, 100)]


def test_shares_bought_on_the_ex_date_do_not_earn_it(db):
    _asset(db, make_member(db, pan="ABCPE1234F"), AssetType.STOCK_IN,
           [(T.BUY, "2020-01-01", 10, -1_000), (T.BUY, "2021-03-01", 5, -500)])
    _run(db, ("01-Mar-2021", "Dividend - Rs 2 Per Share"))
    assert _dividends(db) == [(10, 20)]


def test_shares_sold_on_the_ex_date_still_earn_it(db):
    _asset(db, make_member(db, pan="ABCPE1234F"), AssetType.STOCK_IN,
           [(T.BUY, "2020-01-01", 10, -1_000), (T.SELL, "2021-03-01", 10, 1_500)])
    _run(db, ("01-Mar-2021", "Dividend - Rs 2 Per Share"))
    assert _dividends(db) == [(10, 20)]


def test_what_is_found_is_saved(db, ten, monkeypatch):
    saved = []
    monkeypatch.setattr(db, "commit", lambda: saved.append(1))
    _run(db, ("01-Mar-2021", "Dividend - Rs 2 Per Share"))
    assert saved


def test_two_dividends_on_one_day_are_added(db, ten):
    actions = [("14-Aug-2023", "Dividend - Rs 12 Per Share"), ("14-Aug-2023", "Interim Dividend - Rs 8 Per Share"),
               ("14-Aug-2023", "Interim Dividend - Rs 8 Per Share")]       # the last is a repeated notice
    _run(db, *actions)
    assert _dividends(db) == [(10, 200)]
    assert _run(db, *actions)["dividend_updated"] == 0


def test_a_bonus_already_recorded_under_a_nearby_date_is_not_added_again(db):
    _asset(db, make_member(db, pan="ABCPE1234F"), AssetType.STOCK_IN,
           [(T.BUY, "2018-01-15", 1, -1_000), (T.BONUS, "2018-04-12", 1, 0)])
    result = _run(db, ("31-May-2018", "Bonus 1:1"), ("01-Sep-2018", "Dividend - Rs 5 Per Share"))
    assert (result["bonus_created"], result["bonus_skipped"]) == (0, 1)
    assert _dividends(db) == [(2, 10)]


def test_a_notice_with_a_bonus_and_a_dividend_applies_both(db, ten):
    result = _run(db, ("01-Mar-2021", "Bonus 1:1 /Dividend- Rs 29 Per Share"))
    assert result["bonus_created"] == 1
    assert _dividends(db) == [(10, 290)]


def test_shares_since_sold_still_get_the_dividends_earned_while_held(db):
    a = _asset(db, make_member(db, pan="ABCPE1234F"), AssetType.STOCK_IN,
               [(T.BUY, "2020-01-01", 10, -1_000), (T.SELL, "2022-01-01", 10, 2_000)])
    a.is_active = False
    db.flush()
    svc = CorpActionsService(db)
    svc.fetcher.fetch = lambda *_: [{"exDate": d, "subject": "Dividend - Rs 2 Per Share"}
                                    for d in ("01-Mar-2021", "01-Mar-2023")]
    svc.process_all_stocks()
    assert _dividends(db) == [(10, 20)]
