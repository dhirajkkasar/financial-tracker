"""Schedule AL: assets and liabilities at the year end, owed above an income limit."""
from __future__ import annotations

from app.engine.itr.rounding import rupees
from app.engine.itr.rules import income_tax_rules

# Our field -> the schema's cell.
MOVABLE = {
    "deposits": "DepositsInBank", "shares": "SharesAndSecurities", "insurance": "InsurancePolicies",
    "loans_given": "LoansAndAdvancesGiven", "cash": "CashInHand", "jewellery": "JewelleryBullionEtc",
    "art": "ArchCollDrawPaintSulpArt", "vehicles": "VehiclYachtsBoatsAircrafts",
}


def required(fy_label: str, total_income: float) -> bool:
    limit = income_tax_rules(fy_label).get("schedule_al_above_inr")
    return bool(limit) and total_income > limit


def problems(inp) -> list[str]:
    al = inp.assets_liabilities
    if al is None or al.confirmed_fy != inp.fy_label:
        return [f"Schedule AL: income is above the limit, so check your assets and liabilities on 31 March "
                f"{int(inp.fy_label[:4]) + 1} and confirm them"]
    return [
        f"Schedule AL: enter the address of {p.description or 'a property'} (house, area, city, state and PIN)"
        for p in al.immovable
        if p.amount and not (p.description and p.line1 and p.area and p.city and p.state_code and p.pin)
    ]


def schedule(al) -> dict:
    out = {
        "MovableAsset": {cell: rupees(getattr(al, name)) for name, cell in MOVABLE.items()},
        "LiabilityInRelatAssets": rupees(al.liabilities),
    }
    if rows := [p for p in al.immovable if p.amount]:
        out["ImmovableDetails"] = [{
            "Description": p.description[:25],
            "AddressAL": {
                "ResidenceNo": p.line1[:50], "LocalityOrArea": p.area[:50], "CityOrTownOrDistrict": p.city[:50],
                "StateCode": p.state_code.zfill(2), "CountryCode": "91", "PinCode": p.pin,
            },
            "Amount": rupees(p.amount),
        } for p in rows]
    return out


def from_filed(node: dict, fy_label: str) -> dict:
    """The input fields a filed Schedule AL fills."""
    return {
        **{name: (node.get("MovableAsset") or {}).get(cell, 0) for name, cell in MOVABLE.items()},
        "liabilities": node.get("LiabilityInRelatAssets", 0),
        "confirmed_fy": fy_label,
        "immovable": [
            {
                "description": p.get("Description", ""), "amount": p.get("Amount", 0),
                "line1": (a := p.get("AddressAL") or {}).get("ResidenceNo", ""), "area": a.get("LocalityOrArea", ""),
                "city": a.get("CityOrTownOrDistrict", ""), "state_code": a.get("StateCode", ""), "pin": a.get("PinCode"),
            }
            for p in node.get("ImmovableDetails") or []
        ],
    }
