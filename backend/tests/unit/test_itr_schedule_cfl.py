"""Schedule CFL — prior-AY block placement + summary arithmetic (hand cases)."""
import pytest

from app.engine.itr.schedule_cfl import BroughtForwardLoss, build_schedule_cfl


def _build(bf, **kw):
    base = dict(current_ay="2026-27", brought_forward=bf,
                setoff_stcl=0.0, setoff_ltcl=0.0, created_stcl=0.0, created_ltcl=0.0)
    base.update(kw)
    return build_schedule_cfl(**base)


def test_prev_year_stcl_lands_in_prev_year_block():
    cfl = _build([BroughtForwardLoss("STCL", "2025-26", 50_000, 50_000, "2025-07-31")],
                 setoff_stcl=20_000)
    blk = cfl["LossCFFromPrevYrToAY"]["CarryFwdLossDetail"]
    assert blk["TotalSTCGPTILossCF"] == 50_000
    assert blk["DateOfFiling"] == "2025-07-31"
    assert cfl["TotalOfBFLossesEarlierYrs"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 50_000
    assert cfl["AdjTotBFLossInBFLA"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 20_000
    assert cfl["TotalLossCFSummary"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 30_000


def test_third_year_ago_uses_the_third_block():
    cfl = _build([BroughtForwardLoss("LTCL", "2023-24", 10_000, 10_000, "2023-07-31")])
    assert "LossCFFromPrev3rdYearFromAY" in cfl
    assert cfl["LossCFFromPrev3rdYearFromAY"]["CarryFwdLossDetail"]["TotalLTCGPTILossCF"] == 10_000


def test_expired_loss_is_dropped():
    cfl = _build([BroughtForwardLoss("STCL", "2017-18", 5_000, 5_000, "2017-07-31")])
    assert cfl["TotalOfBFLossesEarlierYrs"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 0
    assert "LossCFFromPrev8thYearFromAY" not in cfl


def test_stcl_and_ltcl_from_same_year_share_one_block():
    cfl = _build([
        BroughtForwardLoss("STCL", "2025-26", 30_000, 30_000, "2025-07-31"),
        BroughtForwardLoss("LTCL", "2025-26", 12_000, 12_000, "2025-07-31"),
    ])
    blk = cfl["LossCFFromPrevYrToAY"]["CarryFwdLossDetail"]
    assert blk["TotalSTCGPTILossCF"] == 30_000
    assert blk["TotalLTCGPTILossCF"] == 12_000


def test_nothing_brought_forward_yields_zero_summaries():
    cfl = _build([])
    assert cfl["TotalOfBFLossesEarlierYrs"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 0
    assert cfl["TotalLossCFSummary"]["LossSummaryDetail"]["TotalLTCGPTILossCF"] == 0
    assert not any(k.startswith("LossCFFrom") for k in cfl)


def test_current_year_loss_appears_only_in_current_and_summary():
    cfl = _build([], created_stcl=7_500)
    assert cfl["CurrentAYloss"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 7_500
    assert cfl["TotalLossCFSummary"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 7_500


def test_missing_filing_date_falls_back_to_the_due_date():
    cfl = _build([BroughtForwardLoss("STCL", "2024-25", 1_000, 1_000, "")])
    assert cfl["LossCFFromPrev2ndYearFromAY"]["CarryFwdLossDetail"]["DateOfFiling"] == "2025-07-31"


def test_unknown_loss_type_raises():
    with pytest.raises(ValueError):
        _build([BroughtForwardLoss("XXCL", "2025-26", 1_000, 1_000, "2025-07-31")])
