"""The Annual Information Statement fills in income and exposes what is missing."""
from pathlib import Path

import pytest

from app.engine.tax_statement_parser import parse_ais
from app.models.asset import AssetType
from app.models.transaction import TransactionType as T
from tests.factories import make_member
from tests.integration.test_itr_losses_and_foreign_assets import _asset
from tests.integration.test_itr_tax_statement import AS26, _upload

AIS = (Path(__file__).parent.parent / "fixtures" / "ais_sample.txt").read_text()


@pytest.fixture
def member(db):
    return make_member(db, pan="ABCPE1234F")


@pytest.fixture
def ret(client, member):
    return client.post("/itr/returns", json={"member_id": member.id, "fy": "2025-26"}).json()["id"]


def _income(r):
    assert r.status_code == 200, r.text
    oi = r.json()["input"]["other_income"]
    return oi["savings_interest"], oi["term_deposit_interest_override"], oi["dividends"]


def test_income_reported_twice_is_counted_once():
    ais = parse_ais(AIS)
    assert (ais.pan, ais.fy_label) == ("ABCPE1234F", "2025-26")
    # Deposit interest: the bank's TDS and SFT reports overlap; the larger one is complete.
    assert (ais.savings_interest, ais.deposit_interest, ais.dividends) == (3_000, 160_500, 1_591)
    assert ais.sales == 50_000


def test_only_unsupported_items_are_raised():
    notes = "\n".join(parse_ais(AIS).warnings)
    assert "Rent received" in notes and "120,000" in notes
    assert not any(w in notes for w in ("Salary", "Purchase", "Dividend"))


def test_entries_that_do_not_add_up_are_flagged():
    assert any("SAMPLE PAINTS" in w for w in parse_ais(AIS.replace("1,206 Active", "1,106 Active")).warnings)


def test_filling_works_in_any_order_and_twice(client, ret, monkeypatch):
    _upload(client, ret, AS26, monkeypatch)                   # fills 340 of dividends
    for _ in range(2):
        assert _income(_upload(client, ret, AIS, monkeypatch)) == (3_000, 160_500, 1_591)
    assert _income(_upload(client, ret, AS26, monkeypatch)) == (3_000, 160_500, 1_591)


def test_typed_amounts_stay_and_a_shortfall_is_reported(client, ret, monkeypatch):
    client.put(f"/itr/returns/{ret}/input", json={"other_income": {"dividends": 900, "savings_interest": 4_000}})
    assert _income(_upload(client, ret, AIS, monkeypatch)) == (4_000, 160_500, 900)
    warnings = "\n".join(client.post(f"/itr/returns/{ret}/assemble").json()["warnings"])
    assert "AIS" in warnings and "Rs 691" in warnings          # 1,591 - 900
    assert "savings interest" not in warnings


def test_sales_are_compared_with_the_portfolio(client, db, member, ret, monkeypatch):
    missing = "\n".join(_upload(client, ret, AIS, monkeypatch).json()["warnings"])
    assert "Rs 50,000" in missing and "portfolio" in missing
    _asset(db, member, AssetType.MF, [(T.SIP, "2024-03-15", 500, -30_000), (T.REDEMPTION, "2026-03-25", 500, 50_000),
                                      (T.REDEMPTION, "2026-04-02", 0, 7)])
    assert "match" in "\n".join(_upload(client, ret, AIS, monkeypatch).json()["warnings"])


def test_someone_elses_statement_is_refused(client, ret, monkeypatch):
    r = _upload(client, ret, AIS.replace("ABCPE1234F", "ZZZPZ9999Z"), monkeypatch)
    assert r.status_code == 422 and "ZZZPZ" not in r.text


# ── the AIS is a starting point, not the truth ────────────────────────────────

def test_an_entry_listed_twice_is_questioned():
    twice = AIS.replace("1 26/05/2026 45 Active", "1 26/05/2026 603 Active").replace(
        "2 26/05/2026 1,206 Active", "2 26/05/2026 603 Active")
    assert any("SAMPLE PAINTS" in w and "twice" in w for w in parse_ais(twice).warnings)
    assert not any("twice" in w for w in parse_ais(AIS).warnings)


def test_the_upload_shows_its_working_and_asks_for_a_check(client, ret, monkeypatch):
    notes = "\n".join(_upload(client, ret, AIS, monkeypatch).json()["warnings"])
    assert "can repeat" in notes
    assert "SAMPLE PAINTS COMPANY LIMITED Rs 1,251" in notes and "TEST BANK LIMITED Rs 160,500" in notes


def test_dividends_are_compared_with_the_portfolio(client, db, member, ret, monkeypatch):
    _asset(db, member, AssetType.STOCK_IN, [(T.BUY, "2024-03-15", 5, -500), (T.DIVIDEND, "2025-07-01", 5, 2_000)])
    notes = "\n".join(_upload(client, ret, AIS, monkeypatch).json()["warnings"])
    assert "Rs 1,591" in notes and "Rs 2,000" in notes and "ACME Rs 2,000" in notes


def test_a_shortfall_allows_for_the_ais_being_wrong(client, ret, monkeypatch):
    client.put(f"/itr/returns/{ret}/input", json={"other_income": {"dividends": 900}})
    _upload(client, ret, AIS, monkeypatch)
    warnings = "\n".join(client.post(f"/itr/returns/{ret}/assemble").json()["warnings"])
    assert "feedback" in warnings
