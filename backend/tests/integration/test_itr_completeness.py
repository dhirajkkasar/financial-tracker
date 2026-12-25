"""Facts a return needs beyond income: assets and liabilities, dividend dates, employer, readiness."""
import json
from datetime import date

import pytest

from app.models.asset import AssetType
from app.models.fd_detail import CompoundingType, FDDetail, FDType
from app.models.transaction import TransactionType as T
from app.services.itr_json_service import ItrJsonService
from tests.factories import ITR_IDENTITY, make_member
from tests.integration.test_itr_filed_import import _filed, _import
from tests.integration.test_itr_losses_and_foreign_assets import _asset

FORM = {"employer_name": "Acme", "employer_tan": "BLRA00000Z", "gross_salary": 2_000_000.0, "perquisites": 100_000.0}


@pytest.fixture
def member(db):
    return make_member(db, pan="ABCPE1234F")


def _open(client, member, **inp):
    rid = client.post("/itr/returns", json={"member_id": member.id, "fy": "2025-26"}).json()["id"]
    r = client.put(f"/itr/returns/{rid}/input", json={**ITR_IDENTITY, **inp})
    assert r.status_code == 200, r.text
    return rid


def _draft(client, rid):
    r = client.post(f"/itr/returns/{rid}/assemble")
    assert r.status_code == 200, r.text
    return r.json()


def _body(client, rid):
    r = client.post(f"/itr/returns/{rid}/generate")
    assert r.status_code == 200, r.text
    return next(iter(client.get(f"/itr/returns/{rid}/json").json()["ITR"].values()))


# ── Schedule AL ───────────────────────────────────────────────────────────────

def _wealth(db, m):
    _asset(db, m, AssetType.STOCK_IN, [(T.BUY, "2023-01-01", 10, -1_000), (T.SELL, "2025-06-01", 4, 900),
                                       (T.BUY, "2026-04-02", 5, -9_999)])
    _asset(db, m, AssetType.GOLD, [(T.BUY, "2023-01-01", 1, -700)]).identifier = "Gold22k"
    _asset(db, m, AssetType.REAL_ESTATE, [(T.BUY, "2020-01-01", None, -50_000)])
    for start, end in ((date(2025, 1, 1), date(2027, 1, 1)), (date(2024, 1, 1), date(2025, 12, 1))):
        a = _asset(db, m, AssetType.FD, [])
        db.add(FDDetail(asset_id=a.id, bank="Test Bank", fd_type=FDType.FD, principal_amount=20_000_00,
                        interest_rate_pct=0, compounding=CompoundingType.SIMPLE, start_date=start, maturity_date=end))
    db.flush()


def test_a_high_income_return_needs_confirmed_assets_and_the_portfolio_supplies_them(client, db, member):
    _wealth(db, member)
    rid = _open(client, member, other_income={"other_interest": 12_000_000})
    d = _draft(client, rid)
    assert any("Schedule AL" in b for b in d["blockers"])
    found = d["portfolio_assets"]
    # At cost, as held on 31 March.
    assert (found["shares"], found["deposits"], found["jewellery"]) == (600, 20_000, 700)
    assert [p["amount"] for p in found["immovable"]] == [50_000]

    home = {**found["immovable"][0], "line1": "1", "area": "A", "city": "Pune", "state_code": "19", "pin": 411001}
    inp = client.get(f"/itr/returns/{rid}").json()["input"]
    inp["assets_liabilities"] = {**found, "immovable": [home], "liabilities": 5, "confirmed_fy": "2025-26"}
    client.put(f"/itr/returns/{rid}/input", json=inp)
    assert _draft(client, rid)["blockers"] == []
    al = _body(client, rid)["ScheduleAL"]
    assert al["MovableAsset"]["SharesAndSecurities"] == 600
    assert al["LiabilityInRelatAssets"] == 5
    assert al["ImmovableDetails"][0]["AddressAL"]["PinCode"] == 411001


def test_a_property_without_an_address_blocks(client, db, member):
    al = {"immovable": [{"description": "Flat", "amount": 5}], "confirmed_fy": "2025-26"}
    rid = _open(client, member, other_income={"other_interest": 12_000_000}, assets_liabilities=al)
    assert any("address" in b and "Flat" in b for b in _draft(client, rid)["blockers"])


def test_below_the_threshold_nothing_is_asked(client, db, member):
    rid = _open(client, member, other_income={"other_interest": 6_000_000})
    assert _draft(client, rid)["blockers"] == []
    assert "ScheduleAL" not in _body(client, rid)


# ── dividends by period ───────────────────────────────────────────────────────

def _dividends(db, m):
    _asset(db, m, AssetType.STOCK_IN, [
        (T.BUY, "2020-01-01", 10, -1_000), (T.DIVIDEND, "2025-06-15", 10, 100), (T.DIVIDEND, "2025-06-16", 10, 200),
        (T.DIVIDEND, "2025-12-15", 10, 300), (T.DIVIDEND, "2026-03-15", 10, 400), (T.DIVIDEND, "2026-03-31", 10, 500)])


@pytest.mark.parametrize("interest", [1_000, 6_000_000])     # ITR-1, ITR-2
def test_dividends_are_split_by_the_date_they_were_received(client, db, member, interest):
    _dividends(db, member)
    rid = _open(client, member, other_income={"other_interest": interest, "dividends": 1_500})
    _draft(client, rid)
    body = _body(client, rid)
    if "ScheduleOS" in body:
        got = body["ScheduleOS"]["DividendIncUs115BBDA"]["DateRange"]
    else:
        rows = {r["OthSrcNatureDesc"]: r for r in body["ITR1_IncomeDeductions"]["OthersInc"]["OthersIncDtlsOthSrc"]}
        assert sum(r["OthSrcOthAmount"] for r in rows.values()) == body["ITR1_IncomeDeductions"]["IncomeOthSrc"]
        got = rows["DIV"]["DividendInc"]["DateRange"]
    assert list(got.values()) == [100, 200, 300, 400, 500]


def test_a_small_rounding_gap_is_absorbed_but_a_real_one_is_asked_about(client, db, member):
    _dividends(db, member)
    rid = _open(client, member, other_income={"dividends": 1_504})
    d = _draft(client, rid)
    assert sum(d["dividend_periods"].values()) == 1_504
    rid = _open(client, member, other_income={"dividends": 4_000})
    d = _draft(client, rid)
    assert d["dividend_periods"] == {}
    assert any("when" in w and "dividends" in w for w in d["warnings"])
    typed = {"Upto15Of6": 4_000}
    rid = _open(client, member, other_income={"dividends": 4_000, "dividend_quarters": typed})
    assert _draft(client, rid)["dividend_periods"]["Upto15Of6"] == 4_000


def test_portfolio_dividends_left_out_of_the_return_are_flagged(client, db, member):
    _dividends(db, member)
    assert any("portfolio shows Rs 1,500 of dividends" in w for w in _draft(client, _open(client, member))["warnings"])


# ── RSU vests against the Form 16 ─────────────────────────────────────────────

@pytest.mark.parametrize("perquisites, flagged", [(80_000, False), (79_000, False), (100_000, True)])
def test_vests_are_compared_with_the_form16_perquisites(client, db, member, perquisites, flagged):
    a = _asset(db, member, AssetType.STOCK_US, [(T.VEST, "2025-05-15", 10, -80_000), (T.VEST, "2024-05-15", 9, -9)])
    from app.models.transaction import Transaction
    for t in db.query(Transaction).filter_by(asset_id=a.id):
        t.price_per_unit, t.forex_rate = 100.0, 80.0
    db.flush()
    d = _draft(client, _open(client, member, salary=[{**FORM, "perquisites": perquisites}]))
    hits = [w for w in d["warnings"] if "vest" in w]
    assert bool(hits) == flagged
    if flagged:
        assert "80,000" in hits[0] and "100,000" in hits[0]
    assert d["salary_taxable"] == 1_925_000          # the Form 16 stays the authority


# ── employer ──────────────────────────────────────────────────────────────────

def test_the_employers_address_is_filed_and_remembered(client, db, member):
    addr = {"employer_address": "2 Work Road", "employer_city": "Bengaluru", "employer_state_code": "15",
            "employer_pin": 560001}
    rid = _open(client, member, salary=[{**FORM, **addr}], other_income={"other_interest": 6_000_000})
    assert not any("Acme" in w and "address" in w for w in _draft(client, rid)["warnings"])
    row = _body(client, rid)["ScheduleS"]["Salaries"][0]
    assert row["AddressDetail"] == {"AddrDetail": "2 Work Road", "CityOrTownOrDistrict": "Bengaluru",
                                    "StateCode": "15", "PinCode": 560001}
    assert [x["OthAmount"] for x in row["Salarys"]["NatureOfPerquisites"]["OthersIncDtls"]] == [100_000]
    # Next year the same employer needs no typing.
    nxt = client.post("/itr/returns", json={"member_id": member.id, "fy": "2026-27"}).json()["id"]
    assert client.get(f"/itr/returns/{nxt}").json()["input"]["employers"][0]["pin"] == 560001
    client.put(f"/itr/returns/{nxt}/input", json={"salary": [FORM]})
    assert client.get(f"/itr/returns/{nxt}").json()["input"]["salary"][0]["employer_city"] == "Bengaluru"


def test_a_missing_employer_address_is_pointed_out(client, db, member):
    d = _draft(client, _open(client, member, salary=[FORM]))
    assert any("Acme" in w and "address" in w for w in d["warnings"])


def test_a_filed_return_brings_its_employer_and_assets(client, db, member):
    doc = _filed()
    body = doc["ITR"]["ITR2"]
    body["ScheduleS"] = {"Salaries": [{"NameOfEmployer": "Acme", "TANofEmployer": "BLRA00000Z", "AddressDetail": {
        "AddrDetail": "2 Work Road", "CityOrTownOrDistrict": "Bengaluru", "StateCode": "15", "PinCode": 560001}}]}
    body["ScheduleAL"] = {"MovableAsset": {"DepositsInBank": 5, "VehiclYachtsBoatsAircrafts": 7},
                          "LiabilityInRelatAssets": 9}
    r = _import(client, member, doc)
    assert r.status_code == 200, r.text
    assert any("does not fully match" in w for w in r.json()["warnings"])       # the stub schedules are incomplete
    nxt = client.post("/itr/returns", json={"member_id": member.id, "fy": "2026-27"}).json()["id"]
    inp = client.get(f"/itr/returns/{nxt}").json()["input"]
    assert inp["employers"][0]["city"] == "Bengaluru"
    al = inp["assets_liabilities"]
    assert (al["deposits"], al["vehicles"], al["liabilities"], al["confirmed_fy"]) == (5, 7, 9, "2025-26")


# ── readiness ─────────────────────────────────────────────────────────────────

def _ready(client, rid):
    r = client.get(f"/itr/returns/{rid}/readiness")
    assert r.status_code == 200, r.text
    return r.json()


def test_all_clear(client, db, member):
    _import(client, member, _filed(ay="2025"))
    ais = {"dividends": 0}
    r = _ready(client, _open(client, member, other_income={"savings_interest": 5}, ais=ais))
    assert (r["ready"], r["missing"]) == (True, [])


def test_everything_missing_is_listed_without_touching_the_return(client, db, member):
    _asset(db, member, AssetType.STOCK_US, [(T.VEST, "2025-05-15", 10, -80_000)])
    _asset(db, member, AssetType.MF, [(T.BUY, "2024-01-01", 10, -100), (T.REDEMPTION, "2025-05-01", 10, 200)])
    rid = client.post("/itr/returns", json={"member_id": member.id, "fy": "2025-26"}).json()["id"]
    r = _ready(client, rid)
    text = "\n".join(r["missing"])
    for part in ("Form 16", "bank account", "Schedule FA"):
        assert part in text
    assert "pre-filled" in r["suggestions"][0]       # recommended, never required
    assert r["ready"] is False
    assert len(r["sold"]) == 1
    assert client.get(f"/itr/returns/{rid}").json()["status"] == "draft"


def test_a_pan_without_a_job_is_not_asked_for_a_form16(client, db, member):
    assert "Form 16" not in "\n".join(_ready(client, _open(client, member))["missing"])


# ── files on disk ─────────────────────────────────────────────────────────────

def test_files_are_kept_in_the_archive_and_never_overwritten(tmp_path):
    from app.services.itr_archive import ItrArchive

    a = ItrArchive(tmp_path)
    for text in ("{1}", "{1}", "{2}"):
        a.save("ABCPE1234F", "2026-27", "filed", "ITR-2", text)
    folder = tmp_path / "ABCPE1234F" / "AY2026-27" / "filed"
    assert sorted(p.read_text() for p in folder.iterdir()) == ["{1}", "{2}"]
    assert ItrArchive(None).save("ABCPE1234F", "2026-27", "filed", "ITR-2", "x") is None
    with pytest.raises(ValueError):
        a.save("../x", "2026-27", "filed", "ITR-2", "x")


def test_generate_and_import_write_to_the_archive(client, db, member, tmp_path, monkeypatch):
    monkeypatch.setenv("ITR_ARCHIVE_DIR", str(tmp_path))
    _import(client, member, _filed(ay="2025"))
    rid = _open(client, member, other_income={"savings_interest": 5})
    _draft(client, rid)
    _body(client, rid)
    found = {p.parent.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.json")}
    assert found == {"ABCPE1234F/AY2025-26/filed", "ABCPE1234F/AY2026-27/generated"}


# ── Schedule AL from the Family page ──────────────────────────────────────────

def _family(client, member_id, category, label, **fields):
    r = client.post("/important-data", json={
        "category": category, "label": label, "member_id": member_id,
        "fields": {k.replace("_", " "): v for k, v in fields.items()}})
    assert r.status_code == 201, r.text


def test_schedule_al_takes_homes_loans_and_vehicles_from_the_family_page(client, db, member):
    _family(client, member.id, "PROPERTY", "Lake View", Cost="1 cr", Address="A-1, Baner, Pune 411045")
    _family(client, member.id, "LOAN", "Top-up", Balance_Owed="5 lakh", Balance_As_Of="31/03/2026")
    _family(client, member.id, "VEHICLE", "Car", Cost="6 lakh")
    _family(client, make_member(db, pan="ABCPF1234G").id, "VEHICLE", "Someone else's", Cost="9 lakh")
    found = _draft(client, _open(client, member, other_income={"other_interest": 12_000_000}))["portfolio_assets"]
    assert (found["liabilities"], found["vehicles"]) == (500_000, 600_000)
    assert [p["amount"] for p in found["immovable"]] == [10_000_000]
    assert "Car" in found["sources"]["vehicles"][0]


def test_a_gold_fund_is_a_security_not_jewellery(client, db, member):
    gold = _asset(db, member, AssetType.GOLD, [(T.BUY, "2023-01-01", 1, -700)])
    gold.identifier = "INF000K01AA1"
    db.flush()
    found = _draft(client, _open(client, member, other_income={"other_interest": 12_000_000}))["portfolio_assets"]
    assert (found["shares"], found["jewellery"]) == (700, 0)


def test_confirmed_figures_stand_and_a_difference_is_mentioned(client, db, member):
    _family(client, member.id, "VEHICLE", "Car", Cost="6 lakh")
    _family(client, member.id, "PROPERTY", "Lake View")
    al = {"vehicles": 100, "cash": 5, "savings": 0, "confirmed_fy": "2025-26"}
    rid = _open(client, member, other_income={"other_interest": 12_000_000}, assets_liabilities=al)
    warnings = " ".join(_draft(client, rid)["warnings"])
    assert "vehicles" in warnings and "600,000" in warnings
    assert "Lake View" in warnings and "no place for a No" not in warnings
    inp = client.get(f"/itr/returns/{rid}").json()["input"]
    inp["assets_liabilities"]["typed"] = ["vehicles"]                           # changed on purpose
    client.put(f"/itr/returns/{rid}/input", json=inp)
    assert "600,000" not in " ".join(_draft(client, rid)["warnings"])


def test_savings_balances_are_added_to_deposits_and_asked_for_each_year(client, db, member):
    al = {"deposits": 100, "savings": 50, "confirmed_fy": "2025-26"}
    rid = _open(client, member, other_income={"other_interest": 12_000_000}, assets_liabilities=al)
    assert not any("savings balance" in w for w in _draft(client, rid)["warnings"])
    assert _body(client, rid)["ScheduleAL"]["MovableAsset"]["DepositsInBank"] == 150
    client.put(f"/itr/returns/{rid}/input", json={"assets_liabilities": {**al, "savings": None}})
    assert any("savings balance" in w for w in _draft(client, rid)["warnings"])
