from datetime import date

import pytest

from app.importers.contract_note_importer import ZerodhaContractNoteImporter
from tests.contract_notes import note, trade

ACME, BETA, GOLD = "INE000A01011", "INE000B01011", "INF000G01011"
BUY = trade("2001", "ACME", ACME, "B", 10, 100.5)
SALE = trade("2002", "BETA", BETA, "S", 4, 250)


def read(*trades, **kw):
    return ZerodhaContractNoteImporter().parse(note(*trades, **kw))


def test_every_trade_is_read_with_the_tradebooks_ids():
    result = read(BUY, SALE, trade("2003", "GOLDBEES", GOLD, "B", 5, 101.2))
    assert result.errors == [] and result.warnings == [] and result.source == "zerodha"
    buy, sale, gold = result.transactions
    assert (buy.asset_name, buy.isin, buy.asset_identifier, buy.asset_type, buy.txn_type) == ("ACME", ACME, ACME, "STOCK_IN", "BUY")
    assert (buy.date, buy.units, buy.price_per_unit, buy.amount_inr) == (date(2026, 12, 22), 10, 100.5, -1005)
    assert (buy.txn_id, buy.former_txn_id) == ("zerodha_v2_2001_20261222_BUY", "zerodha_2001")
    assert (sale.txn_type, sale.units, sale.amount_inr) == ("SELL", 4, 1000)
    assert gold.asset_type == "GOLD"


def test_trades_go_on_over_pages():
    trades = [trade(str(3000 + i), "ACME", ACME, "B", 1, 100 + i) for i in range(5)]
    result = read(*trades, per_page=2)
    assert len(result.transactions) == 5 and result.warnings == []


def test_a_symbol_may_hold_a_dash():
    [t] = read(trade("1", "BAJAJ-AUTO", ACME, "B", 1, 9000)).transactions
    assert t.asset_name == "BAJAJ-AUTO"


@pytest.mark.parametrize("trades, kw, said", [
    ([BUY], {"summary_of": [BUY, SALE]}, "do not add up"),                                      # a trade was not read
    ([BUY], {"summary_of": [{**BUY, "price": 99}]}, "do not add up"),
    ([BUY], {"summary_of": []}, "do not add up"),
    ([BUY, trade("9", "NIFTY26DECFUT", "", "B", 50, 24000)], {}, "not a trade in shares"),
    ([BUY, trade("9", "ACME", ACME, "S", 10, 101)], {}, "bought and sold on the same day"),
    ([{**BUY, "brokerage": 20}], {}, "brokerage"),
    ([{**BUY, "remarks": "MTF"}], {}, "remark"),
])
def test_what_is_not_certain_makes_it_wait(trades, kw, said):
    result = read(*trades, **kw)
    assert result.errors == [] and any(said in w for w in result.warnings), result.warnings


def test_another_pdf_is_an_error():
    assert ZerodhaContractNoteImporter().parse(b"not a pdf").errors
    assert read().errors
