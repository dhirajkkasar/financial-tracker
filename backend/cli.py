"""
Portfolio CLI — wraps the backend REST API for data loading and updates.

Usage (server must be running):
  # All import/add commands require --pan. Pass --member-name only when creating a new member.
  python cli.py import ppf <file> --pan ABCDE1234F [--member-name "Asha"]
  python cli.py import epf <file> --pan ABCDE1234F [--member-name "Asha"]
  python cli.py import cas <file> --pan ABCDE1234F [--member-name "Asha"]
  python cli.py import nps <file> --pan ABCDE1234F [--member-name "Asha"]
  python cli.py import zerodha <file> --pan ABCDE1234F [--member-name "Asha"]
  python cli.py import fidelity-lots --open open.csv --closed closed.csv --ticker AMZN --pan ABCDE1234F [--member-name "Asha"]
  python cli.py import ibkr <file> --pan ABCDE1234F [--member-name "Asha"]

  # Register a member explicitly (optional — any import/add command can also create one)
  python cli.py add-member --pan ABCDE1234F --member-name "Asha"

  python cli.py add fd   --name "HDFC FD" --pan ABCDE1234F --bank HDFC --principal 500000 --rate 7.1 --start 2024-01-15 --maturity 2025-01-15 --compounding QUARTERLY
  python cli.py add rd   --name "SBI RD"  --pan ABCDE1234F --bank SBI  --installment 10000 --rate 6.5 --start 2024-01-01 --maturity 2026-01-01 --compounding QUARTERLY
  python cli.py add real-estate --name "My Flat" --pan ABCDE1234F --purchase-amount 7500000 --purchase-date 2021-01-15 --current-value 12000000 --value-date 2024-01-01
  python cli.py add gold  --name "Digital Gold" --pan ABCDE1234F --date 2023-06-01 --units 10 --price 5800
  python cli.py add sgb   --name "SGB 2023-24 S3" --pan ABCDE1234F --date 2023-12-01 --units 50 --price 6200
  python cli.py add valuation --asset "My Flat" --value 13000000 --date 2025-01-01
  python cli.py add txn  --asset "AMZN RSU" --type VEST --date 2024-09-01 --amount -90000 --units 5 --price 215 --forex 84

  # EPF monthly contribution (use after initial PDF import)
  python cli.py add epf-contribution --asset "My EPF" --month-year 03/2026 --employee-share 5000
  python cli.py add epf-contribution --asset "My EPF" --month-year 03/2026 --employee-share 5000 --eps-share 1250 --employer-share 3750
  python cli.py add epf-contribution --asset "My EPF" --month-year 03/2026 --employee-share 5000 --employee-interest 500 --employer-interest 400 --eps-interest 50

  python cli.py add goal --name "Retirement" --target 10000000 --date 2040-01-01 --asset "HDFC MF:50" --asset "PPF SBI:50"
  python cli.py add goal --name "Emergency Fund" --target 500000 --date 2026-12-31

  python cli.py update goal-allocation --goal "Retirement" --asset "HDFC MF" --pct 30
  python cli.py remove goal-allocation --goal "Retirement" --asset "HDFC MF"
  python cli.py delete goal --name "Retirement"

  python cli.py list assets
  python cli.py quick-start
  python cli.py refresh-prices
  python cli.py snapshot

Set PORTFOLIO_API env var to override the default base URL (http://localhost:8000).
"""

import argparse
import calendar
import getpass
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from difflib import get_close_matches
from urllib.parse import urlparse

import requests

BASE = os.getenv("PORTFOLIO_API", "http://localhost:8000")

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def _validate_pan(pan: str) -> str:
    """Client-side PAN check (format: 5 letters, 4 digits, 1 letter)."""
    pan = (pan or "").strip().upper()
    if not PAN_RE.match(pan):
        sys.exit(f"Invalid PAN '{pan}'. Expected format: 5 letters + 4 digits + 1 letter (e.g. ABCDE1234F)")
    return pan


# ── HTTP helper ───────────────────────────────────────────────────────────────

def _api(method: str, path: str, **kwargs):
    try:
        r = getattr(requests, method)(f"{BASE}/api{path}", **kwargs)
    except requests.ConnectionError:
        sys.exit(f"Cannot connect to {BASE}. Is the server running?")
    if not r.ok:
        try:
            detail = r.json()
        except (ValueError, requests.exceptions.JSONDecodeError):
            detail = r.text
        if r.status_code == 403 and isinstance(detail, dict) and "error" in detail:
            sys.exit(detail["error"]["message"])
        if r.status_code == 409 and path.endswith("/generate"):
            sys.exit(f"{detail['error']['message']} If so, repeat it with --confirm")
        sys.exit(f"API error {r.status_code}: {detail}")
    if r.status_code == 204 or not r.content:
        return {}
    return r.json()


# ── Asset lookup ──────────────────────────────────────────────────────────────

def find_asset(name_query: str) -> dict:
    """Fuzzy-match an asset by name. Exits if no match found."""
    assets = _api("get", "/assets")
    name_map = {a["name"]: a for a in assets}
    matches = get_close_matches(name_query, name_map.keys(), n=1, cutoff=0.4)
    if not matches:
        sys.exit(f"No asset matching '{name_query}'. Run 'list assets' to see all assets.")
    asset = name_map[matches[0]]
    print(f"  → matched: {asset['name']} (id={asset['id']})")
    return asset


def find_goal(name_query: str) -> dict:
    """Fuzzy-match a goal by name. Exits if no match found."""
    goals = _api("get", "/goals")
    name_map = {g["name"]: g for g in goals}
    matches = get_close_matches(name_query, name_map.keys(), n=1, cutoff=0.4)
    if not matches:
        sys.exit(f"No goal matching '{name_query}'. Check existing goals via GET /goals.")
    goal = name_map[matches[0]]
    print(f"  → matched goal: {goal['name']} (id={goal['id']})")
    return goal


def resolve_or_create_member(pan: str, member_name: str | None = None) -> int:
    """Look up member by PAN. Create if not found (prompts for name if --member-name not given)."""
    pan = _validate_pan(pan)
    members = _api("get", "/members")
    for m in members:
        if m["pan"].upper() == pan.upper():
            print(f"  → matched member: {m['name']} (id={m['id']}, PAN={m['pan']})")
            return m["id"]

    # Member not found — resolve a name to create one
    if member_name is None:
        if sys.stdin.isatty():
            print(f"No member found with PAN {pan}.")
            member_name = input("  Create new member — enter name (or Ctrl+C to cancel): ").strip()
            if not member_name:
                sys.exit("Aborted: member name cannot be empty.")
        else:
            sys.exit(
                f"No member with PAN '{pan}'.\n"
                f"  → Run: python cli.py add-member --pan {pan} --member-name \"Your Name\"\n"
                f"  → Or pass --member-name when running this command."
            )

    result = _api("post", "/members", json={"pan": pan.upper(), "name": member_name})
    print(f"  → created member: {result['name']} (id={result['id']}, PAN={result['pan']})")
    return result["id"]


def _find_or_create_asset(name: str, asset_type: str, asset_class: str,
                           member_id: int,
                           identifier: str | None = None, currency: str = "INR") -> dict:
    """Return existing asset by exact name for this member, or create a new one."""
    assets = _api("get", f"/assets?member_ids={member_id}")
    for a in assets:
        if a["name"] == name:
            print(f"  → using existing asset: {a['name']} (id={a['id']})")
            return a
    payload = {
        "name": name, "asset_type": asset_type, "asset_class": asset_class,
        "currency": currency, "member_id": member_id,
    }
    if identifier:
        payload["identifier"] = identifier
    asset = _api("post", "/assets?confirm=true", json=payload)
    print(f"  → created asset: {asset['name']} (id={asset['id']})")
    return asset


# ── Confirmation ──────────────────────────────────────────────────────────────

def _ask(prompt: str) -> str:
    if not sys.stdin.isatty():
        sys.exit("Nothing was saved: this needs your confirmation, and there is no terminal to ask in.")
    try:
        return input(prompt).strip()
    except EOFError:
        sys.exit("\nNothing was saved.")


def _confirm_typing(asset_type: str, identifier: str | None = None, bank: str | None = None) -> None:
    """Exit unless this may be typed in and the user accepts the risk. Called before anything is sent."""
    params = {k: v for k, v in {"asset_type": asset_type, "identifier": identifier, "bank": bank}.items() if v}
    rule = _api("get", "/entry-rules", params=params)
    if rule["status"] == "blocked":
        sys.exit(rule["message"])
    if rule["status"] == "confirm":
        print(f"  ! {rule['message']}")
        if _ask("Type YES to save it anyway: ") != "YES":
            sys.exit("Nothing was saved.")


def _commit_import(preview: dict, auto_yes: bool = False) -> dict:
    """Show what a file would do, ask, ask again if there are risks, then save it."""
    risks = _show_preview(preview)
    _confirm_import(risks, auto_yes)
    return _api("post", f"/import/commit-file/{preview['preview_id']}" + ("?accept_risks=true" if risks else ""))


def _show_preview(preview: dict, label: str = "Preview") -> list[str]:
    print(f"\n{label}: {preview['new_count']} new, {preview['duplicate_count']} already there")
    rows = preview.get("transactions", [])
    for t in rows[:10]:
        units = f"{t['units']:g} units" if t.get("units") else ""
        print(f"  {t['date']}  {t['txn_type']:12} {t['asset_name'][:45]:45} {units:>18}  ₹{abs(t['amount_inr']):,.2f}")
    if len(rows) > 10:
        print(f"  … and {len(rows) - 10} more")
    for note in preview.get("notes", []):
        print(f"  - {note}")
    return preview.get("risks", [])


def _confirm_import(risks: list[str], auto_yes: bool = False) -> None:
    if not auto_yes and _ask("Save this? [y/N] ").lower() != "y":
        sys.exit("Nothing was saved.")
    if risks:
        print("\nRisks:")
        for risk in risks:
            print(f"  ! {risk}")
        # --yes does not cover this: a script cannot judge a risk.
        if _ask("Type YES to save it in spite of this: ") != "YES":
            sys.exit("Nothing was saved.")


# ── Import commands ───────────────────────────────────────────────────────────

def cmd_import_ppf(file_path: str, member_id: int, auto_yes: bool = False) -> dict:
    _check_file(file_path, (".csv",))
    with open(file_path, "rb") as f:
        preview = _api("post", f"/import/preview-file?source=ppf&format=csv&member_id={member_id}", files={"file": f})
    result = _commit_import(preview, auto_yes)
    _print_import_summary("PPF", inserted=result["inserted"], skipped=result["skipped"])
    return result


def cmd_import_epf(file_path: str, member_id: int, auto_yes: bool = False) -> dict:
    _check_file(file_path, (".pdf",))
    with open(file_path, "rb") as f:
        preview = _api("post", f"/import/preview-file?source=epf&format=pdf&member_id={member_id}", files={"file": f})
    result = _commit_import(preview, auto_yes)
    _print_import_summary("EPF", inserted=result["inserted"], skipped=result["skipped"])
    return result


def cmd_import_cas(file_path: str, member_id: int, auto_yes: bool = False) -> dict:
    _check_file(file_path, (".pdf",))
    with open(file_path, "rb") as f:
        preview = _api("post", f"/import/preview-file?source=cas&format=pdf&member_id={member_id}", files={"file": f})
    result = _commit_import(preview, auto_yes)
    _print_import_summary("CAS", inserted=result["inserted"], skipped=result["skipped"])
    return result


def cmd_import_nps(file_path: str, member_id: int, auto_yes: bool = False) -> dict:
    _check_file(file_path, (".csv", ".pdf"))
    fmt = "pdf" if file_path.lower().endswith(".pdf") else "csv"
    with open(file_path, "rb") as f:
        preview = _api("post", f"/import/preview-file?source=nps&format={fmt}&member_id={member_id}", files={"file": f})
    result = _commit_import(preview, auto_yes)
    cmd_refresh_prices()
    _print_import_summary("NPS", inserted=result["inserted"], skipped=result["skipped"])
    return result


def cmd_import_broker_csv(file_path: str, broker: str, member_id: int, auto_yes: bool = False) -> dict:
    _check_file(file_path, (".csv",))
    with open(file_path, "rb") as f:
        preview = _api("post", f"/import/preview-file?source={broker}&format=csv&member_id={member_id}", files={"file": f})
    result = _commit_import(preview, auto_yes)
    _print_import_summary(broker.title(), inserted=result["inserted"], skipped=result["skipped"])
    return result


def cmd_import_fidelity_lots(open_path: str, closed_path: str, member_id: int,
                           ticker: str | None = None,
                           exchange_rates: dict[str, float] | None = None,
                           auto_yes: bool = False) -> None:
    """Import Fidelity open-lots (holdings snapshot) + closed-lots (sale history) CSVs.

    Both files must be the USD export. Runs two imports: open first (remainder
    VESTs), then closed (sold-portion VESTs + SELLs). Closed-lot share sources
    are derived from the open file by acquisition date (defaults to RS → VEST).
    Prompts for the ticker unless given. Rates not given are filled in from SBI by the server.
    """
    _check_file(open_path, (".csv",))
    _check_file(closed_path, (".csv",))
    from app.importers.fidelity_lots_importer import (
        FidelityOpenLotsImporter, FidelityClosedLotsImporter,
    )

    with open(open_path, "rb") as f:
        open_bytes = f.read()
    with open(closed_path, "rb") as f:
        closed_bytes = f.read()
    months = set(FidelityOpenLotsImporter.extract_required_month_years(open_bytes))
    months |= set(FidelityClosedLotsImporter.extract_required_month_years(closed_bytes))

    if not months:
        print("No lot rows found in files.")
        return

    if ticker is None:
        if not sys.stdin.isatty():
            sys.exit("Refusing to prompt for ticker: stdin is not interactive. Pass --ticker AMZN.")
        ticker = input("Ticker for these lots (e.g. AMZN): ").strip().upper()
    if not ticker:
        sys.exit("Ticker is required (e.g. --ticker AMZN).")

    open_inputs = {"ticker": ticker, "exchange_rates": exchange_rates or {}}
    with open(open_path, "rb") as f:
        open_preview = _api(
            "post",
            f"/import/preview-file?source=fidelity_open&format=csv&member_id={member_id}",
            files={"file": (os.path.basename(open_path), f, "text/csv")},
            data={"user_inputs": json.dumps(open_inputs)},
        )
    risks = _show_preview(open_preview, "Open lots")

    # Share sources for closed rows come from the open file (same vest lots).
    import io as _io
    import csv as _csv
    from datetime import datetime as _dt
    sources: dict[str, str] = {}
    for row in _csv.DictReader(_io.StringIO(open_bytes.decode("utf-8-sig"))):
        d = (row.get("Date acquired") or "").strip()
        s = (row.get("Share source") or "").strip().upper()
        if d and s:
            try:
                sources[_dt.strptime(d, "%b-%d-%Y").date().isoformat()] = s
            except ValueError:
                pass
    closed_inputs = {"ticker": ticker, "exchange_rates": exchange_rates or {}, "sources": sources}
    with open(closed_path, "rb") as f:
        closed_preview = _api(
            "post",
            f"/import/preview-file?source=fidelity_closed&format=csv&member_id={member_id}",
            files={"file": (os.path.basename(closed_path), f, "text/csv")},
            data={"user_inputs": json.dumps(closed_inputs)},
        )
    risks += _show_preview(closed_preview, "Closed lots")

    if open_preview["new_count"] == 0 and closed_preview["new_count"] == 0:
        print("Nothing to import.")
        return

    _confirm_import(risks, auto_yes)

    if open_preview["new_count"] > 0:
        result = _api("post", f"/import/commit-file/{open_preview['preview_id']}?accept_risks=true")
        _print_import_summary(
            "Fidelity open lots",
            inserted=result.get("inserted", 0),
            skipped=result.get("skipped", 0),
            errors=result.get("errors", []),
        )
        if result.get("pruned"):
            print(f"  → pruned {result['pruned']} stale holding lot(s)")
    if closed_preview["new_count"] > 0:
        result = _api("post", f"/import/commit-file/{closed_preview['preview_id']}?accept_risks=true")
        _print_import_summary(
            "Fidelity closed lots",
            inserted=result.get("inserted", 0),
            skipped=result.get("skipped", 0),
            errors=result.get("errors", []),
        )
    cmd_refresh_prices()


def cmd_import_ibkr(file_path: str, member_id: int,
                    exchange_rates: dict[str, float] | None = None,
                    auto_yes: bool = False) -> None:
    """Import IBKR Activity Flex Query Trades CSV (STOCK_US BUY/SELL)."""
    _check_file(file_path, (".csv",))
    from app.importers.ibkr_csv_importer import IBKRTradesImporter

    with open(file_path, "rb") as f:
        csv_bytes = f.read()
    months = set(IBKRTradesImporter.extract_required_month_years(csv_bytes))

    if not months:
        print("No trade rows found in file.")
        return

    with open(file_path, "rb") as f:
        preview = _api(
            "post",
            f"/import/preview-file?source=ibkr&format=csv&member_id={member_id}",
            files={"file": (os.path.basename(file_path), f, "text/csv")},
            data={"user_inputs": json.dumps(exchange_rates or {})},
        )

    if preview["new_count"] == 0:
        print("Nothing to import.")
        return
    result = _commit_import(preview, auto_yes)
    cmd_refresh_prices()
    _print_import_summary(
        "IBKR",
        inserted=result.get("inserted", 0),
        skipped=result.get("skipped", 0),
        errors=[],
    )


# ── Member commands ───────────────────────────────────────────────────────────

def cmd_add_member(pan: str, name: str) -> dict:
    pan = _validate_pan(pan)
    result = _api("post", "/members", json={"pan": pan, "name": name})
    print(f"  → created member: {result['name']} (id={result['id']}, PAN={result['pan']})")
    return result


# ── Add commands ──────────────────────────────────────────────────────────────

def cmd_add_fd(name: str, bank: str, principal: float, rate: float,
               start: str, maturity: str, compounding: str, member_id: int,
               matured: bool = None) -> dict:
    _confirm_typing("FD", bank=bank)
    from datetime import date as _date
    if matured is None:
        matured = _date.fromisoformat(maturity) < _date.today()
    asset = _api("post", "/assets?confirm=true", json={
        "name": name, "asset_type": "FD", "asset_class": "DEBT", "currency": "INR",
        "member_id": member_id,
    })
    asset_id = asset["id"]
    _api("post", f"/assets/{asset_id}/fd-detail?confirm=true", json={
        "bank": bank, "fd_type": "FD",
        "principal_amount": principal,
        "interest_rate_pct": rate,
        "compounding": compounding,
        "start_date": start,
        "maturity_date": maturity,
        "is_matured": matured,
    })
    txn = _api("post", f"/assets/{asset_id}/transactions?confirm=true", json={
        "type": "CONTRIBUTION", "date": start,
        "amount_inr": -principal, "charges_inr": 0.0,
    })
    status = "matured" if matured else "active"
    print(f"✓ FD created: {name} (id={asset_id}) — ₹{principal:,.0f} @ {rate}% until {maturity} [{status}]")
    return txn


def cmd_add_rd(name: str, bank: str, installment: float, rate: float,
               start: str, maturity: str, compounding: str, member_id: int) -> dict:
    _confirm_typing("RD", bank=bank)
    asset = _api("post", "/assets?confirm=true", json={
        "name": name, "asset_type": "RD", "asset_class": "DEBT", "currency": "INR",
        "member_id": member_id,
    })
    asset_id = asset["id"]
    _api("post", f"/assets/{asset_id}/fd-detail?confirm=true", json={
        "bank": bank, "fd_type": "RD",
        "principal_amount": installment,
        "interest_rate_pct": rate,
        "compounding": compounding,
        "start_date": start,
        "maturity_date": maturity,
    })
    txn = _api("post", f"/assets/{asset_id}/transactions?confirm=true", json={
        "type": "CONTRIBUTION", "date": start,
        "amount_inr": -installment, "charges_inr": 0.0,
    })
    print(f"✓ RD created: {name} (id={asset_id}) — ₹{installment:,.0f}/month @ {rate}% until {maturity}")
    return txn


def cmd_add_real_estate(name: str, purchase_amount: float, purchase_date: str,
                        current_value: float, value_date: str, member_id: int) -> dict:
    _confirm_typing("REAL_ESTATE")
    asset = _api("post", "/assets?confirm=true", json={
        "name": name, "asset_type": "REAL_ESTATE", "asset_class": "REAL_ESTATE", "currency": "INR",
        "member_id": member_id,
    })
    asset_id = asset["id"]
    _api("post", f"/assets/{asset_id}/transactions?confirm=true", json={
        "type": "CONTRIBUTION", "date": purchase_date,
        "amount_inr": -purchase_amount, "charges_inr": 0.0,
    })
    val = _api("post", f"/assets/{asset_id}/valuations?confirm=true", json={
        "date": value_date, "value_inr": current_value, "source": "manual",
    })
    print(f"✓ Real estate created: {name} (id={asset_id}) — purchased ₹{purchase_amount:,.0f}, current ₹{current_value:,.0f}")
    return val


def cmd_add_gold(name: str, date: str, units: float, price: float, member_id: int) -> dict:
    _confirm_typing("GOLD")
    asset = _find_or_create_asset(name, "GOLD", "GOLD", member_id, identifier="Gold22k")
    txn = _api("post", f"/assets/{asset['id']}/transactions?confirm=true", json={
        "type": "BUY", "date": date,
        "units": units, "price_per_unit": price,
        "amount_inr": -(units * price), "charges_inr": 0.0,
    })
    print(f"✓ Gold BUY: {units}g × ₹{price:,.2f} = ₹{units * price:,.2f} on {date}")
    return txn


def cmd_add_sgb(name: str, date: str, units: float, price: float, member_id: int) -> dict:
    _confirm_typing("SGB")
    asset = _find_or_create_asset(name, "SGB", "GOLD", member_id)
    txn = _api("post", f"/assets/{asset['id']}/transactions?confirm=true", json={
        "type": "BUY", "date": date,
        "units": units, "price_per_unit": price,
        "amount_inr": -(units * price), "charges_inr": 0.0,
    })
    print(f"✓ SGB BUY: {units} units × ₹{price:,.2f} = ₹{units * price:,.2f} on {date}")
    return txn


def cmd_add_rsu(name: str, date: str, units: float, price: float,
                forex: float, member_id: int,
                notes: str | None = None, identifier: str | None = None) -> dict:
    _confirm_typing("RSU")
    asset = _find_or_create_asset(name, "STOCK_US", "EQUITY", member_id, identifier=identifier)
    amount = -(units * price * forex)
    txn = _api("post", f"/assets/{asset['id']}/transactions?confirm=true", json={
        "type": "VEST", "date": date,
        "units": units, "price_per_unit": price, "forex_rate": forex,
        "amount_inr": amount, "charges_inr": 0.0,
        "notes": notes,
    })
    print(f"✓ RSU VEST: {units} × ${price:.2f} @ ₹{forex} = ₹{abs(amount):,.2f} on {date}")
    return txn


def cmd_add_us_stock(name: str, date: str, units: float, price: float,
                     forex: float, member_id: int, identifier: str | None = None) -> dict:
    _confirm_typing("STOCK_US")
    asset = _find_or_create_asset(name, "STOCK_US", "EQUITY", member_id, identifier=identifier)
    amount = -(units * price * forex)
    txn = _api("post", f"/assets/{asset['id']}/transactions?confirm=true", json={
        "type": "BUY", "date": date,
        "units": units, "price_per_unit": price, "forex_rate": forex,
        "amount_inr": amount, "charges_inr": 0.0,
    })
    print(f"✓ US Stock BUY: {units} × ${price:.2f} @ ₹{forex} = ₹{abs(amount):,.2f} on {date}")
    return txn


def _epf_txn_id(*parts) -> str:
    """Generate a stable EPF txn_id matching the EPF PDF parser convention."""
    raw = "|".join(str(p) for p in parts)
    return "epf_" + hashlib.sha256(raw.encode()).hexdigest()


def cmd_add_epf_contribution(
    asset_name: str,
    month_year: str,
    employee_share: float,
    eps_share: float = 1250.0,
    employer_share: float | None = None,
    employee_interest: float | None = None,
    employer_interest: float | None = None,
    eps_interest: float | None = None,
) -> list:
    """
    Add a monthly EPF contribution (and optionally interest) for one month.

    Creates up to 3 CONTRIBUTION transactions (employee, employer, EPS) and
    up to 3 INTEREST transactions (if interest amounts are provided).
    Transactions are deduplicated via stable txn_ids matching the EPF PDF parser.
    """
    from datetime import date as _date

    # Parse MM/YYYY
    try:
        month_str, year_str = month_year.split("/")
        month, year = int(month_str), int(year_str)
        if not (1 <= month <= 12 and year >= 2000):
            raise ValueError
    except ValueError:
        sys.exit("--month-year must be MM/YYYY (e.g. 03/2026)")

    if employer_share is None:
        employer_share = employee_share - eps_share

    last_day = calendar.monthrange(year, month)[1]
    txn_date = _date(year, month, last_day).isoformat()
    mmyyyy = f"{month:02d}{year}"

    asset = find_asset(asset_name)
    _confirm_typing(asset["asset_type"])
    asset_id = asset["id"]
    member_id = asset.get("member_id")
    if member_id is None:
        member_id = ""

    inserted = 0
    skipped = 0

    def _post_txn(txn_type: str, amount_inr: float, notes: str, txn_id: str):
        nonlocal inserted, skipped
        try:
            _api("post", f"/assets/{asset_id}/transactions?confirm=true", json={
                "type": txn_type,
                "date": txn_date,
                "amount_inr": amount_inr,
                "charges_inr": 0.0,
                "notes": notes,
                "txn_id": txn_id,
            })
            print(f"  + {txn_type} ({notes}): ₹{abs(amount_inr):,.2f}")
            inserted += 1
        except SystemExit as exc:
            msg = str(exc)
            if "409" in msg or "already exists" in msg:
                print(f"  ~ skipped (duplicate): {txn_type} ({notes})")
                skipped += 1
            else:
                raise

    # Contributions (outflows → negative)
    _post_txn("CONTRIBUTION", -employee_share, "Employee Share",
              _epf_txn_id(member_id, "CONTRIB_EMP", mmyyyy, round(employee_share * 100)))
    _post_txn("CONTRIBUTION", -employer_share, "Employer Share",
              _epf_txn_id(member_id, "CONTRIB_ER", mmyyyy, round(employer_share * 100)))
    _post_txn("CONTRIBUTION", -eps_share, "Pension Contribution (EPS)",
              _epf_txn_id(member_id, "CONTRIB_EPS", mmyyyy, round(eps_share * 100)))

    # Interest (inflows → positive), only if provided
    if employee_interest is not None:
        _post_txn("INTEREST", employee_interest, "Employee Interest",
                  _epf_txn_id(member_id, "INTEREST_EMP", txn_date, round(employee_interest * 100)))
    if employer_interest is not None:
        _post_txn("INTEREST", employer_interest, "Employer Interest",
                  _epf_txn_id(member_id, "INTEREST_ER", txn_date, round(employer_interest * 100)))
    if eps_interest is not None:
        _post_txn("INTEREST", eps_interest, "EPS Interest",
                  _epf_txn_id(member_id, "INTEREST_EPS", txn_date, round(eps_interest * 100)))

    print(f"✓ EPF {month_year}: {inserted} inserted, {skipped} skipped")


def cmd_add_valuation(asset_name: str, value: float, date: str) -> dict:
    asset = find_asset(asset_name)
    _confirm_typing(asset["asset_type"], asset.get("identifier"))
    val = _api("post", f"/assets/{asset['id']}/valuations?confirm=true", json={
        "date": date, "value_inr": value, "source": "manual",
    })
    print(f"✓ Valuation added: {asset['name']} → ₹{value:,.0f} on {date}")
    return val


def cmd_add_txn(asset: str, txn_type: str, date: str, amount: float,
                units: float | None = None, price: float | None = None,
                forex: float | None = None, notes: str | None = None) -> dict:
    matched = find_asset(asset)
    _confirm_typing(matched["asset_type"], matched.get("identifier"))
    payload = {
        "type": txn_type, "date": date,
        "amount_inr": amount, "charges_inr": 0.0,
        "notes": notes,
    }
    if units is not None:
        payload["units"] = units
    if price is not None:
        payload["price_per_unit"] = price
    if forex is not None:
        payload["forex_rate"] = forex
    txn = _api("post", f"/assets/{matched['id']}/transactions?confirm=true", json=payload)
    print(f"✓ Transaction added: {matched['name']} — {txn_type} ₹{amount:,.2f} on {date}")
    return txn


# ── Goal commands ─────────────────────────────────────────────────────────────

def cmd_add_goal(name: str, target: float, date: str,
                 assets: list[str] | None = None,
                 notes: str | None = None,
                 assumed_return: float = 12.0) -> dict:
    """Create a goal and optionally assign assets with allocation percentages."""
    # Parse and validate --asset "Name:pct" entries upfront
    allocations: list[tuple[str, int]] = []
    for spec in (assets or []):
        try:
            asset_name, pct_str = spec.rsplit(":", 1)
            pct = int(pct_str)
        except (ValueError, AttributeError):
            sys.exit(f"Invalid --asset format '{spec}'. Use 'AssetName:pct' (e.g. 'HDFC MF:50')")
        if pct % 10 != 0 or not (10 <= pct <= 100):
            sys.exit(f"Allocation % must be a multiple of 10 between 10 and 100, got {pct} for '{asset_name}'")
        allocations.append((asset_name.strip(), pct))

    goal = _api("post", "/goals", json={
        "name": name,
        "target_amount_inr": target,
        "target_date": date,
        "notes": notes,
        "assumed_return_pct": assumed_return,
    })
    print(f"✓ Goal created: {goal['name']} (id={goal['id']}) — ₹{target:,.0f} by {date}")

    for asset_name, pct in allocations:
        asset = find_asset(asset_name)
        try:
            _api("post", f"/goals/{goal['id']}/allocations", json={
                "asset_id": asset["id"],
                "allocation_pct": pct,
            })
            print(f"  + {asset['name']}: {pct}%")
        except SystemExit as exc:
            print(f"  ! Failed to allocate '{asset_name}' {pct}%: {exc}")

    return goal


def cmd_update_goal_allocation(goal_name: str, asset_name: str, pct: int) -> dict:
    """Update the allocation % of an asset within a goal."""
    goal = find_goal(goal_name)
    asset = find_asset(asset_name)
    allocations = _api("get", f"/goals/{goal['id']}/allocations")
    match = next((a for a in allocations if a["asset_id"] == asset["id"]), None)
    if not match:
        sys.exit(f"No allocation found for '{asset['name']}' in goal '{goal['name']}'")
    _api("put", f"/goals/{goal['id']}/allocations/{match['id']}", json={"allocation_pct": pct})
    print(f"✓ Updated: {goal['name']} → {asset['name']}: {pct}%")
    return match


def cmd_remove_goal_allocation(goal_name: str, asset_name: str) -> None:
    """Remove an asset allocation from a goal."""
    goal = find_goal(goal_name)
    asset = find_asset(asset_name)
    allocations = _api("get", f"/goals/{goal['id']}/allocations")
    match = next((a for a in allocations if a["asset_id"] == asset["id"]), None)
    if not match:
        sys.exit(f"No allocation found for '{asset['name']}' in goal '{goal['name']}'")
    _api("delete", f"/goals/{goal['id']}/allocations/{match['id']}")
    print(f"✓ Removed: '{asset['name']}' from goal '{goal['name']}'")


def cmd_delete_goal(name: str) -> None:
    """Delete a goal and all its allocations."""
    goal = find_goal(name)
    _api("delete", f"/goals/{goal['id']}")
    print(f"✓ Goal deleted: {goal['name']} (id={goal['id']})")


# ── Utility commands ──────────────────────────────────────────────────────────

def cmd_list_assets() -> list:
    assets = _api("get", "/assets")
    print(f"{'ID':<5} {'Name':<35} {'Type':<15} {'Active'}")
    print("─" * 65)
    for a in sorted(assets, key=lambda x: x["name"]):
        active = "✓" if a["is_active"] else "✗"
        print(f"{a['id']:<5} {a['name']:<35} {a['asset_type']:<15} {active}")
    return assets


def cmd_fetch_corp_actions(asset_id: int | None = None) -> dict:
    if asset_id is not None:
        result = _api("post", f"/corp-actions/fetch-asset/{asset_id}")
        print(f"✓ Corp actions for asset {asset_id}: "
              f"bonus={result.get('bonus_created', 0)}, "
              f"split={result.get('split_applied', 0)}, "
              f"dividend={result.get('dividend_created', 0)}, "
              f"dividends corrected={result.get('dividend_updated', 0)}")
    else:
        result = _api("post", "/corp-actions/fetch-all")
        print(f"✓ Corp actions (all stocks): "
              f"bonus={result.get('bonus_created', 0)}, "
              f"split={result.get('split_applied', 0)}, "
              f"dividend={result.get('dividend_created', 0)}, "
              f"dividends corrected={result.get('dividend_updated', 0)}")
    return result


def cmd_refresh_prices() -> dict:
    result = _api("post", "/prices/refresh-all")
    print("✓ Price refresh triggered")
    return result


def cmd_snapshot() -> dict:
    result = _api("post", "/snapshots/take")
    print(f"✓ Snapshot taken: {result.get('date')} — ₹{result.get('total_value_inr', 0):,.2f}")
    return result


def _itr_member_id(pan: str) -> int:
    """Look up an existing member by PAN (never creates one — read paths)."""
    pan = _validate_pan(pan)
    for m in _api("get", "/members"):
        if m["pan"].upper() == pan.upper():
            return m["id"]
    sys.exit(
        f"No member with PAN '{pan}'.\n"
        f"  → Run: python cli.py add-member --pan {pan} --member-name \"Your Name\""
    )


def _itr_lookup(pan: str, fy: str) -> tuple[int, int]:
    """(member_id, return_id) for an existing PAN + FY, or exit with a hint."""
    member_id = _itr_member_id(pan)
    returns = _api("get", "/itr/returns", params={"member_id": member_id})["returns"]
    record = next((r for r in reversed(returns) if r["fy_label"] == fy), None)      # a revision comes after the first
    if record is None:
        sys.exit(
            f"No ITR return for PAN {pan} / FY {fy}.\n"
            f"  → Run: python cli.py itr prepare --pan {pan} --fy {fy}"
        )
    return member_id, record["id"]


def _itr_write_json(return_id: int, out: str) -> None:
    r = requests.get(f"{BASE}/api/itr/returns/{return_id}/json")
    if not r.ok:
        sys.exit(f"API error {r.status_code}: {r.text}")
    with open(out, "w") as fh:
        fh.write(r.text)
    print(f"✓ Wrote {out} — import it with the Common Offline Utility "
          f"(offline import; do NOT upload the JSON to the portal).")


def cmd_itr_prepare(pan: str, fy: str, member_name: str | None = None) -> dict:
    """Create (or return) the ITR return for a member + FY."""
    member_id = resolve_or_create_member(pan, member_name)
    result = _api("post", "/itr/returns", json={"member_id": member_id, "fy": fy})
    print(f"✓ Prepared ITR return {result['id']} — FY {result['fy_label']} "
          f"(AY {result['ay_label']}, status={result['status']})")
    return result


def cmd_itr_list(pan: str) -> list:
    member_id = _itr_member_id(pan)
    returns = _api("get", "/itr/returns", params={"member_id": member_id})["returns"]
    print(f"{'ID':<5} {'FY':<9} {'AY':<9} {'Form':<6} {'Status':<11} Schema")
    print("─" * 62)
    for r in returns:
        print(f"{r['id']:<5} {r['fy_label']:<9} {r['ay_label']:<9} "
              f"{r.get('form_type') or '-':<6} {r['status']:<11} {r.get('schema_version') or '-'}")
    return returns


def cmd_itr_form16(pan: str, fy: str, file_path: str) -> dict:
    """Parse a Form 16 PDF and merge it into the return's input document."""
    _, return_id = _itr_lookup(pan, fy)
    with open(file_path, "rb") as fh:
        files = {"file": (os.path.basename(file_path), fh, "application/pdf")}
        result = _api("post", f"/itr/returns/{return_id}/form16", files=files)
    employers = len(result["input"]["salary"])
    print(f"✓ Attached Form 16 to return {return_id} — {employers} employer(s) on file")
    for warning in result.get("warnings") or []:
        print(f"  ⚠ {warning}")
    return result


def cmd_itr_import_filed(pan: str, file_path: str) -> dict:
    """Import an officially filed JSON; its details and losses seed later years."""
    member_id = _itr_member_id(pan)
    with open(file_path, "rb") as fh:
        result = _api("post", "/itr/filed", params={"member_id": member_id},
                      files={"file": (os.path.basename(file_path), fh, "application/json")})
    print(f"✓ Imported the filed return for AY {result['ay_label']}")
    for warning in result.get("warnings") or []:
        print(f"  ⚠ {warning}")
    return result


def cmd_itr_prefill(pan: str, fy: str, file_path: str) -> dict:
    """Fill the return from the tax department's pre-filled JSON."""
    _, return_id = _itr_lookup(pan, fy)
    with open(file_path, "rb") as fh:
        result = _api("post", f"/itr/returns/{return_id}/prefill",
                      files={"file": (os.path.basename(file_path), fh, "application/json")})
    print(f"✓ Read the pre-filled file into return {return_id}")
    for warning in result.get("warnings") or []:
        print(f"  ⚠ {warning}")
    return result


def cmd_itr_revise(pan: str, fy: str) -> dict:
    """Start a revised return as a copy of the filed one."""
    _, return_id = _itr_lookup(pan, fy)
    result = _api("post", f"/itr/returns/{return_id}/revise")
    print(f"✓ Return {result['id']} revises the filed one, which stays as it is")
    return result


def cmd_itr_check(pan: str, fy: str) -> dict:
    """List what is still missing from a return."""
    _, return_id = _itr_lookup(pan, fy)
    result = _api("get", f"/itr/returns/{return_id}/readiness")
    print("✓ Nothing is missing" if result["ready"] else "Still missing:")
    for item in result["missing"]:
        print(f"  • {item}")
    for item in result.get("suggestions") or []:
        print(f"  Recommended: {item}")
    if result["sold"]:
        print("  Sales on record: " + ", ".join(result["sold"]))
    return result


def cmd_itr_assemble(pan: str, fy: str) -> dict:
    """Assemble the draft from the portfolio gains + the return input."""
    _, return_id = _itr_lookup(pan, fy)
    draft = _api("post", f"/itr/returns/{return_id}/assemble")
    tax = draft.get("tax") or {}
    print(f"✓ Assembled return {return_id} — form={draft['form']}, "
          f"income ₹{tax.get('normal_income', 0):,.0f}, "
          f"tax ₹{tax.get('total_tax_inr', 0):,.0f}")
    comparison = draft.get("regime_comparison") or {}
    if comparison.get("better"):
        new_tax = (comparison.get("new") or {}).get("total_tax_inr", 0)
        old_tax = (comparison.get("old") or {}).get("total_tax_inr", 0)
        print(f"  regime: {comparison['better']} cheaper — new ₹{new_tax:,.0f} vs "
              f"old ₹{old_tax:,.0f} (saves ₹{comparison.get('saving_inr', 0):,.0f})")
    for row in draft.get("comparison") or []:
        if row["open"]:
            print(f"  ≠ {row['label']}: return ₹{row['used']:,.0f}, department ₹{row['theirs']:,.0f}")
    for warning in draft.get("warnings") or []:
        print(f"  ⚠ {warning}")
    return draft


def cmd_itr_generate(pan: str, fy: str, out: str | None = None, confirm: bool = False) -> dict:
    """Generate + validate the ITR JSON; optionally write it to a file."""
    _, return_id = _itr_lookup(pan, fy)
    result = _api("post", f"/itr/returns/{return_id}/generate", params={"confirm": "true"} if confirm else {})
    print(
        f"✓ ITR JSON generated — return {return_id}, status={result.get('status')}, "
        f"schema={result.get('schema_version')}"
    )
    if out:
        _itr_write_json(return_id, out)
    return result


def cmd_itr_download(pan: str, fy: str, out: str) -> None:
    """Write the already-generated ITR JSON to a file."""
    _, return_id = _itr_lookup(pan, fy)
    _itr_write_json(return_id, out)


def _day(typed: str) -> str:
    """DD-MM-YYYY as typed, to the API's YYYY-MM-DD."""
    try:
        return datetime.strptime(typed, "%d-%m-%Y").date().isoformat()
    except ValueError:
        sys.exit("Birth dates must look like 31-12-1980.")


def cmd_inbox_setup() -> None:
    """Ask for the mailbox details. Secrets are typed hidden and kept in the Keychain by the server."""
    url = urlparse(BASE)
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
        sys.exit("Passwords are only sent to this computer or over https. Check PORTFOLIO_API.")
    saved = _api("get", "/inbox/settings")
    print("Press Enter to keep a saved value or skip.\n")

    def keep(is_set) -> str:
        return " [saved]" if is_set else ""

    body = {
        "address": input(f"Gmail address that receives the statements{keep(saved['address'])}: ").strip(),
        "app_password": getpass.getpass(f"App password for it, 16 letters{keep(saved['app_password_set'])}: ").strip(),
        "cams_password": getpass.getpass(f"Password you choose on the CAMS form{keep(saved['cams_password_set'])}: ").strip(),
    }
    births, addresses = {}, {}
    for m in _api("get", "/members"):
        typed = input(f"Birth date of {m['name']}, DD-MM-YYYY{keep(m['id'] in saved['members_with_birth_date'])}: ").strip()
        if typed:
            births[str(m["id"])] = _day(typed)
        known = ", ".join(saved["member_addresses"].get(str(m["id"]), []))
        typed = input(f"Email addresses {m['name']} forwards statements from, separated by commas"
                      f"{f' [{known}]' if known else ''}: ")
        if typed.strip():
            addresses[str(m["id"])] = [a.strip() for a in typed.split(",") if a.strip()]
    body = {k: v for k, v in {**body, "birth_dates": births, "member_addresses": addresses}.items() if v}
    if body:
        _api("put", "/inbox/settings", json=body)
        print("Saved.")
    cmd_inbox_test()


def cmd_inbox_test() -> dict:
    result = _api("post", "/inbox/test")
    if result["ok"]:
        print(f"Connected. Messages not read yet: {result['unprocessed']}")
    else:
        print(f"Not connected: {result['reason']}")
    return result


def cmd_inbox_list() -> list:
    messages = _api("get", "/inbox/messages")
    for m in messages:
        signed = ", ".join(m["dkim_domains"]) or "NOT VERIFIED"
        print(f"{(m['received_at'] or '')[:10]:10}  {m['sender']}  (signed by: {signed})\n            {m['subject']}")
    print(f"{len(messages)} message(s) not read yet")
    return messages


def cmd_inbox_identify() -> list:
    names = {m["id"]: m["name"] for m in _api("get", "/members")}
    messages = _api("post", "/inbox/identify")
    for m in messages:
        for f in m["files"]:
            who = names.get(f["member_id"], "?")
            print(f"{f['status']:9}  {f['kind'] or '?':15}  {who:12}  {f['filename']}" + (f"\n           {f['reason']}" if f["reason"] else ""))
    print(f"{sum(m['status'] == 'ignored' for m in messages)} other email(s) ignored. Nothing was saved.")
    return messages


def _print_inbox_file(f: dict, names: dict, dry_run: bool = False) -> None:
    status = {"saved": "would save"}.get(f["status"], f["status"]) if dry_run else f["status"]
    number = f"#{f['id']} " if f["id"] else ""
    print(f"{status:10}  {f['kind'] or '?':15}  {names.get(f['member_id'], '?'):12}  {number}{f['filename']}"
          f"  (new: {f['added']}, already there: {f['matched']})")
    for reason in f["reasons"]:
        print(f"            - {reason}")


def cmd_inbox_check(dry_run: bool = False) -> dict:
    names = {m["id"]: m["name"] for m in _api("get", "/members")}
    result = _api("post", f"/inbox/check?dry_run={str(dry_run).lower()}")
    for f in result["files"]:
        _print_inbox_file(f, names, dry_run)
    print(f"{result['ignored']} other email(s) ignored." + (" Dry run: nothing was saved." if dry_run else ""))
    if not dry_run and any(f["status"] == "waiting" for f in result["files"]):
        print("Waiting files: fintrack inbox approve <number>, or fintrack inbox dismiss <number>")
    return result


def cmd_inbox_waiting() -> list:
    names = {m["id"]: m["name"] for m in _api("get", "/members")}
    files = _api("get", "/inbox/files?status=waiting")
    for f in files:
        _print_inbox_file(f, names)
    print(f"{len(files)} file(s) waiting")
    return files


def cmd_inbox_settle(action: str, file_id: int, pan: str | None = None) -> dict:
    query = f"?member_id={resolve_or_create_member(pan)}" if pan else ""
    f = _api("post", f"/inbox/files/{file_id}/{action}{query}")
    print(f"{f['filename']}: {f['status']}")
    return f


def cmd_backup(folder: str | None = None):
    import backup as _backup
    _backup.backup_to_drive(folder_name=folder)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _check_file(path: str, allowed_exts: tuple[str, ...] | None = None):
    if not os.path.isfile(path):
        sys.exit(f"File not found: {path}")
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        sys.exit(f"Cannot read file {path}: {exc}")
    if size == 0:
        sys.exit(f"File is empty: {path}")
    if allowed_exts:
        ext = os.path.splitext(path)[1].lower()
        if ext not in allowed_exts:
            sys.exit(f"Unexpected file extension '{ext or '(none)'}' for {path}. Expected one of: {', '.join(allowed_exts)}")


def _parse_exchange_rates_json(raw: str | None) -> dict[str, float] | None:
    """Parse --exchange-rates JSON flag value. Exits on invalid JSON."""
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        sys.exit(f"Invalid --exchange-rates JSON: {exc}")
    if not isinstance(parsed, dict) or not parsed:
        sys.exit("--exchange-rates must be a non-empty JSON object, e.g. '{\"2025-03\": 86.5}'")
    rates: dict[str, float] = {}
    for month, rate in parsed.items():
        try:
            rate_f = float(rate)
        except (TypeError, ValueError):
            sys.exit(f"Invalid rate for month '{month}': {rate!r} (must be a number)")
        if rate_f <= 0:
            sys.exit(f"Invalid rate for month '{month}': {rate!r} (must be positive)")
        rates[str(month)] = rate_f
    return rates


def _print_import_summary(label: str, inserted: int, skipped: int, errors: list | None = None):
    print(f"✓ {label}: {inserted} inserted, {skipped} skipped"
          + (f", {len(errors)} errors" if errors else ""))


# ── Argument parser ───────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Portfolio CLI — manage financial tracker data via the REST API.",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # ── import ────────────────────────────────────────────────────────────────
    p_import = sub.add_parser("import", help="Import data from a PDF or CSV file")
    import_sub = p_import.add_subparsers(dest="source", metavar="SOURCE")

    yes = "Save without the first question; risks are still asked about"
    for src in ("ppf", "epf", "cas", "nps"):
        s = import_sub.add_parser(src, help=f"Import {src.upper()} file")
        s.add_argument("--yes", dest="auto_yes", action="store_true", help=yes)
        s.add_argument("file", help="Path to the file")
        s.add_argument("--pan", required=True, help="PAN of the member (e.g. ABCDE1234F)")
        s.add_argument("--member-name", dest="member_name", default=None,
                       help="Member display name — only used when creating a new member")

    s = import_sub.add_parser("zerodha", help="Import Zerodha tradebook CSV")
    s.add_argument("--yes", dest="auto_yes", action="store_true", help=yes)
    s.add_argument("file", help="Path to CSV")
    s.add_argument("--pan", required=True, help="PAN of the member")
    s.add_argument("--member-name", dest="member_name", default=None,
                   help="Member display name — only used when creating a new member")

    s = import_sub.add_parser("fidelity-lots", help="Import Fidelity open-lots + closed-lots CSVs (USD export)")
    s.add_argument("--open", required=True, help="Path to open lots CSV (holdings snapshot)")
    s.add_argument("--closed", required=True, help="Path to closed lots CSV (sale history)")
    s.add_argument("--ticker", default=None, help="Ticker symbol, e.g. AMZN (prompts if omitted)")
    s.add_argument("--pan", required=True, help="PAN of the member")
    s.add_argument("--member-name", dest="member_name", default=None,
                   help="Member display name — only used when creating a new member")
    s.add_argument("--exchange-rates", dest="exchange_rates", default=None,
                   help="JSON map of YYYY-MM → USD/INR rate, e.g. '{\"2025-03\": 86.5}' (default: SBI's rate)")
    s.add_argument("--yes", dest="auto_yes", action="store_true",
                   help="Save without the first question; risks are still asked about")

    s = import_sub.add_parser("ibkr", help="Import IBKR Activity Flex Query Trades CSV")
    s.add_argument("file", help="Path to CSV file")
    s.add_argument("--pan", required=True, help="PAN of the member")
    s.add_argument("--member-name", dest="member_name", default=None,
                   help="Member display name — only used when creating a new member")
    s.add_argument("--exchange-rates", dest="exchange_rates", default=None,
                   help="JSON map of YYYY-MM → USD/INR rate, e.g. '{\"2026-05\": 86.0}' (default: SBI's rate)")
    s.add_argument("--yes", dest="auto_yes", action="store_true",
                   help="Save without the first question; risks are still asked about")

    # ── add ───────────────────────────────────────────────────────────────────
    p_add = sub.add_parser("add", help="Add an asset or transaction manually")
    add_sub = p_add.add_subparsers(dest="kind", metavar="KIND")

    # add fd
    p_fd = add_sub.add_parser("fd", help="Add a Fixed Deposit")
    p_fd.add_argument("--name", required=True)
    p_fd.add_argument("--bank", required=True)
    p_fd.add_argument("--principal", type=float, required=True, help="Principal amount in INR")
    p_fd.add_argument("--rate", type=float, required=True, help="Annual interest rate %")
    p_fd.add_argument("--start", required=True, help="Start date YYYY-MM-DD")
    p_fd.add_argument("--maturity", required=True, help="Maturity date YYYY-MM-DD")
    p_fd.add_argument("--compounding", default="QUARTERLY",
                      choices=["MONTHLY", "QUARTERLY", "HALF_YEARLY", "YEARLY"])
    p_fd.add_argument("--matured", action="store_true", default=None,
                      help="Mark as matured (auto-detected from maturity date if omitted)")
    p_fd.add_argument("--pan", required=True, help="PAN of the member")
    p_fd.add_argument("--member-name", dest="member_name", default=None,
                      help="Member display name — only used when creating a new member")

    # add rd
    p_rd = add_sub.add_parser("rd", help="Add a Recurring Deposit")
    p_rd.add_argument("--name", required=True)
    p_rd.add_argument("--bank", required=True)
    p_rd.add_argument("--installment", type=float, required=True, help="Monthly installment in INR")
    p_rd.add_argument("--rate", type=float, required=True, help="Annual interest rate %")
    p_rd.add_argument("--start", required=True, help="Start date YYYY-MM-DD")
    p_rd.add_argument("--maturity", required=True, help="Maturity date YYYY-MM-DD")
    p_rd.add_argument("--compounding", default="QUARTERLY",
                      choices=["MONTHLY", "QUARTERLY", "HALF_YEARLY", "YEARLY"])
    p_rd.add_argument("--pan", required=True, help="PAN of the member")
    p_rd.add_argument("--member-name", dest="member_name", default=None,
                      help="Member display name — only used when creating a new member")

    # add real-estate
    p_re = add_sub.add_parser("real-estate", help="Add a real estate property")
    p_re.add_argument("--name", required=True)
    p_re.add_argument("--purchase-amount", type=float, required=True, help="Purchase price in INR")
    p_re.add_argument("--purchase-date", required=True, help="Purchase date YYYY-MM-DD")
    p_re.add_argument("--current-value", type=float, required=True, help="Current market value in INR")
    p_re.add_argument("--value-date", required=True, help="Date of current value estimate YYYY-MM-DD")
    p_re.add_argument("--pan", required=True, help="PAN of the member")
    p_re.add_argument("--member-name", dest="member_name", default=None,
                      help="Member display name — only used when creating a new member")

    # add gold
    p_gold = add_sub.add_parser("gold", help="Add a gold purchase")
    p_gold.add_argument("--name", required=True)
    p_gold.add_argument("--date", required=True, help="Purchase date YYYY-MM-DD")
    p_gold.add_argument("--units", type=float, required=True, help="Grams purchased")
    p_gold.add_argument("--price", type=float, required=True, help="Price per gram in INR")
    p_gold.add_argument("--pan", required=True, help="PAN of the member")
    p_gold.add_argument("--member-name", dest="member_name", default=None,
                        help="Member display name — only used when creating a new member")

    # add sgb
    p_sgb = add_sub.add_parser("sgb", help="Add a Sovereign Gold Bond purchase")
    p_sgb.add_argument("--name", required=True)
    p_sgb.add_argument("--date", required=True, help="Purchase date YYYY-MM-DD")
    p_sgb.add_argument("--units", type=float, required=True, help="Units (bonds) purchased")
    p_sgb.add_argument("--price", type=float, required=True, help="Price per unit in INR")
    p_sgb.add_argument("--pan", required=True, help="PAN of the member")
    p_sgb.add_argument("--member-name", dest="member_name", default=None,
                       help="Member display name — only used when creating a new member")

    # add rsu
    p_rsu = add_sub.add_parser("rsu", help="Add an RSU vest event")
    p_rsu.add_argument("--name", required=True, help="Asset name (e.g. 'AMZN RSU')")
    p_rsu.add_argument("--identifier", help="Stock ticker (e.g. AMZN)")
    p_rsu.add_argument("--date", required=True, help="Vest date YYYY-MM-DD")
    p_rsu.add_argument("--units", type=float, required=True, help="Shares vested")
    p_rsu.add_argument("--price", type=float, required=True, help="Price per share in USD")
    p_rsu.add_argument("--forex", type=float, required=True, help="USD/INR rate on vest date")
    p_rsu.add_argument("--notes", help="e.g. 'Perquisite tax: ₹1,23,000'")
    p_rsu.add_argument("--pan", required=True, help="PAN of the member")
    p_rsu.add_argument("--member-name", dest="member_name", default=None,
                       help="Member display name — only used when creating a new member")

    # add us-stock
    p_us = add_sub.add_parser("us-stock", help="Add a US stock purchase")
    p_us.add_argument("--name", required=True)
    p_us.add_argument("--identifier", help="Ticker symbol")
    p_us.add_argument("--date", required=True, help="Purchase date YYYY-MM-DD")
    p_us.add_argument("--units", type=float, required=True)
    p_us.add_argument("--price", type=float, required=True, help="Price per share in USD")
    p_us.add_argument("--forex", type=float, required=True, help="USD/INR rate")
    p_us.add_argument("--pan", required=True, help="PAN of the member")
    p_us.add_argument("--member-name", dest="member_name", default=None,
                      help="Member display name — only used when creating a new member")

    # add epf-contribution
    p_epf = add_sub.add_parser("epf-contribution", help="Add a monthly EPF contribution (post initial PDF import)")
    p_epf.add_argument("--asset", required=True, help="EPF asset name (fuzzy matched)")
    p_epf.add_argument("--month-year", required=True, dest="month_year",
                       metavar="MM/YYYY", help="Contribution month and year (e.g. 03/2026)")
    p_epf.add_argument("--employee-share", type=float, required=True, dest="employee_share",
                       help="Employee EPF contribution in INR")
    p_epf.add_argument("--eps-share", type=float, default=1250.0, dest="eps_share",
                       help="EPS (pension) contribution in INR (default: 1250)")
    p_epf.add_argument("--employer-share", type=float, default=None, dest="employer_share",
                       help="Employer EPF contribution in INR (default: employee-share minus eps-share)")
    p_epf.add_argument("--employee-interest", type=float, default=None, dest="employee_interest",
                       help="Employee interest in INR (optional)")
    p_epf.add_argument("--employer-interest", type=float, default=None, dest="employer_interest",
                       help="Employer interest in INR (optional)")
    p_epf.add_argument("--eps-interest", type=float, default=None, dest="eps_interest",
                       help="EPS interest in INR (optional)")

    # add goal
    p_goal = add_sub.add_parser("goal", help="Create a goal and optionally assign assets")
    p_goal.add_argument("--name", required=True, help="Goal name")
    p_goal.add_argument("--target", type=float, required=True, help="Target corpus in INR")
    p_goal.add_argument("--date", required=True, help="Target date YYYY-MM-DD")
    p_goal.add_argument("--asset", action="append", dest="assets", metavar="NAME:PCT",
                        help="Asset allocation in 'Name:pct' format; repeatable (e.g. 'HDFC MF:50')")
    p_goal.add_argument("--notes", help="Optional notes")
    p_goal.add_argument("--assumed-return", type=float, default=12.0, dest="assumed_return",
                        help="Expected annual return %% (default: 12.0)")

    # add valuation
    p_val = add_sub.add_parser("valuation", help="Add a manual valuation to an existing asset")
    p_val.add_argument("--asset", required=True, help="Asset name (fuzzy matched)")
    p_val.add_argument("--value", type=float, required=True, help="Current value in INR")
    p_val.add_argument("--date", required=True, help="Valuation date YYYY-MM-DD")

    # add txn
    p_txn = add_sub.add_parser("txn", help="Add a generic transaction to an existing asset")
    p_txn.add_argument("--asset", required=True, help="Asset name (fuzzy matched)")
    p_txn.add_argument("--type", dest="txn_type", required=True,
                        choices=["BUY", "SELL", "SIP", "REDEMPTION", "DIVIDEND", "INTEREST",
                                 "CONTRIBUTION", "WITHDRAWAL", "VEST", "TRANSFER", "BONUS", "SPLIT"])
    p_txn.add_argument("--date", required=True, help="Transaction date YYYY-MM-DD")
    p_txn.add_argument("--amount", type=float, required=True,
                        help="Amount in INR (negative = outflow, positive = inflow)")
    p_txn.add_argument("--units", type=float)
    p_txn.add_argument("--price", type=float, help="Price per unit")
    p_txn.add_argument("--forex", type=float, help="Forex rate (for USD assets)")
    p_txn.add_argument("--notes")

    # ── add-member ────────────────────────────────────────────────────────────
    p_am = sub.add_parser("add-member", help="Register a household member by PAN")
    p_am.add_argument("--pan", required=True, help="PAN card number (e.g. ABCDE1234F)")
    p_am.add_argument("--member-name", dest="member_name", required=True,
                      help="Display name for the member")

    # ── list ──────────────────────────────────────────────────────────────────
    p_list = sub.add_parser("list", help="List resources")
    list_sub = p_list.add_subparsers(dest="resource", metavar="RESOURCE")
    list_sub.add_parser("assets", help="List all assets")

    # ── update ────────────────────────────────────────────────────────────────
    p_update = sub.add_parser("update", help="Update an existing resource")
    update_sub = p_update.add_subparsers(dest="kind", metavar="KIND")

    p_update_ga = update_sub.add_parser("goal-allocation", help="Update an asset's allocation % within a goal")
    p_update_ga.add_argument("--goal", required=True, help="Goal name (fuzzy matched)")
    p_update_ga.add_argument("--asset", required=True, help="Asset name (fuzzy matched)")
    p_update_ga.add_argument("--pct", type=int, required=True, help="New allocation % (multiple of 10)")

    # ── remove ────────────────────────────────────────────────────────────────
    p_remove = sub.add_parser("remove", help="Remove an allocation or other resource")
    remove_sub = p_remove.add_subparsers(dest="kind", metavar="KIND")

    p_remove_ga = remove_sub.add_parser("goal-allocation", help="Remove an asset from a goal")
    p_remove_ga.add_argument("--goal", required=True, help="Goal name (fuzzy matched)")
    p_remove_ga.add_argument("--asset", required=True, help="Asset name (fuzzy matched)")

    # ── delete ────────────────────────────────────────────────────────────────
    p_delete = sub.add_parser("delete", help="Delete a resource")
    delete_sub = p_delete.add_subparsers(dest="kind", metavar="KIND")

    p_delete_goal = delete_sub.add_parser("goal", help="Delete a goal and all its allocations")
    p_delete_goal.add_argument("--name", required=True, help="Goal name (fuzzy matched)")

    # ── utilities ─────────────────────────────────────────────────────────────
    sub.add_parser("quick-start", help="Interactive first-time setup wizard")
    sub.add_parser("refresh-prices", help="Trigger price refresh for all assets")
    sub.add_parser("snapshot", help="Take a portfolio snapshot now")
    p_backup = sub.add_parser("backup", help="Backup DB to Google Drive")
    p_backup.add_argument(
        "--folder",
        default=None,
        help="Drive folder name (overrides GOOGLE_DRIVE_BACKUP_FOLDER env var)",
    )

    # ── fetch-corp-actions ────────────────────────────────────────────────────
    p_corp = sub.add_parser("fetch-corp-actions",
                            help="Fetch and apply NSE corporate actions (bonus/split/dividend)")
    p_corp.add_argument("--asset-id", type=int, default=None, dest="asset_id",
                        help="Specific asset ID; omit to process all STOCK_IN assets")

    # ── itr ───────────────────────────────────────────────────────────────────
    p_inbox = sub.add_parser("inbox", help="Statements mailbox: setup, connection test, unread list")
    inbox_sub = p_inbox.add_subparsers(dest="inbox_command", required=True)
    inbox_sub.add_parser("setup", help="Enter the mailbox and statement passwords (kept in the Keychain)")
    inbox_sub.add_parser("test", help="Check that the mailbox can be read")
    inbox_sub.add_parser("identify", help="Open waiting statements and say what and whose they are; saves nothing")
    p_check = inbox_sub.add_parser("check", help="Import waiting statements; anything doubtful waits for you")
    p_check.add_argument("--dry-run", action="store_true", help="Say what would happen and save nothing")
    inbox_sub.add_parser("waiting", help="List files waiting for a decision, and why")
    p_approve = inbox_sub.add_parser("approve", help="Save a waiting file in spite of its reasons")
    p_approve.add_argument("file_id", type=int)
    p_approve.add_argument("--pan", help="Whose file it is, when the tracker could not tell")
    p_dismiss = inbox_sub.add_parser("dismiss", help="Finish with a waiting file without saving it")
    p_dismiss.add_argument("file_id", type=int)
    inbox_sub.add_parser("list", help="List messages not processed yet, and who signed them")

    p_itr = sub.add_parser("itr", help="ITR preparation (per PAN, per assessment year)")
    itr_sub = p_itr.add_subparsers(dest="itr_action")

    def _itr_pan_fy(p):
        p.add_argument("--pan", required=True, help="Member PAN (e.g. ABCPE1234F)")
        p.add_argument("--fy", required=True, help="Financial year (e.g. 2025-26)")

    s_itr_prep = itr_sub.add_parser("prepare", help="Create (or fetch) a PAN's return for a FY")
    _itr_pan_fy(s_itr_prep)
    s_itr_prep.add_argument("--member-name", default=None, dest="member_name",
                            help="Name to use if the member does not exist yet")

    s_itr_list = itr_sub.add_parser("list", help="List a member's ITR returns")
    s_itr_list.add_argument("--pan", required=True, help="Member PAN")

    s_itr_f16 = itr_sub.add_parser("form16", help="Parse a Form 16 PDF and merge it in")
    _itr_pan_fy(s_itr_f16)
    s_itr_f16.add_argument("--file", required=True, help="Path to the Form 16 PDF")

    s_itr_filed = itr_sub.add_parser("import-filed", help="Import a filed return's JSON")
    s_itr_filed.add_argument("--pan", required=True, help="Member PAN")
    s_itr_filed.add_argument("--file", required=True, help="Path to the filed ITR JSON")

    s_itr_pre = itr_sub.add_parser("prefill", help="Fill the return from the department's pre-filled JSON")
    _itr_pan_fy(s_itr_pre)
    s_itr_pre.add_argument("--file", required=True, help="Path to the pre-filled JSON")

    s_itr_rev = itr_sub.add_parser("revise", help="Start a revised return as a copy of the filed one")
    _itr_pan_fy(s_itr_rev)

    s_itr_chk = itr_sub.add_parser("check", help="List what is still missing from a return")
    _itr_pan_fy(s_itr_chk)

    s_itr_asm = itr_sub.add_parser("assemble",
                                   help="Assemble the draft from portfolio gains + input")
    _itr_pan_fy(s_itr_asm)

    s_itr_gen = itr_sub.add_parser(
        "generate", help="Generate + validate the ITR JSON; optionally write it to a file"
    )
    _itr_pan_fy(s_itr_gen)
    s_itr_gen.add_argument("--confirm", action="store_true",
                           help="Make the file although figures differ from the department's")
    s_itr_gen.add_argument("--out", default=None,
                           help="Write the generated JSON to this file (import into the "
                                "Common Offline Utility; do NOT upload it to the portal)")

    s_itr_dl = itr_sub.add_parser("download", help="Write the already-generated JSON to a file")
    _itr_pan_fy(s_itr_dl)
    s_itr_dl.add_argument("--out", required=True, help="Destination file path")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "import":
        if not args.source:
            parser.parse_args(["import", "--help"])
            return
        member_id = resolve_or_create_member(args.pan, args.member_name)
        if args.source == "ppf":
            cmd_import_ppf(args.file, member_id, args.auto_yes)
        elif args.source == "epf":
            cmd_import_epf(args.file, member_id, args.auto_yes)
        elif args.source == "cas":
            cmd_import_cas(args.file, member_id, args.auto_yes)
        elif args.source == "nps":
            cmd_import_nps(args.file, member_id, args.auto_yes)
        elif args.source == "zerodha":
            cmd_import_broker_csv(args.file, broker="zerodha", member_id=member_id, auto_yes=args.auto_yes)
        elif args.source == "fidelity-lots":
            cmd_import_fidelity_lots(args.open, args.closed, member_id,
                                     ticker=args.ticker,
                                     exchange_rates=_parse_exchange_rates_json(args.exchange_rates),
                                     auto_yes=args.auto_yes)
        elif args.source == "ibkr":
            cmd_import_ibkr(args.file, member_id,
                            exchange_rates=_parse_exchange_rates_json(args.exchange_rates),
                            auto_yes=args.auto_yes)

    elif args.command == "inbox":
        {"check": lambda: cmd_inbox_check(args.dry_run), "waiting": cmd_inbox_waiting,
         "approve": lambda: cmd_inbox_settle("approve", args.file_id, args.pan),
         "dismiss": lambda: cmd_inbox_settle("dismiss", args.file_id), "setup": cmd_inbox_setup, "test": cmd_inbox_test, "list": cmd_inbox_list,
         "identify": cmd_inbox_identify}[args.inbox_command]()

    elif args.command == "add-member":
        cmd_add_member(args.pan, args.member_name)

    elif args.command == "add":
        if not args.kind:
            parser.parse_args(["add", "--help"])
            return
        if args.kind == "fd":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_fd(args.name, args.bank, args.principal, args.rate,
                       args.start, args.maturity, args.compounding, member_id, args.matured)
        elif args.kind == "rd":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_rd(args.name, args.bank, args.installment, args.rate,
                       args.start, args.maturity, args.compounding, member_id)
        elif args.kind == "real-estate":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_real_estate(args.name, args.purchase_amount, args.purchase_date,
                                args.current_value, args.value_date, member_id)
        elif args.kind == "gold":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_gold(args.name, args.date, args.units, args.price, member_id)
        elif args.kind == "sgb":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_sgb(args.name, args.date, args.units, args.price, member_id)
        elif args.kind == "rsu":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_rsu(args.name, args.date, args.units, args.price, args.forex,
                        member_id, notes=args.notes, identifier=args.identifier)
        elif args.kind == "us-stock":
            member_id = resolve_or_create_member(args.pan, args.member_name)
            cmd_add_us_stock(args.name, args.date, args.units, args.price, args.forex,
                             member_id, identifier=args.identifier)
        elif args.kind == "epf-contribution":
            cmd_add_epf_contribution(
                args.asset, args.month_year, args.employee_share,
                eps_share=args.eps_share,
                employer_share=args.employer_share,
                employee_interest=args.employee_interest,
                employer_interest=args.employer_interest,
                eps_interest=args.eps_interest,
            )
        elif args.kind == "valuation":
            cmd_add_valuation(args.asset, args.value, args.date)
        elif args.kind == "txn":
            cmd_add_txn(args.asset, args.txn_type, args.date, args.amount,
                        units=args.units, price=args.price, forex=args.forex, notes=args.notes)
        elif args.kind == "goal":
            cmd_add_goal(args.name, args.target, args.date,
                         assets=args.assets, notes=args.notes, assumed_return=args.assumed_return)

    elif args.command == "update":
        if not args.kind:
            parser.parse_args(["update", "--help"])
        elif args.kind == "goal-allocation":
            cmd_update_goal_allocation(args.goal, args.asset, args.pct)

    elif args.command == "remove":
        if not args.kind:
            parser.parse_args(["remove", "--help"])
        elif args.kind == "goal-allocation":
            cmd_remove_goal_allocation(args.goal, args.asset)

    elif args.command == "delete":
        if not args.kind:
            parser.parse_args(["delete", "--help"])
        elif args.kind == "goal":
            cmd_delete_goal(args.name)

    elif args.command == "list":
        if not args.resource:
            parser.parse_args(["list", "--help"])
        elif args.resource == "assets":
            cmd_list_assets()

    elif args.command == "fetch-corp-actions":
        cmd_fetch_corp_actions(args.asset_id)

    elif args.command == "itr":
        if not args.itr_action:
            parser.parse_args(["itr", "--help"])
            return
        if args.itr_action == "prepare":
            cmd_itr_prepare(args.pan, args.fy, args.member_name)
        elif args.itr_action == "list":
            cmd_itr_list(args.pan)
        elif args.itr_action == "form16":
            cmd_itr_form16(args.pan, args.fy, args.file)
        elif args.itr_action == "import-filed":
            cmd_itr_import_filed(args.pan, args.file)
        elif args.itr_action == "prefill":
            cmd_itr_prefill(args.pan, args.fy, args.file)
        elif args.itr_action == "revise":
            cmd_itr_revise(args.pan, args.fy)
        elif args.itr_action == "check":
            cmd_itr_check(args.pan, args.fy)
        elif args.itr_action == "assemble":
            cmd_itr_assemble(args.pan, args.fy)
        elif args.itr_action == "generate":
            cmd_itr_generate(args.pan, args.fy, out=args.out, confirm=args.confirm)
        elif args.itr_action == "download":
            cmd_itr_download(args.pan, args.fy, args.out)

    elif args.command == "refresh-prices":
        cmd_refresh_prices()

    elif args.command == "snapshot":
        cmd_snapshot()

    elif args.command == "backup":
        cmd_backup(folder=getattr(args, "folder", None))

    elif args.command == "quick-start":
        from quick_start import run
        run()

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
