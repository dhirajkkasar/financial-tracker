"""HUF returns, and PANs whose only income is from investments (no Form 16)."""
from app.engine.itr.builders import get_builder
from app.engine.itr.identity import missing_facts
from app.engine.itr.schema_validation import validate_itr_json
from app.engine.itr.tax_compute import IncomeBuckets, compute_return_tax
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import assemble_draft

KARTA = {"name": "Test Karta", "pan": "ABCPE1234F", "father_name": "Test Father"}


def _draft(pan, interest=800_000.0, **kw):
    inp = ReturnInput(member_id=1, fy_label="2025-26", ay_label="2026-27", pan=pan, name="Test", **kw)
    summary = {"stcg": {"assets": []}, "ltcg": {"assets": []},
               "interest": {"assets": [{"interest": interest}]}}
    return assemble_draft(inp, summary), inp


def test_an_individual_with_only_fd_interest_files_itr1_with_no_tax():
    d, inp = _draft("ABCPE1234F")
    assert d.form == "ITR1"
    assert d.tax["total_tax_inr"] == 0          # within the 87A limit
    assert validate_itr_json(get_builder("ITR-1", "2026-27").build(d, inp), "2026-27", "ITR-1").ok


def test_an_huf_files_itr2_and_gets_no_87a_rebate():
    d, _ = _draft("ABCHE1234F", verification=KARTA)
    assert d.form == "ITR2"
    assert any("HUF" in r for r in d.form_reasons)
    assert d.tax["rebate_87a_inr"] == 0
    assert d.tax["total_tax_inr"] == 20_800     # 5% of the 4-8L slab + cess
    assert d.regime_comparison["old"]["rebate_87a_inr"] == 0


def test_the_karta_signs_an_huf_return():
    d, inp = _draft("ABCHE1234F", verification=KARTA)
    assert d.blockers == []
    doc = get_builder("ITR-2", "2026-27").build(d, inp)
    body = doc["ITR"]["ITR2"]
    assert body["PartA_GEN1"]["PersonalInfo"]["Status"] == "H"
    assert body["PartA_GEN1"]["PersonalInfo"]["PAN"] == "ABCHE1234F"
    v = body["Verification"]
    assert (v["Capacity"], v["Declaration"]["AssesseeVerName"], v["Declaration"]["AssesseeVerPAN"]) == (
        "K", "Test Karta", "ABCPE1234F")
    assert validate_itr_json(doc, "2026-27").ok


def test_an_huf_return_without_karta_details_is_blocked():
    _, inp = _draft("ABCHE1234F")
    assert any("own PAN of the Karta" in m for m in missing_facts(inp))


def test_an_huf_still_uses_its_unused_basic_exemption():
    t = compute_return_tax(IncomeBuckets(stcg_111a=300_000), "2025-26", individual=False)
    assert t.total_tax_inr == 0
