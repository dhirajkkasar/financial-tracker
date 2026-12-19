"""Rebuild an ITR-2 from the facts inside an existing one, and compare the two.

Only raw facts are read (pay, interest, sales, losses, tax paid); every total is
left for the app to work out again.
"""
from app.engine.itr.ay import ay_to_fy
from app.engine.itr.builders import get_builder
from app.engine.itr.filed_return import _identity
from app.engine.itr.schedule_cfl import _BLOCK_KEYS
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import assemble_draft

COMPARED = ("ScheduleS", "ScheduleCGFor23", "ScheduleCYLA", "ScheduleBFLA", "ScheduleCFL", "ScheduleVIA",
            "ScheduleOS", "PartB-TI", "PartB_TTI")
# Interest under 234A/B/C is left to the official utility, so what depends on it differs.
# Natures of pay are finer in a payslip than in a Form 16; filing dates are not figures.
# The fair market value of foreign shares is informative; some software leaves it at zero.
SKIPPED = ("AddressDetail", "FairMrktValueUnqshr", "IntrstPay", "AggregateTaxInterestLiability", "BalTaxPayable", "Refund", "OthersIncDtls",
           "SurchargeOnAboveCroreBeforeMarginal")


def _asset(gain, sale, **kw):
    return {"asset_name": "X", "asset_type": "MF", "gain": float(gain), "sale_value": float(sale), "is_slab": False,
            "ltcg_exempt_eligible": False, "ltcg_lots": [], **kw}


def facts(body: dict) -> tuple[ReturnInput, dict]:
    year = int(body["Form_ITR2"]["AssessmentYear"])
    ay = f"{year}-{str(year + 1)[-2:]}"
    os_, via = body["ScheduleOS"], body.get("ScheduleVIA", {}).get("UsrDeductUndChapVIA", {})
    own = os_["IncOthThanOwnRaceHorse"]
    taxes = {t["EmployerOrDeductorOrCollectDetl"]["TAN"]: t["TotalTDSSal"]
             for t in body.get("ScheduleTDS1", {}).get("TDSonSalary", [])}
    claimed = {k: v for k, v in via.items() if v and k != "TotalChapVIADeductions" and isinstance(v, int)}
    salary = [
        {
            "employer_name": s["NameOfEmployer"], "employer_tan": s.get("TANofEmployer", ""),
            "gross_salary": s["Salarys"]["GrossSalary"], "perquisites": s["Salarys"]["ValueOfPerquisites"],
            "profits_in_lieu": s["Salarys"]["ProfitsinLieuOfSalary"], "tds": taxes.get(s.get("TANofEmployer"), 0),
            "exemptions_10": body["ScheduleS"]["AllwncExtentExemptUs10"] if i == 0 else 0,
            "chapter_via": claimed if i == 0 else {},
        }
        for i, s in enumerate(body.get("ScheduleS", {}).get("Salaries", []))
    ]
    inp = ReturnInput.model_validate({
        **_identity(body, "ITR2"), "member_id": 1, "fy_label": ay_to_fy(ay), "ay_label": ay,
        "pan": body["PartA_GEN1"]["PersonalInfo"]["PAN"], "salary": salary,
        "other_income": {
            "savings_interest": own["IntrstFrmSavingBank"], "other_interest": own["IntrstFrmOthers"],
            "term_deposit_interest_override": own["IntrstFrmTermDeposit"],
            "interest_on_it_refund": own["IntrstFrmIncmTaxRefund"], "dividends": own["DividendGross"],
            "dividend_quarters": os_["DividendIncUs115BBDA"]["DateRange"],
        },
        "tds_credits": [
            {"deductor_name": t["TDSCreditName"], "tan": t["TANOfDeductor"], "tds": t["TaxDeductCreditDtls"]["TaxClaimedOwnHands"],
             "gross_amount": t["GrossAmount"], "section": {"94A": "194A", "94K": "194K"}.get(t["TDSSection"], t["TDSSection"])}
            for t in body.get("ScheduleTDS2", {}).get("TDSOthThanSalaryDtls", [])
        ],
        "challans": [{"bsr_code": c["BSRCode"], "date": c["DateDep"], "serial": str(c["SrlNoOfChaln"]), "amount": c["Amt"]}
                     for c in body.get("ScheduleIT", {}).get("TaxPayment", [])],
    })

    short = body["ScheduleCGFor23"]["ShortTermCapGainFor23"]
    stcg = [_asset(r["EquityMFonSTTDtls"]["CapgainonAssets"], r["EquityMFonSTTDtls"]["FullConsideration"])
            for r in short.get("EquityMFonSTT", []) if r["MFSectionCode"] == "1A"]
    if other := short.get("SaleOnOtherAssets"):
        stcg.append(_asset(other["CapgainonAssets"], other["FullConsideration"], is_slab=True,
                           asset_type="STOCK_US" if other.get("FullValueConsdRecvUnqshr") else "MF"))
    lots = [
        {"buy_date": "2022-01-01", "sell_date": f"{year - 1}-06-01", "units": 1.0, "jan31_2018_price": None,
         "buy_price_per_unit": r["TotalDeductions"], "sell_price_per_unit": r["TotSaleValue"]}
        for r in body["Schedule112A"].get("Schedule112ADtls", [])
    ]
    ltcg = [_asset(sum(x["sell_price_per_unit"] - x["buy_price_per_unit"] for x in lots),
                   sum(x["sell_price_per_unit"] for x in lots), ltcg_exempt_eligible=True, ltcg_lots=lots)] if lots else []
    opening = {"stcl": [], "ltcl": []}
    for index, key in _BLOCK_KEYS.items():
        for d in (body.get("ScheduleCFL", {}).get(key) or {}).values():
            start = year - index - 1
            for name, cell in (("stcl", "TotalSTCGPTILossCF"), ("ltcl", "TotalLTCGPTILossCF")):
                if d.get(cell):
                    opening[name].append({"fy_label": f"{start}-{str(start + 1)[-2:]}", "remaining_inr": float(d[cell]),
                                          "date_of_filing": d.get("DateOfFiling"), "expires_fy_label": ""})
    return inp, {"stcg": {"assets": stcg}, "ltcg": {"assets": ltcg}, "interest": {"assets": []},
                 "carryforward_opening": opening}


def rebuild(body: dict) -> dict:
    inp, summary = facts(body)
    draft = assemble_draft(inp, summary)
    return get_builder("ITR-2", inp.ay_label).build(draft, inp)["ITR"]["ITR2"]


def _figures(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            if not any(s in k for s in SKIPPED):
                yield from _figures(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _figures(v, f"{path}/{i}")
    elif isinstance(node, int) and not isinstance(node, bool):
        yield path, node


def differences(filed: dict, ours: dict) -> list[str]:
    """Places (never amounts) where a figure is not the same. A missing cell is zero."""
    out = []
    for name in COMPARED:
        a, b = dict(_figures(filed.get(name) or {})), dict(_figures(ours.get(name) or {}))
        out += [f"{name}{p} (off by {abs(a.get(p, 0) - b.get(p, 0))})"
                for p in sorted(a.keys() | b.keys()) if a.get(p, 0) != b.get(p, 0)]
    return out
