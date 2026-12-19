"""Brought-forward losses and foreign holdings through the real services."""
from datetime import date

from app.models.asset import Asset, AssetClass, AssetType
from app.models.tax_loss_carryforward import LossType, TaxLossCarryForward
from app.models.transaction import Transaction, TransactionType
from tests.factories import ITR_IDENTITY, make_member


def _asset(db, m, kind, txns):
    a = Asset(member_id=m.id, name="ACME", identifier="INE002A01018", asset_type=kind,
              asset_class=AssetClass.EQUITY)
    db.add(a)
    db.flush()
    for i, (type_, day, units, rupees) in enumerate(txns):
        db.add(Transaction(txn_id=f"{a.id}-{i}", asset_id=a.id, type=type_,
                           date=date.fromisoformat(day), units=units, amount_inr=int(rupees * 100)))
    db.flush()
    return a


def _loss(db, m, fy, kind, amount, expires):
    db.add(TaxLossCarryForward(member_id=m.id, fy_label=fy, loss_type=kind, amount_inr=amount,
                               remaining_inr=amount, expires_fy_label=expires))
    db.flush()


def _assemble(client, m):
    r = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()
    client.put(f"/itr/returns/{r['id']}/input", json=ITR_IDENTITY)
    resp = client.post(f"/itr/returns/{r['id']}/assemble")
    assert resp.status_code == 200, resp.text
    return r["id"], resp.json()


B, S, V = TransactionType.BUY, TransactionType.SELL, TransactionType.VEST


def test_a_brought_forward_loss_reaches_the_return(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _asset(db, m, AssetType.STOCK_IN, [(B, "2022-01-01", 10, -100_000), (S, "2025-06-01", 10, 400_000)])
    _loss(db, m, "2022-23", LossType.LTCL, 250_000.0, "2030-31")
    _, d = _assemble(client, m)
    assert d["setoff"]["cf_ltcl_used"] == 250_000
    assert d["buckets"]["ltcg_112a"] == 50_000


def test_expired_and_later_losses_are_not_used(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _asset(db, m, AssetType.STOCK_IN, [(B, "2022-01-01", 10, -100_000), (S, "2025-06-01", 10, 400_000)])
    _loss(db, m, "2016-17", LossType.LTCL, 50_000.0, "2024-25")
    _loss(db, m, "2026-27", LossType.LTCL, 70_000.0, "2034-35")
    _, d = _assemble(client, m)
    assert d["buckets"]["ltcg_112a"] == 300_000
    assert d["carryforward"]["brought_forward"] == []


def test_tax_summary_keeps_long_term_gains_when_there_are_no_short_term_ones(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _asset(db, m, AssetType.STOCK_IN, [(B, "2022-01-01", 10, -100_000), (S, "2025-06-01", 10, 400_000)])
    s = client.get(f"/tax/summary?fy=2025-26&member_id={m.id}").json()
    assert s["ltcg"]["net_gain_after_setoff"] == 300_000


def test_sale_value_and_cost_flow_from_the_portfolio(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _asset(db, m, AssetType.STOCK_IN, [(B, "2025-04-10", 10, -100_000), (S, "2025-06-01", 10, 130_000)])
    rid, _ = _assemble(client, m)
    assert client.post(f"/itr/returns/{rid}/generate").status_code == 200
    doc = client.get(f"/itr/returns/{rid}/json").json()["ITR"]["ITR2"]
    row = doc["ScheduleCGFor23"]["ShortTermCapGainFor23"]["EquityMFonSTT"][0]["EquityMFonSTTDtls"]
    assert (row["FullConsideration"], row["DeductSec48"]["AquisitCost"]) == (130_000, 100_000)


def test_unsold_us_shares_stop_generation_until_schedule_fa_is_complete(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _asset(db, m, AssetType.STOCK_US, [(V, "2023-03-15", 10, -100_000)])
    rid, d = _assemble(client, m)
    assert d["form"] == "ITR2"
    assert d["foreign_holdings"][0]["units_closing"] == 10
    assert d["blockers"]
    blocked = client.post(f"/itr/returns/{rid}/generate")
    assert blocked.status_code == 422
    assert "Schedule FA" in blocked.json()["error"]["message"]

    client.put(f"/itr/returns/{rid}/input", json={"foreign": {"fa_asset_overrides": [
        {"asset": "ACME", "entity": "Acme Inc", "peak": 200_000, "closing": 180_000}]}})
    assert client.post(f"/itr/returns/{rid}/assemble").json()["blockers"] == []
    assert client.post(f"/itr/returns/{rid}/generate").status_code == 200
    doc = client.get(f"/itr/returns/{rid}/json").json()["ITR"]["ITR2"]
    assert doc["PartB_TTI"]["AssetOutIndiaFlag"] == "YES"
    row = doc["ScheduleFA"]["DtlsForeignEquityDebtInterest"][0]
    assert (row["CountryCodeExcludingIndia"], row["InitialValOfInvstmnt"]) == ("2", 100_000)


def test_form16_for_another_person_or_year_is_flagged(client, db, monkeypatch):
    from app.schemas.itr_models import Form16SummaryIn

    m = make_member(db, pan="ABCPE1234F")
    r = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()

    def upload(**kw):
        monkeypatch.setattr("app.engine.form16_parser.parse_form16_pdf",
                            lambda _b: Form16SummaryIn(**kw))
        return client.post(f"/itr/returns/{r['id']}/form16",
                           files={"file": ("f.pdf", b"%PDF", "application/pdf")}).json()["warnings"]

    ok = {"employee_pan": "ABCPE1234F", "period_from": "2025-04-01", "period_to": "2026-03-31"}
    assert upload(**ok) == []
    assert any("PAN" in w for w in upload(**{**ok, "employee_pan": "ZZZPZ9999Z"}))
    assert any("2025-26" in w for w in upload(
        **{**ok, "period_from": "2024-04-01", "period_to": "2025-03-31"}))
