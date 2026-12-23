"""Draft assembly: buckets, set-off, tax, 112A tie-out, form selection."""
import pytest
import yaml

from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import assemble_draft, taxable_salary


def _input(**kw):
    base = dict(
        member_id=1, fy_label="2025-26", ay_label="2026-27",
        salary=[Form16SummaryIn(total_taxable_income=1_200_000.0)],
        other_income={"savings_interest": 10_000.0},
    )
    base.update(kw)
    return ReturnInput(**base)


def _summary(**kw):
    base = {
        "stcg": {"assets": [{"gain": 500_000.0, "is_slab": False}]},
        "ltcg": {"assets": [{
            "gain": 300_000.0, "ltcg_exempt_eligible": True,
            "asset_name": "Reliance", "isin": "INE002A01018",
            "ltcg_lots": [{
                "buy_date": "2023-01-01", "sell_date": "2025-06-01",
                "units": 100.0, "buy_price_per_unit": 500.0,
                "sell_price_per_unit": 800.0, "jan31_2018_price": None,
            }],
        }]},
        "interest": {"assets": [{"interest": 40_000.0}]},
        "carryforward_balances": {"stcl": [], "ltcl": []},
    }
    base.update(kw)
    return base


# ── composition ───────────────────────────────────────────────────────────────

def test_taxable_salary_prefers_total_and_derives_otherwise():
    assert taxable_salary(_input()) == 1_200_000.0
    derived = taxable_salary(_input(salary=[Form16SummaryIn(
        gross_salary=2_000_000.0, exemptions_10=50_000.0,
        standard_deduction=75_000.0, professional_tax=2_500.0,
    )]))
    assert derived == 1_875_000.0


def test_buckets_split_by_rate_class():
    d = assemble_draft(_input(), _summary())
    assert d.buckets["stcg_111a"] == 500_000.0
    assert d.buckets["ltcg_112a"] == 300_000.0
    assert d.buckets["other_interest"] == 50_000.0  # 10k savings + 40k FD
    assert d.buckets["salary"] == 1_200_000.0
    assert d.salary_taxable == 1_200_000.0


def test_tax_is_computed_on_the_buckets():
    d = assemble_draft(_input(), _summary())
    # normal 12.5L -> slab 67.5k; no 87A, as total income is 20.5L;
    # 111A 500k @20% = 100k; 112A 175k taxable @12.5% = 21.875k; cess 4% of 189.375k.
    assert d.tax["normal_income"] == 1_250_000.0
    assert d.tax["rebate_87a_inr"] == 0.0
    assert d.tax["stcg_111a_tax_inr"] == 100_000.0
    assert d.tax["ltcg_112a_taxable"] == 175_000.0
    assert d.tax["total_tax_inr"] == 196_950.0


def test_112a_schedule_is_built_from_lots():
    d = assemble_draft(_input(), _summary())
    assert len(d.schedule_112a["rows"]) == 1
    row = d.schedule_112a["rows"][0]
    assert row["isin"] == "INNOTREQUIRD"
    assert row["tot_sale_value"] == 80_000
    assert row["cost_acq_without_indx"] == 50_000
    assert row["balance"] == 30_000
    assert d.schedule_112a["balance"] == 30_000


def test_foreign_assets_force_itr2():
    d = assemble_draft(
        _input(foreign={"dividends": 1_000.0, "fa_asset_overrides": [{"country": "US"}]}),
        _summary(),
    )
    assert d.form == "ITR2"
    assert any("Foreign" in r for r in d.form_reasons)


# ── set-off ───────────────────────────────────────────────────────────────────

def test_current_year_stcl_offsets_stcg():
    summary = _summary(stcg={"assets": [
        {"gain": -200_000.0, "is_slab": False},
        {"gain": 500_000.0, "is_slab": False},
    ]})
    d = assemble_draft(_input(), summary)
    assert d.buckets["stcg_111a"] == 300_000.0
    assert d.setoff["stcl_on_stcg"] == 200_000.0
    assert d.carryforward["created_this_year"]["stcl"] == 0.0


def test_unabsorbed_loss_becomes_carry_forward():
    summary = _summary(
        stcg={"assets": [{"gain": -200_000.0, "is_slab": False}]},
        ltcg={"assets": []},
    )
    d = assemble_draft(_input(), summary)
    assert d.buckets["stcg_111a"] == 0.0
    assert d.carryforward["created_this_year"]["stcl"] == 200_000.0
    assert d.form == "ITR2"   # carry-forward forces ITR-2


def test_brought_forward_loss_is_applied():
    summary = _summary(carryforward_balances={
        "stcl": [{"fy_label": "2024-25", "remaining_inr": 100_000.0,
                  "expires_fy_label": "2031-32"}],
        "ltcl": [],
    })
    d = assemble_draft(_input(), summary)
    assert d.setoff["cf_stcl_used"] == 100_000.0
    assert d.buckets["stcg_111a"] == 400_000.0
    assert d.carryforward["brought_forward"] == [{
        "loss_type": "STCL", "ay_label": "2025-26", "amount": 100_000.0,
        "remaining": 100_000.0, "filing_date": "",
    }]


# ── warnings ──────────────────────────────────────────────────────────────────

def test_missing_fmv_for_pre_2018_lot_warns():
    summary = _summary(ltcg={"assets": [{
        "gain": 100_000.0, "ltcg_exempt_eligible": True,
        "asset_name": "Old Co", "isin": "INE002A01018",
        "ltcg_lots": [{
            "buy_date": "2017-01-01", "sell_date": "2025-06-01",
            "units": 100.0, "buy_price_per_unit": 100.0,
            "sell_price_per_unit": 200.0, "jan31_2018_price": None,
        }],
    }]})
    d = assemble_draft(_input(), summary)
    assert any("FMV" in w for w in d.warnings)


def test_no_form16_warns():
    d = assemble_draft(_input(salary=[]), _summary())
    assert any("Form 16" in w for w in d.warnings)


# ── foreign assets (Schedule FA) ──────────────────────────────────────────────

def test_foreign_holding_with_no_transactions_still_reaches_schedule_fa():
    """A held US stock with no sale this year appears only via its override."""
    d = assemble_draft(
        _input(foreign={"fa_asset_overrides": [{
            "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
            "initial": 100_000.0, "peak": 150_000.0, "closing": 140_000.0,
        }]}),
        _summary(),
    )
    assert len(d.foreign_assets) == 1
    row = d.foreign_assets[0]
    assert row["entity"] == "Acme Inc"
    assert row["closing"] == 140_000.0
    assert d.form == "ITR2"


def test_us_activity_without_an_override_warns_and_adds_no_row():
    summary = _summary(ltcg={"assets": [{
        "gain": 50_000.0, "ltcg_exempt_eligible": False,
        "asset_name": "Acme Inc", "asset_type": "STOCK_US",
    }]})
    d = assemble_draft(_input(), summary)
    assert d.foreign_assets == []
    assert any("Schedule FA" in w for w in d.warnings)


# ── foreign income (Schedule FSI / TR1) ───────────────────────────────────────

def test_no_foreign_income_leaves_the_rows_empty_and_the_credit_off():
    d = assemble_draft(_input(), _summary())
    assert d.foreign_income == []
    assert d.tax["ftc_inr"] == 0.0


def test_foreign_dividends_are_slab_income_with_a_capped_credit():
    d = assemble_draft(
        _input(foreign={"dividends": 100_000.0, "tax_paid_abroad": 15_000.0}),
        _summary(),
    )
    assert d.buckets["foreign_dividends"] == 100_000.0
    row = d.foreign_income[0]
    assert row["dividends"] == 100_000.0
    assert row["tax_paid_abroad"] == 15_000.0
    # India's tax on the dividends is less than the foreign tax, so the credit is
    # capped by the Indian figure — and that is what the tax computation applied.
    assert 0 < row["tax_payable_inr"] < 15_000.0
    assert d.tax["ftc_inr"] == row["tax_payable_inr"]


def test_foreign_income_without_foreign_tax_claims_no_credit():
    d = assemble_draft(
        _input(foreign={"dividends": 100_000.0}), _summary()
    )
    assert len(d.foreign_income) == 1
    assert d.tax["ftc_inr"] == 0.0
    assert "relief_inr" not in d.foreign_income[0]


def test_a_rebate_that_zeros_the_tax_claims_no_foreign_credit():
    # Salary just under the rebate ceiling + foreign dividends (total <= Rs 12L):
    # the 87A rebate wipes the slab tax, so there is no Indian tax left for the
    # credit to relieve against — and FSI reports zero rather than a phantom credit.
    d = assemble_draft(
        _input(
            salary=[Form16SummaryIn(total_taxable_income=1_000_000.0)],
            other_income={"savings_interest": 0.0},
            foreign={"dividends": 100_000.0, "tax_paid_abroad": 20_000.0},
        ),
        _summary(stcg={"assets": []}, ltcg={"assets": []}),
    )
    assert d.tax["total_tax_inr"] == 0.0
    assert d.tax["ftc_inr"] == 0.0
    assert d.foreign_income[0]["relief_inr"] == 0.0


def test_112a_tie_out_ignores_non_112a_ltcg():
    """A non-112A LTCG (US stock, property) must not make the 112A schedule
    look untied — it ties to the 112A-eligible gain alone."""
    summary = _summary(ltcg={"assets": [
        {"gain": 30_000.0, "ltcg_exempt_eligible": True,
         "asset_name": "Reliance", "isin": "INE002A01018",
         "ltcg_lots": [{
             "buy_date": "2023-01-01", "sell_date": "2025-06-01",
             "units": 100.0, "buy_price_per_unit": 500.0,
             "sell_price_per_unit": 800.0, "jan31_2018_price": None,
         }]},
        {"gain": 50_000.0, "ltcg_exempt_eligible": False,
         "asset_name": "Apple", "isin": "AAPL", "ltcg_lots": []},
    ]})
    d = assemble_draft(_input(), summary)
    assert d.schedule_112a["balance"] == 30_000
    assert d.buckets["ltcg_other_12_5"] == 50_000.0
    assert not any("112A" in w for w in d.warnings)


def test_112a_tie_out_warns_when_the_schedule_disagrees():
    """The summary's 112A gain and the lot-derived scrip total must match."""
    d = assemble_draft(_input(), _summary())  # gain says 300k, lots say 30k
    assert any("112A" in w for w in d.warnings)


def test_plain_salary_is_itr1():
    d = assemble_draft(
        _input(),
        {"stcg": {"assets": []}, "ltcg": {"assets": []},
         "interest": {"assets": []}, "carryforward_balances": {"stcl": [], "ltcl": []}},
    )
    assert d.form == "ITR1"


# ── Schedule FA currency (Rule 115) ───────────────────────────────────────────

def _usd_table(tmp_path, rates):
    path = tmp_path / "sbi_ttbr.yaml"
    path.write_text(yaml.safe_dump({"rates": {"USD": rates}}))
    return path


def test_foreign_override_in_usd_is_converted_at_the_ttbr(monkeypatch, tmp_path):
    import app.engine.itr.fx as fx

    monkeypatch.setattr(fx, "DEFAULT_FX_PATH", _usd_table(tmp_path, {"2025-12": 88.0}))
    d = assemble_draft(
        _input(foreign={"fa_asset_overrides": [{
            "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
            "currency": "USD", "initial": 900.0, "closing": 1_000.0,
        }]}),
        _summary(),
    )
    # The FA window ends 2025-12-31 for FY 2025-26, so the December rate applies.
    assert d.foreign_assets[0]["initial"] == 79_200.0
    assert d.foreign_assets[0]["closing"] == 88_000.0


def test_foreign_override_currency_honours_an_explicit_rate(monkeypatch, tmp_path):
    import app.engine.itr.fx as fx

    monkeypatch.setattr(fx, "DEFAULT_FX_PATH", _usd_table(tmp_path, {}))
    d = assemble_draft(
        _input(foreign={"fa_asset_overrides": [{
            "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
            "currency": "USD", "fx_rate": 90.0, "closing": 1_000.0,
        }]}),
        _summary(),
    )
    assert d.foreign_assets[0]["closing"] == 90_000.0


def test_usd_override_without_any_rate_is_refused(monkeypatch, tmp_path):
    import app.engine.itr.fx as fx

    monkeypatch.setattr(fx, "DEFAULT_FX_PATH", _usd_table(tmp_path, {}))
    with pytest.raises(ValueError, match="TT Buy"):
        assemble_draft(
            _input(foreign={"fa_asset_overrides": [{
                "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
                "currency": "USD", "closing": 1_000.0,
            }]}),
            _summary(),
        )


# ── Regime comparison ─────────────────────────────────────────────────────────

def test_the_draft_carries_both_regimes_side_by_side():
    d = assemble_draft(_input(), _summary())
    cmp = d.regime_comparison
    assert set(cmp) == {"new", "old", "better", "saving_inr"}
    assert cmp["better"] in {"new", "old"}
    assert cmp["saving_inr"] >= 0
    # The chosen regime's side is the tax actually filed.
    assert cmp[d.tax["regime"]]["total_tax_inr"] == d.tax["total_tax_inr"]


def test_the_chosen_regime_drives_the_filed_tax_and_the_comparison_ties():
    d = assemble_draft(_input(regime="old"), _summary())
    assert d.tax["regime"] == "old"
    assert d.regime_comparison["old"]["total_tax_inr"] == d.tax["total_tax_inr"]
    # The old regime's higher slabs mean it costs more here.
    assert d.regime_comparison["better"] == "new"
    assert d.regime_comparison["saving_inr"] == (
        d.regime_comparison["old"]["total_tax_inr"]
        - d.regime_comparison["new"]["total_tax_inr"]
    )


def test_the_comparison_offers_the_foreign_credit_to_both_regimes():
    d = assemble_draft(
        _input(foreign={"dividends": 100_000.0, "tax_paid_abroad": 15_000.0}),
        _summary(),
    )
    # The credit the return actually claimed is reflected on the chosen side.
    assert d.regime_comparison["new"]["ftc_inr"] == d.tax["ftc_inr"]
    assert d.tax["ftc_inr"] > 0


# ── Chapter VI-A ──────────────────────────────────────────────────────────────

def _no_gains():
    return {
        "stcg": {"assets": []}, "ltcg": {"assets": []}, "interest": {"assets": []},
        "carryforward_balances": {"stcl": [], "ltcl": []},
    }


def test_a_form16_chapter_via_claim_reduces_the_old_regime_income():
    d = assemble_draft(
        _input(
            regime="old",
            salary=[Form16SummaryIn(
                total_taxable_income=1_200_000.0,
                chapter_via={"Section80C": 150_000.0},
            )],
        ),
        _no_gains(),
    )
    assert d.tax["chapter_via_inr"] == 160_000      # with 80TTA on savings interest
    assert d.tax["normal_income"] == 1_210_000 - 160_000


def test_the_new_regime_forgoes_the_chapter_via_claim():
    d = assemble_draft(
        _input(salary=[Form16SummaryIn(
            total_taxable_income=1_200_000.0,
            chapter_via={"Section80C": 150_000.0},
        )]),
        _no_gains(),
    )
    assert d.tax["regime"] == "new"
    assert d.tax["chapter_via_inr"] == 0.0
    assert d.tax["normal_income"] == 1_210_000


def test_forgoing_a_chapter_via_claim_that_would_have_paid_off_is_flagged():
    # Rs 3L of salary plus Rs 1.5L of 111A gain: total income stays within the old
    # Rs 5L rebate limit, so the old regime offsets part of the special-rate tax
    # *and* honours the 80C claim. A taxpayer who left the regime on "new" should
    # be told the choice costs them money.
    summary = {
        **_no_gains(),
        "stcg": {"assets": [{"gain": 150_000.0, "is_slab": False}]},
    }
    d = assemble_draft(
        _input(salary=[Form16SummaryIn(
            total_taxable_income=300_000.0, chapter_via={"Section80C": 200_000.0},
        )]),
        summary,
    )
    assert d.regime_comparison["better"] == "old"
    assert d.regime_comparison["old"]["chapter_via_inr"] == 160_000     # 80C limit + 80TTA
    assert any("Chapter VI-A" in w for w in d.warnings)


def test_no_warning_when_the_new_regime_still_wins():
    d = assemble_draft(
        _input(salary=[Form16SummaryIn(
            total_taxable_income=3_000_000.0, chapter_via={"Section80C": 150_000.0},
        )]),
        _no_gains(),
    )
    assert d.regime_comparison["better"] == "new"
    assert not any("Chapter VI-A" in w for w in d.warnings)


# ── provident fund interest ───────────────────────────────────────────────────

def _with_epf(epf=12_345.0):
    return _summary(interest={"assets": [{"asset_type": "FD", "interest": 40_000.0},
                                         {"asset_type": "EPF", "interest": epf}]})


def test_epf_interest_is_other_income_kept_apart_from_deposits():
    d = assemble_draft(_input(), _with_epf())
    assert d.buckets["other_interest"] == 62_345.0
    assert d.provident_fund_interest == 12_345
    assert d.buckets["stcg_slab"] == 0.0


def test_epf_interest_survives_a_typed_deposit_interest():
    d = assemble_draft(_input(other_income={"term_deposit_interest_override": 50_000.0}), _with_epf())
    assert d.buckets["other_interest"] == 62_345.0


def test_epf_interest_that_may_be_declared_twice_is_pointed_out():
    d = assemble_draft(_input(other_income={"other_interest": 12_345.0}), _with_epf())
    assert any("provident fund" in w.lower() for w in d.warnings)
    assert not any("provident fund" in w.lower() for w in assemble_draft(_input(), _with_epf()).warnings)
