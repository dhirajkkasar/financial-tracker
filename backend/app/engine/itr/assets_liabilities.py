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


_NAMES = {"deposits": "bank deposits", "shares": "shares and funds", "insurance": "insurance", "jewellery": "jewellery",
          "vehicles": "vehicles", "liabilities": "loans owed"}


def notes(inp, found: dict, lacking: list[str]) -> list[str]:
    """``found`` is what the tracker and the Family page know; ``lacking`` is what a card needs."""
    al = inp.assets_liabilities
    out = [f"Schedule AL: {n}" for n in lacking]
    if al is None or al.confirmed_fy != inp.fy_label:
        return out
    for name, text in _NAMES.items():
        stated = getattr(al, name)
        if name in found and name not in al.typed and abs(found[name] - stated) > 1:
            out.append(f"Schedule AL, {text}: Rs {stated:,.0f} in this return but Rs {found[name]:,.0f} from your "
                       "tracker and Family page")
    listed = {p.description for p in al.immovable if p.amount}
    unlisted = [p["description"] for p in found.get("immovable") or [] if p["description"] not in listed]
    if unlisted and "immovable" not in al.typed:
        out.append(f"Schedule AL: {', '.join(unlisted)} is not listed under land and buildings")
    if al.savings is None:
        out.append(f"Schedule AL: enter your savings balance on 31 March {int(inp.fy_label[:4]) + 1}, all accounts together")
    if not listed and not unlisted and not lacking:
        out.append("Schedule AL: the official utility will ask whether you own immovable property. The file has "
                   "no place for a No, so answer it there")
    return out


def with_state(found: dict, address) -> dict:
    """The state of a home near the taxpayer's own (the same PIN region) is the taxpayer's."""
    def same(p: dict) -> bool:
        return bool(p.get("pin") and address.pin) and str(p["pin"])[:3] == str(address.pin)[:3]
    return {**found, "immovable": [
        {**p, "state_code": address.state_code} if same(p) else p for p in found.get("immovable") or []]} if found else {}


def schedule(al) -> dict:
    movable = {cell: rupees(getattr(al, name)) for name, cell in MOVABLE.items()}
    movable["DepositsInBank"] = rupees(al.deposits + (al.savings or 0))
    out = {
        "MovableAsset": movable,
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
