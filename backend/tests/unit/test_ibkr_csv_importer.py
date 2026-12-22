import csv
import io
from datetime import date

import pytest

from app.importers.ibkr_csv_importer import IBKRTradesImporter


RATES_JSON = '{"2026-04": 85.0, "2026-05": 86.0, "2026-08": 87.5}'

HEADER = ("ClientAccountID,CurrencyPrimary,FXRateToBase,AssetClass,SubCategory,"
          "Symbol,CUSIP,ISIN,TradeID,DateTime,TransactionType,Quantity,"
          "TradePrice,Proceeds,Taxes,FifoPnlRealized,IBCommission,IBCommissionCurrency,Buy/Sell")

ROW_BUY = ('U00000000,USD,1,STK,COMMON,AAPL,037833100,US0378331005,1000000001,'
           '"20260515;101500",ExchTrade,5,300,-1500,0,0,-0.35,USD,BUY')
ROW_BUY_FRAC = ('U00000000,USD,1,STK,COMMON,NVDA,67066G104,US67066G1040,1000000002,'
                '"20260410;101500",ExchTrade,0.5,200,-100,0,0,-1,USD,BUY')
ROW_SELL = ('U00000000,USD,1,STK,COMMON,AAPL,037833100,US0378331005,9999999999,'
            '"20260820;101500",ExchTrade,-5,320,1600,0,0,-0.35,USD,SELL')
ROW_ETF = ('U00000000,USD,1,STK,ETF,VOO,922908363,US9229083632,1000000003,'
           '"20260515;113000",ExchTrade,5,680,-3400,0,0,-0.36,USD,BUY')


def _csv(*rows: str) -> bytes:
    return ("\n".join([HEADER, *rows]) + "\n").encode()


class TestIBKRParse:
    def test_buy_fields(self):
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(_csv(ROW_BUY))
        assert result.errors == []
        txn = result.transactions[0]
        assert txn.asset_name == "AAPL"
        assert txn.asset_identifier == "AAPL"
        assert txn.asset_type == "STOCK_US"
        assert txn.txn_type == "BUY"
        assert txn.date == date(2026, 5, 15)
        assert txn.units == pytest.approx(5.0)
        assert txn.price_per_unit == pytest.approx(300.0)
        assert txn.forex_rate == pytest.approx(86.0)
        # (|1500| + 0.35) * 86
        assert txn.amount_inr == pytest.approx(-(1500 + 0.35) * 86.0, rel=1e-6)
        assert txn.txn_id == "ibkr_1000000001"

    def test_sell_is_inflow(self):
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(_csv(ROW_SELL))
        txn = result.transactions[0]
        assert txn.txn_type == "SELL"
        assert txn.units == pytest.approx(5.0)
        assert txn.amount_inr == pytest.approx((1600 - 0.35) * 87.5, rel=1e-6)

    def test_fractional_and_etf_map_to_stock_us(self):
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(_csv(ROW_BUY_FRAC, ROW_ETF))
        assert [t.asset_type for t in result.transactions] == ["STOCK_US", "STOCK_US"]
        assert result.transactions[0].units == pytest.approx(0.5)
        assert result.transactions[1].asset_name == "VOO"

    def test_txn_id_stable_native_tradeid(self):
        imp = IBKRTradesImporter(user_inputs=RATES_JSON)
        assert imp.parse(_csv(ROW_BUY)).transactions[0].txn_id == "ibkr_1000000001"

    def test_extract_required_months(self):
        months = IBKRTradesImporter.extract_required_month_years(_csv(ROW_BUY, ROW_BUY_FRAC, ROW_SELL))
        assert months == ["2026-04", "2026-05", "2026-08"]

    def test_missing_rate_is_row_error(self):
        result = IBKRTradesImporter(user_inputs='{"2026-05": 86.0}').parse(_csv(ROW_BUY, ROW_BUY_FRAC))
        assert len(result.transactions) == 1
        assert any("2026-04" in e for e in result.errors)

    def test_non_us_currency_rejected(self):
        row = ROW_BUY.replace(",USD,1,", ",EUR,1,", 1)
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(_csv(row))
        assert result.transactions == []
        assert any("currency" in e.lower() for e in result.errors)

    def test_non_trade_rows_skipped_with_warning(self):
        div = ROW_BUY.replace("ExchTrade", "Dividends").replace("1000000001", "111")
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(_csv(div))
        assert result.transactions == []
        assert any("skip" in w.lower() for w in result.warnings)


class TestIBKRValidate:
    def test_validate_blocks_without_rates(self):
        result = IBKRTradesImporter().parse(_csv(ROW_BUY))
        vr = IBKRTradesImporter().validate(result)
        assert vr.is_valid is False
        assert "2026-05" in vr.errors[0]

    def test_validate_passes_with_complete_rates(self):
        result = IBKRTradesImporter().parse(_csv(ROW_BUY))
        vr = IBKRTradesImporter(user_inputs='{"2026-05": 86.0}').validate(result)
        assert vr.is_valid is True


class TestFlexQueryColumns:
    """A Flex query set up without a column must say which, not skip every row."""

    @staticmethod
    def _without(column):
        names = HEADER.split(",")
        i = names.index(column)
        cut = lambda line: ",".join(f'"{c}"' if ";" in c else c  # noqa: E731
                                    for j, c in enumerate(next(csv.reader([line]))) if j != i)
        return (cut(HEADER) + "\n" + cut(ROW_BUY) + "\n").encode()

    def test_missing_needed_column_is_one_clear_error(self):
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(self._without("TransactionType"))
        assert result.transactions == [] and result.warnings == []
        assert result.errors == ["The Flex query has no TransactionType column. Add it to the Trades section of the query."]

    def test_missing_trade_id_is_a_warning(self):
        result = IBKRTradesImporter(user_inputs=RATES_JSON).parse(self._without("TradeID"))
        assert len(result.transactions) == 1
        assert result.warnings == ["The Flex query has no TradeID column, so trades are told apart less reliably. "
                                   "Add it to the Trades section of the query."]
