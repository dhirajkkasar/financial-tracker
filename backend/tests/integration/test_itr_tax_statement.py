"""Form 26AS and challan receipts fill in the tax already paid."""
from pathlib import Path

import pytest

from tests.factories import ITR_IDENTITY, make_member

FIX = Path(__file__).parent.parent / "fixtures"
AS26 = (FIX / "form26as_sample.txt").read_text()
CHALLAN = (FIX / "challan_receipt_sample.txt").read_text()


@pytest.fixture
def ret(client, db):
    m = make_member(db, pan="ABCPE1234F")
    return client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()["id"]


def _upload(client, rid, text, monkeypatch):
    monkeypatch.setattr("app.engine.tax_statement_parser.pdf_text", lambda _b: text)
    return client.post(f"/itr/returns/{rid}/tax-statement", files={"file": ("f.pdf", b"%PDF", "application/pdf")})


def _credits(inp):
    return {(t["tan"], t["section"]): (t["deductor_name"], t["gross_amount"], t["tds"]) for t in inp["tds_credits"]}


def test_26as_fills_every_credit_once(client, ret, monkeypatch):
    for _ in range(2):                                     # re-uploading changes nothing
        r = _upload(client, ret, AS26, monkeypatch)
        assert r.status_code == 200, r.text
        inp = r.json()["input"]
        assert _credits(inp) == {
            ("MUMT11111B", "194A"): ("TEST BANK LIMITED NORTHERN REGION 2", 160_000, 15_000),
            ("MUMT11111B", "193"): ("TEST BANK LIMITED NORTHERN REGION 2", 5_000, 500),
            ("MUMT24444F", "194"): ("TEST SHARES LIMITED", 340, 0),
            ("DELS11111C", "194A"): ("SECOND TEST BANK", 40_000, 0),      # 15G/15H: no tax, still income
        }
        assert [(t["collector_name"], t["amount"]) for t in inp["tcs_credits"]] == [("TEST TRAVELS LIMITED", 5_000)]
        assert inp["other_income"]["dividends"] == 340


def test_26as_flags_what_needs_attention(client, ret, monkeypatch):
    w = "\n".join(_upload(client, ret, AS26, monkeypatch).json()["warnings"])
    assert "1,000" in w and "not confirmed" in w            # status U: not claimable yet
    assert "ACME" in w and "Form 16" in w                   # salary TDS without a Form 16
    assert "dividends" in w

    client.put(f"/itr/returns/{ret}/input", json={"salary": [
        {"employer_tan": "BLRA00000Z", "gross_salary": 2_500_000, "tds": 400_000}]})
    assert "Form 16" not in "\n".join(_upload(client, ret, AS26, monkeypatch).json()["warnings"])
    client.put(f"/itr/returns/{ret}/input", json={"salary": [
        {"employer_tan": "BLRA00000Z", "gross_salary": 2_500_000, "tds": 399_000}]})
    assert "399,000" in "\n".join(_upload(client, ret, AS26, monkeypatch).json()["warnings"])


def test_typed_rows_and_dividends_survive_unless_26as_has_the_same_row(client, ret, monkeypatch):
    client.put(f"/itr/returns/{ret}/input", json={
        "other_income": {"dividends": 900},
        "tds_credits": [
            {"deductor_name": "Typed", "tan": "MUMT11111B", "section": "194a", "gross_amount": 1, "tds": 1},
            {"deductor_name": "Other", "tan": "PNEO00000A", "section": "194A", "gross_amount": 10, "tds": 1}]})
    inp = _upload(client, ret, AS26, monkeypatch).json()["input"]
    assert inp["other_income"]["dividends"] == 900
    assert _credits(inp)[("PNEO00000A", "194A")] == ("Other", 10, 1)
    assert _credits(inp)[("MUMT11111B", "194A")][2] == 15_000
    assert len(inp["tds_credits"]) == 5


def test_a_misread_statement_is_flagged(client, ret, monkeypatch):
    text = AS26.replace("165000.00 16500.00 15500.00", "999000.00 16500.00 15500.00")
    assert any("add up" in w for w in _upload(client, ret, text, monkeypatch).json()["warnings"])


def test_property_tds_is_flagged(client, ret, monkeypatch):
    text = AS26.replace("Gross Total Across Deductor(s)\nNo Transactions Present", "1 AB123 X ABCDE1234F 100.00")
    assert any("property" in w for w in _upload(client, ret, text, monkeypatch).json()["warnings"])


def test_challan_receipt_is_added_once(client, ret, monkeypatch):
    for _ in range(2):
        r = _upload(client, ret, CHALLAN, monkeypatch)
        assert r.status_code == 200, r.text
        assert r.json()["input"]["challans"] == [
            {"bsr_code": "0000001", "date": "2026-07-15", "serial": "00042", "amount": 12_340}]


@pytest.mark.parametrize("text, old, new, hint", [
    (AS26, "(PAN) ABCPE1234F", "(PAN) ZZZPZ9999Z", "PAN"),
    (AS26, "Financial Year 2025-26", "Financial Year 2024-25", "2025-26"),
    (CHALLAN, "PAN : ABCPE1234F", "PAN : ZZZPZ9999Z", "PAN"),
    (CHALLAN, "Financial Year : 2025-26", "Financial Year : 2024-25", "2025-26"),
    (CHALLAN, "(300)", "(400)", "advance or self-assessment"),
    (CHALLAN, "BSR code", "code", "Could not read"),
    ("hello", "x", "y", "Form 26AS"),
])
def test_the_wrong_document_is_refused(client, ret, monkeypatch, text, old, new, hint):
    r = _upload(client, ret, text.replace(old, new), monkeypatch)
    assert r.status_code == 422
    assert hint in r.json()["error"]["message"] and "ZZZPZ9999Z" not in r.text


def test_a_locked_or_unreadable_pdf_is_refused(client, ret):
    r = client.post(f"/itr/returns/{ret}/tax-statement", files={"file": ("f.pdf", b"nope", "application/pdf")})
    assert r.status_code == 422
    assert "password" in r.json()["error"]["message"]


def test_the_credits_reach_the_generated_file(client, ret, monkeypatch):
    client.put(f"/itr/returns/{ret}/input", json={**ITR_IDENTITY, "other_income": {"other_interest": 205_000}})
    _upload(client, ret, AS26, monkeypatch)
    _upload(client, ret, CHALLAN, monkeypatch)
    d = client.post(f"/itr/returns/{ret}/assemble").json()
    assert d["blockers"] == []
    g = client.post(f"/itr/returns/{ret}/generate")
    assert g.status_code == 200, g.text
    b = client.get(f"/itr/returns/{ret}/json").json()["ITR"]["ITR1"]
    assert b["TaxPaid"]["TaxesPaid"] == {"TDS": 15_500, "TCS": 5_000, "AdvanceTax": 0,
                                         "SelfAssessmentTax": 12_340, "TotalTaxesPaid": 32_840}
