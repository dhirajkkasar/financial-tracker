"""End-to-end: assemble -> generate -> validate -> download the ITR-2 JSON."""
from datetime import date

from app.engine.itr.schema_validation import ValidationIssue, ValidationReport
from app.models.asset import Asset, AssetClass, AssetType
from app.models.itr_return import ItrReturn
from app.models.transaction import Transaction, TransactionType
from tests.factories import ITR_IDENTITY, make_member


def _seed_short_term_equity(db, member_id: int):
    """Buy 2025-01-01, sell 2025-06-01 -> Rs 10,000 STCG u/s 111A -> ITR-2."""
    asset = Asset(
        member_id=member_id, name="Reliance", identifier="INE002A01018",
        asset_type=AssetType.STOCK_IN, asset_class=AssetClass.EQUITY,
    )
    db.add(asset)
    db.flush()
    db.add(Transaction(
        txn_id="buy-st", asset_id=asset.id, type=TransactionType.BUY,
        date=date(2025, 1, 1), units=100.0, price_per_unit=500.0, amount_inr=-5_000_000,
    ))
    db.add(Transaction(
        txn_id="sell-st", asset_id=asset.id, type=TransactionType.SELL,
        date=date(2025, 6, 1), units=100.0, price_per_unit=600.0, amount_inr=6_000_000,
    ))
    db.flush()


def _prepared(client, member_id: int):
    r = client.post(
        "/itr/returns", json={"member_id": member_id, "fy": "2025-26"}
    ).json()
    client.put(f"/itr/returns/{r['id']}/input", json=ITR_IDENTITY)
    return r


def _assembled(client, db):
    # A valid *individual* PAN (4th char "P") is required by the schema's
    # Verification/Declaration pattern.
    m = make_member(db, pan="ABCPE1234F", name="Test Taxpayer")
    _seed_short_term_equity(db, m.id)
    r = _prepared(client, m.id)
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200
    return r


def test_generate_validates_and_persists(client, db):
    r = _assembled(client, db)
    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "generated"
    assert body["form_type"] == "ITR2"
    assert body["schema_version"] == "V1.2"
    assert body["generated_at"]

    record = db.query(ItrReturn).filter(ItrReturn.id == r["id"]).first()
    assert record.output_json
    assert record.status == "generated"


def test_download_returns_the_generated_json(client, db):
    r = _assembled(client, db)
    client.post(f"/itr/returns/{r['id']}/generate")

    resp = client.get(f"/itr/returns/{r['id']}/json")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    assert "attachment" in resp.headers["content-disposition"]

    document = resp.json()
    assert document["ITR"]["ITR2"]["Form_ITR2"]["FormName"] == "ITR-2"


def test_validation_endpoint_reports_ok(client, db):
    r = _assembled(client, db)
    body = client.get(f"/itr/returns/{r['id']}/validation").json()
    assert body["ok"] is True
    assert body["form"] == "ITR-2"
    assert body["schema_version"] == "V1.2"
    assert body["issues"] == []


def test_generate_before_assemble_is_422(client, db):
    m = make_member(db, pan="ABCPE1234F")
    r = _prepared(client, m.id)
    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 422
    assert "assemble" in resp.json()["error"]["message"].lower()


def test_validation_failure_is_422_and_writes_nothing(client, db, monkeypatch):
    r = _assembled(client, db)

    def _failing(*_args, **_kwargs):
        return ValidationReport(issues=[ValidationIssue("PartB-TI.TotalIncome", "boom", "semantic")])

    monkeypatch.setattr("app.services.itr_json_service.validate_itr_json", _failing)
    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 422
    assert "PartB-TI.TotalIncome" in resp.json()["error"]["message"]

    record = db.query(ItrReturn).filter(ItrReturn.id == r["id"]).first()
    assert record.output_json is None
    assert record.status == "draft"


def test_generate_unknown_return_is_404(client):
    assert client.post("/itr/returns/99999/generate").status_code == 404


def test_download_before_generate_is_404(client, db):
    m = make_member(db, pan="ABCPE1234F")
    r = _prepared(client, m.id)
    assert client.get(f"/itr/returns/{r['id']}/json").status_code == 404


def test_foreign_asset_generates_a_schedule_fa(client, db):
    r = _assembled(client, db)
    client.put(f"/itr/returns/{r['id']}/input", json={"foreign": {"fa_asset_overrides": [{
        "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
        "initial": 100_000.0, "peak": 150_000.0, "closing": 140_000.0,
    }]}})
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200
    assert client.post(f"/itr/returns/{r['id']}/generate").status_code == 200

    document = client.get(f"/itr/returns/{r['id']}/json").json()["ITR"]["ITR2"]
    row = document["ScheduleFA"]["DtlsForeignEquityDebtInterest"][0]
    assert row["CountryCodeExcludingIndia"] == "2"
    assert row["ClosingBalance"] == 140_000
    assert document["PartB_TTI"]["AssetOutIndiaFlag"] == "YES"


def test_unsupported_foreign_country_is_422(client, db):
    r = _assembled(client, db)
    client.put(f"/itr/returns/{r['id']}/input", json={"foreign": {"fa_asset_overrides": [{
        "country": "ATLANTIS", "entity": "Acme Inc", "closing": 1.0,
    }]}})
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200

    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 422
    assert "ATLANTIS" in resp.json()["error"]["message"]


def test_foreign_dividends_generate_fsi_tr1_and_the_credit(client, db):
    r = _assembled(client, db)
    # Enough other income that the foreign dividends actually attract Indian tax
    # (with no tax charged on them there is nothing for the credit to relieve).
    client.put(f"/itr/returns/{r['id']}/input", json={
        "other_income": {"savings_interest": 1_200_000.0},
        "foreign": {
            "country": "UNITED STATES OF AMERICA", "tin": "123-45-6789",
            "dividends": 100_000.0, "tax_paid_abroad": 15_000.0,
            "fa_asset_overrides": [{"entity": "Acme Inc", "peak": 50_000.0, "closing": 40_000.0}],
        },
    })
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200
    assert client.post(f"/itr/returns/{r['id']}/generate").status_code == 200

    body = client.get(f"/itr/returns/{r['id']}/json").json()["ITR"]["ITR2"]
    # Foreign dividends are part of Schedule OS dividends *and* Schedule FSI.
    assert body["ScheduleOS"]["IncOthThanOwnRaceHorse"]["DividendGross"] == 100_000
    fsi_row = body["ScheduleFSI"]["ScheduleFSIDtls"][0]
    assert fsi_row["IncOthSrc"]["IncFrmOutsideInd"] == 100_000

    # The credit is one figure in three places: FSI, TR1 and Part B-TTI.
    credit = body["ScheduleTR1"]["TotalTaxReliefOutsideIndia"]
    assert credit == fsi_row["IncOthSrc"]["TaxReliefinInd"]
    assert credit == body["PartB_TTI"]["ComputationOfTaxLiability"]["TaxRelief"]["TotTaxRelief"]
    assert 0 < credit < 15_000        # capped by the Indian tax on the dividends


def test_foreign_amount_in_usd_without_a_rate_is_422(client, db, tmp_path, monkeypatch):
    import app.engine.itr.fx as fx

    empty = tmp_path / "sbi_ttbr.yaml"
    empty.write_text("rates: {}\n")
    monkeypatch.setattr(fx, "DEFAULT_FX_PATH", empty)

    r = _assembled(client, db)
    client.put(f"/itr/returns/{r['id']}/input", json={"foreign": {"fa_asset_overrides": [{
        "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
        "currency": "USD", "closing": 1_000.0,
    }]}})
    resp = client.post(f"/itr/returns/{r['id']}/assemble")
    assert resp.status_code == 422
    assert "TT Buy" in resp.json()["error"]["message"]


# ── ITR-1 (the plain-salary case) ─────────────────────────────────────────────

def test_a_salary_only_return_generates_a_valid_itr1(client, db):
    """The common case: a plain salary return must produce a fileable ITR-1."""
    m = make_member(db, pan="ABCPE1234F", name="Test Taxpayer")
    r = _prepared(client, m.id)
    client.put(f"/itr/returns/{r['id']}/input", json={
        "dob": "1985-04-12",
        "address": {"line1": "1 Test Road", "line2": "Indiranagar",
                    "city": "Bengaluru", "state_code": "29",
                    "mobile": "9876543210", "email": "a@b.co"},
        "salary": [{"employer_name": "Acme Ltd", "employer_tan": "BLRA00000Z", "gross_salary": 2_000_000.0,
                    "standard_deduction": 75_000.0, "tds": 250_000.0}],
        "other_income": {"savings_interest": 10_000.0},
    })

    draft = client.post(f"/itr/returns/{r['id']}/assemble").json()
    assert draft["form"] == "ITR1"
    assert draft["regime_comparison"]["better"] in {"new", "old"}

    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 200, resp.text
    assert resp.json()["form_type"] == "ITR1"
    assert resp.json()["schema_version"] == "V1.1"

    body = client.get(f"/itr/returns/{r['id']}/json").json()["ITR"]["ITR1"]
    assert body["Form_ITR1"]["FormName"] == "ITR-1"
    assert body["ITR1_IncomeDeductions"]["IncomeFromSal"] == 1_925_000
    assert body["Verification"]["Place"] == "Bengaluru"

    report = client.get(f"/itr/returns/{r['id']}/validation").json()
    assert report["ok"] is True
    assert report["form"] == "ITR-1"


# ── Chapter VI-A (old regime) ─────────────────────────────────────────────────

def test_old_regime_chapter_via_reaches_schedule_via(client, db):
    r = _assembled(client, db)          # the short-term gain routes this to ITR-2
    client.put(f"/itr/returns/{r['id']}/input", json={
        "regime": "old",
        "salary": [{"gross_salary": 2_000_000.0, "standard_deduction": 50_000.0,
                    "chapter_via": {"Section80C": 150_000.0, "Section80D": 25_000.0}}],
    })
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200
    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 200, resp.text

    body = client.get(f"/itr/returns/{r['id']}/json").json()["ITR"]["ITR2"]
    via = body["ScheduleVIA"]
    assert via["UsrDeductUndChapVIA"]["Section80C"] == 150_000
    assert via["UsrDeductUndChapVIA"]["Section80D"] == 25_000
    assert via["DeductUndChapVIA"]["TotalChapVIADeductions"] == 175_000

    ti = body["PartB-TI"]
    assert ti["DeductionsUnderScheduleVIA"] == 175_000
    assert ti["TotalIncome"] == ti["GrossTotalIncome"] - 175_000


def _status(client, return_id: int) -> str:
    return client.get(f"/itr/returns/{return_id}").json()["status"]


def test_a_file_made_before_an_edit_is_no_longer_ready(client, db):
    r = _assembled(client, db)
    client.post(f"/itr/returns/{r['id']}/generate")
    client.post(f"/itr/returns/{r['id']}/assemble")
    assert _status(client, r["id"]) == "generated"          # nothing changed
    client.put(f"/itr/returns/{r['id']}/input", json={"other_income": {"savings_interest": 5000}})
    assert _status(client, r["id"]) == "draft"


def test_a_file_made_before_the_holdings_changed_is_no_longer_ready(client, db):
    r = _assembled(client, db)
    client.post(f"/itr/returns/{r['id']}/generate")
    sale = db.query(Transaction).filter(Transaction.txn_id == "sell-st").one()
    sale.amount_inr = 7_000_000
    db.flush()
    client.post(f"/itr/returns/{r['id']}/assemble")
    assert _status(client, r["id"]) == "draft"


def test_an_impossible_amount_is_refused_with_its_name(client, db):
    m = make_member(db, pan="ABCPE1234F", name="Test Taxpayer")
    r = _prepared(client, m.id)
    resp = client.put(f"/itr/returns/{r['id']}/input", json={"tds_credits": [{"tds": -5}]})
    assert resp.status_code == 422
    assert "tds" in resp.json()["error"]["message"]
