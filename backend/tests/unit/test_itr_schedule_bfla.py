"""Schedule BFLA — brought-forward loss set-off per head (hand cases)."""
from app.engine.itr.schedule_bfla import build_schedule_bfla


def _build(**kw):
    base = dict(
        cyl={"stcg_111a": 0.0, "stcg_slab": 0.0,
             "ltcg_112a": 0.0, "ltcg_other_12_5": 0.0},
        final={"stcg_111a": 0.0, "stcg_slab": 0.0,
               "ltcg_112a": 0.0, "ltcg_other_12_5": 0.0},
        setoff={"cf_stcl_used": 0.0, "cf_ltcl_used": 0.0},
        gross_total_income=0.0,
    )
    base.update(kw)
    return build_schedule_bfla(**base)


def test_brought_forward_stcl_offsets_stcg_111a():
    bfla = _build(
        cyl={"stcg_111a": 15_000.0, "stcg_slab": 0.0,
             "ltcg_112a": 0.0, "ltcg_other_12_5": 0.0},
        final={"stcg_111a": 10_000.0, "stcg_slab": 0.0,
               "ltcg_112a": 0.0, "ltcg_other_12_5": 0.0},
        setoff={"cf_stcl_used": 5_000.0, "cf_ltcl_used": 0.0},
    )
    head = bfla["STCG20Per"]["IncBFLA"]
    assert head["IncOfCurYrUndHeadFromCYLA"] == 15_000
    assert head["BFlossPrevYrUndSameHeadSetoff"] == 5_000
    assert head["IncOfCurYrAfterSetOffBFLosses"] == 10_000


def test_total_bfloss_setoff_is_the_cfl_tie_figure():
    bfla = _build(setoff={"cf_stcl_used": 5_000.0, "cf_ltcl_used": 3_000.0})
    assert bfla["TotalBFLossSetOff"]["TotBFLossSetoff"] == 8_000


def test_ltcg_head_combines_112a_and_other_gains():
    bfla = _build(
        cyl={"stcg_111a": 0.0, "stcg_slab": 0.0,
             "ltcg_112a": 50_000.0, "ltcg_other_12_5": 20_000.0},
        final={"stcg_111a": 0.0, "stcg_slab": 0.0,
               "ltcg_112a": 40_000.0, "ltcg_other_12_5": 20_000.0},
        setoff={"cf_stcl_used": 0.0, "cf_ltcl_used": 10_000.0},
    )
    head = bfla["LTCG12_5Per"]["IncBFLA"]
    assert head["IncOfCurYrUndHeadFromCYLA"] == 70_000
    assert head["BFlossPrevYrUndSameHeadSetoff"] == 10_000
    assert head["IncOfCurYrAfterSetOffBFLosses"] == 60_000


def test_salary_and_dtaa_heads_are_zeroed_but_present():
    bfla = _build()
    for head in ("Salary", "STCG30Per", "STCGDTAARate", "LTCGDTAARate"):
        assert head in bfla
    assert bfla["Salary"]["IncBFLA"]["IncOfCurYrUndHeadFromCYLA"] == 0


def test_income_after_bfla_is_the_gross_total_income():
    assert _build(gross_total_income=1_234_567.0)["IncomeOfCurrYrAftCYLABFLA"] == 1_234_567
