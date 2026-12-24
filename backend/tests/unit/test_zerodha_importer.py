import pytest
from pathlib import Path
from app.importers.zerodha_importer import ZerodhaImporter

FIXTURES = Path(__file__).parent.parent / "fixtures"


class TestZerodhaImporter:
    @pytest.fixture
    def importer(self):
        return ZerodhaImporter()

    @pytest.fixture
    def tradebook_bytes(self):
        return (FIXTURES / "tradebook-EQ-2023.csv").read_bytes()

    def test_parse_returns_correct_transaction_count(self, importer, tradebook_bytes):
        result = importer.parse(tradebook_bytes)
        assert len(result.errors) == 0
        assert len(result.transactions) == 5

    def test_parse_maps_buy_correctly(self, importer, tradebook_bytes):
        result = importer.parse(tradebook_bytes)
        # First row: TCS buy 2 @ 3000
        tcs = result.transactions[0]
        assert tcs.asset_name == "TCS"
        assert tcs.isin == "INE467B01029"
        assert tcs.txn_type == "BUY"
        assert tcs.units == 2.0
        assert tcs.price_per_unit == 3000.0
        assert tcs.amount_inr == -6000.0  # negative = outflow = 2*3000
        assert tcs.asset_type == "STOCK_IN"

    def test_parse_maps_sell_correctly(self, importer, tradebook_bytes):
        result = importer.parse(tradebook_bytes)
        # Row 4 (index 3): ADANIENT sell 2 @ 3100
        sells = [t for t in result.transactions if t.txn_type == "SELL"]
        assert len(sells) > 0
        adani = sells[0]
        assert adani.asset_name == "ADANIENT"
        assert adani.txn_type == "SELL"
        assert adani.amount_inr > 0  # positive = inflow

    def test_txn_id_is_trade_number_date_and_side(self, importer, tradebook_bytes):
        tcs = importer.parse(tradebook_bytes).transactions[0]
        assert tcs.txn_id == f"zerodha_v2_10000001_{tcs.date:%Y%m%d}_BUY"
        assert tcs.former_txn_id == "zerodha_10000001"      # rows stored before the date was part of it

    def test_without_a_trade_number_there_is_no_former_id(self, importer):
        csv = b"symbol,isin,trade_date,trade_type,quantity,price,trade_id\nACME,INE000A01011,2024-01-10,buy,1,10,\n"
        [t] = importer.parse(csv).transactions
        assert t.former_txn_id is None and not t.txn_id.startswith("zerodha_v2_")

    def test_txn_id_stable_across_reparses(self, importer, tradebook_bytes):
        result1 = importer.parse(tradebook_bytes)
        result2 = importer.parse(tradebook_bytes)
        ids1 = [t.txn_id for t in result1.transactions]
        ids2 = [t.txn_id for t in result2.transactions]
        assert ids1 == ids2

    def test_all_txn_ids_unique(self, importer, tradebook_bytes):
        result = importer.parse(tradebook_bytes)
        ids = [t.txn_id for t in result.transactions]
        assert len(ids) == len(set(ids))

    def test_source_is_zerodha(self, importer, tradebook_bytes):
        result = importer.parse(tradebook_bytes)
        assert result.source == "zerodha"
        assert all(t.source == "zerodha" for t in result.transactions)
