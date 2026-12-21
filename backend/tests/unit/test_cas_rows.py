"""How each kind of CAS row is read. The statement's own signs and running balance are the truth."""
import pytest

from app.importers.cas_importer import CASImporter
from tests.cas_text import fund, statement


def parse(*funds):
    return CASImporter().parse_text(statement(*funds))


def rows(result):
    return [(t.txn_type, t.units, t.amount_inr) for t in result.transactions]


BUY = "12-Jun-2018 Purchase 25,000.00 1,000.000 25.0000 1,000.000"


@pytest.mark.parametrize("line, expected", [
    ("12-Feb-2021 Payment - Units Extinguished (15,000.00) (500.000) 30.0000 500.000", ("REDEMPTION", 500.0, 15000.0)),
    ("15-Apr-2021 Lateral Shift Out (To LF F.No:49)(To BETA (15,000.00) (500.000) 30.0000 500.000", ("SWITCH_OUT", 500.0, 15000.0)),
    ("31-Dec-2018 Purchase-Reversed 0/ (12,500.00) (500.000) 25.0000 500.000", ("REDEMPTION", 500.0, 12500.0)),
    ("15-Apr-2021 Lateral Shift In (From ST F.No:49) 15,000.00 500.000 30.0000 1,500.000", ("SWITCH_IN", 500.0, -15000.0)),
    ("16-Apr-2021 Redemption - Rejection Reversal 15,000.00 500.000 30.0000 1,500.000", ("BUY", 500.0, -15000.0)),
])
def test_direction_follows_the_units_sign(line, expected):
    closing = line.split()[-1]
    result = parse(fund([BUY, line], closing=closing))
    assert rows(result)[1] == expected
    assert result.warnings == []


def test_payout_without_units_is_money_received():
    result = parse(fund([BUY, "30-Dec-2019 Redemption Directly credited to your Bank account (DCB) (210.40) 1,000.000"],
                        closing="1,000.000"))
    assert rows(result)[1] == ("REDEMPTION", 0.0, 210.40)


SEGREGATED = ("XY911-Alpha Ultra Short Fund-Segregated Portfolio1 (8.25% Bond) (Demat) - ISIN: Registrar : CAMS\n"
              "INF000A01VK0(Advisor: INZ000031633)")


def test_segregated_units_cost_nothing_because_the_main_fund_holds_the_cost():
    created = parse(fund(["24-Jan-2020 Creation of units - Segregated Portfolio 1,200.000 1,200.000",
                          "17-Jul-2020 Payment - Units Extinguished (1,800.00) (1,200.000) 1.5000 0.000"],
                         scheme=SEGREGATED))
    assert rows(created) == [("BONUS", 1200.0, 0.0), ("REDEMPTION", 1200.0, 1800.0)]
    notional = parse(fund(["11-Jun-2018 Purchase 50,000.00 20.000 2,500.0000 20.000"], scheme=SEGREGATED, closing="20.000"))
    assert rows(notional) == [("BONUS", 20.0, 0.0)]


def test_reinvested_dividend_is_a_purchase_paid_for_by_the_fund():
    result = parse(fund([BUY, "25-Jul-2026 IDCW Reinvestment @ Rs.2.08 per unit 2,080.00 80.000 26.0000 1,080.000"],
                        closing="1,080.000"))
    assert rows(result)[1:] == [("BUY", 80.0, -2080.0), ("DIVIDEND", None, 2080.0)]


@pytest.mark.parametrize("scheme, isin, name", [
    (SEGREGATED, "INF000A01VK0", "Alpha Ultra Short Fund-Segregated Portfolio1 (8.25% Bond)"),
    ("RMF01AGG-GAMMA FUND - SEGREGATED PORTFOLIO 1 - DIRECT (Non Demat) - ISIN: INF204KB10H Registrar :\n2 KFINTECH",
     "INF204KB10H2", "GAMMA FUND - SEGREGATED PORTFOLIO 1 - DIRECT"),
    ("B151GZ-Delta Money Market Fund - Growth-Direct Plan (Non Registrar : CAMS\n-Demat) - ISIN: INF209K01UU3(Advisor: DIRECT)",
     "INF209K01UU3", "Delta Money Market Fund - Growth-Direct Plan"),
    ("B92-Delta Large Cap Fund -Growth-Regular Plan (Non-Demat) - Registrar : CAMS\nISIN: INF209K01BR9(Advisor: ARN-0155)",
     "INF209K01BR9", "Delta Large Cap Fund -Growth-Regular Plan"),
])
def test_scheme_name_and_isin_survive_line_wrapping(scheme, isin, name):
    result = parse(fund(["11-Jun-2018 Purchase 50,000.00 20.000 2,500.0000 20.000"], scheme=scheme, closing="20.000"))
    txn = result.transactions[0]
    assert (txn.isin, txn.asset_name) == (isin, name)
    assert result.snapshots[0].isin == isin


def test_txn_id_ignores_wording_name_and_isin_changes():
    a = parse(fund(["10-Jun-2024 Purchase 1,000.00 100.000 10.0000 100.000"], closing="100.000"))
    b = parse(fund(["10-Jun-2024 Purchase - via MFUTILITY 1,000.00 100.000 10.0000 100.000"], closing="100.000",
                   folio="1234567/0",
                   scheme="ABCDG-Renamed Fund - Direct Plan (Non-Demat) - ISIN: INF000A01029(Advisor: DIRECT) Registrar : CAMS"))
    assert a.transactions[0].txn_id == b.transactions[0].txn_id


def test_two_identical_purchases_on_one_day_are_two_transactions():
    r = parse(fund(["10-Jun-2024 Purchase 1,000.00 100.000 10.0000 100.000",
                    "10-Jun-2024 Purchase 1,000.00 100.000 10.0000 200.000"], closing="200.000"))
    assert len({t.txn_id for t in r.transactions}) == 2


def test_warns_when_rows_do_not_add_up_to_the_closing_balance():
    r = parse(fund([BUY, "13-Jun-2018 Mystery event 77.000 1,077.000 9.99"], closing="1,077.000"))
    assert any("Alpha Growth Fund" in w and "closing balance" in w for w in r.warnings)


def test_face_value_change_carries_the_unit_ratio_once():
    r = parse(fund([
        "08-Jun-2026 Purchase 40,000.00 100.000 400.0000 100.000",
        "19-Jun-2026 Switch Out Face value changed from Rs.1000.00 to Rs.100.00(To A (5,000.00) (100.000) 50.0000 0.000",
        "20-Jun-2026 Switch In Face value changed from Rs.1000.00 to Rs.100.00(From A 5,000.00 1,000.000 5.0000 1,000.000",
    ], closing="1,000.000"))
    assert [(t.txn_type, t.units, t.amount_inr, t.split_ratio) for t in r.transactions] == [
        ("BUY", 100.0, -40000.0, None), ("SPLIT", None, 0, None), ("SPLIT", None, 0, 10.0)]
    assert r.warnings == []


@pytest.mark.parametrize("problem, message", [
    ("File is encrypted", "password-protected"), ("not a PDF", "Failed to parse CAS PDF")])
def test_unreadable_pdf_is_reported_not_raised(monkeypatch, problem, message):
    def fail(_):
        raise RuntimeError(problem)
    monkeypatch.setattr("app.importers.cas_importer.pdfplumber.open", fail)
    result = CASImporter().parse(b"x")
    assert result.transactions == [] and message in result.errors[0]
