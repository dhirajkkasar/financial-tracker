"""Exchanges use trade numbers again on other days, so a number alone does not tell a trade."""
import pytest

from app.models.transaction import Transaction
from tests.integration.test_import_batches import T1, offline, trades, upload  # noqa: F401  (offline is autouse)

AGAIN = ("BETA", "INE000B01011", "2024-05-06", "buy", 7, 50, "t1")      # the number of T1, on another day


@pytest.fixture
def stored_before(client, db):
    """T1 as it was stored when its ID was the trade number only."""
    upload(client, "zerodha", trades(T1))
    row = db.query(Transaction).one()
    row.txn_id = "zerodha_t1"
    db.commit()


def units(db):
    db.expire_all()
    return sorted(t.units for t in db.query(Transaction))


def test_two_trades_with_one_number_in_a_file_are_both_kept(client, db):
    assert upload(client, "zerodha", trades(T1, AGAIN))["inserted"] == 2
    assert units(db) == [7, 10]


def test_two_trades_with_one_number_in_two_files_are_both_kept(client, db):
    upload(client, "zerodha", trades(T1))
    assert upload(client, "zerodha", trades(AGAIN))["inserted"] == 1
    assert units(db) == [7, 10]


def test_importing_again_adds_nothing(client, db):
    upload(client, "zerodha", trades(T1, AGAIN))
    again = upload(client, "zerodha", trades(T1, AGAIN))
    assert (again["inserted"], again["skipped"]) == (0, 2)


def test_a_trade_stored_under_its_former_id_is_recognised(client, db, stored_before):
    again = upload(client, "zerodha", trades(T1))
    assert (again["inserted"], again["skipped"]) == (0, 1)
    assert units(db) == [10]


def test_a_former_id_does_not_hide_another_trade(client, db, stored_before):
    assert upload(client, "zerodha", trades(T1, AGAIN))["inserted"] == 1
    assert units(db) == [7, 10]


def test_a_former_id_does_not_hide_the_other_side(client, db, stored_before):
    sale = (*T1[:3], "sell", 4, 110, "t1")
    assert upload(client, "zerodha", trades(sale))["inserted"] == 1
