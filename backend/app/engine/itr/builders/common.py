"""Schema-driven skeleton construction and small merge helpers for ITR builders.

The builders never hand-maintain the list of required fields. Instead they start
from a *minimal skeleton* auto-derived from the bundled official schema (every
required branch filled with a type-appropriate zero) and overlay the real values.
That way a schema revision can only change what the skeleton contains — the
overlay code keeps working, and a newly-required field shows up as a 0 to fill in
rather than as a validation failure.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

# Sample values for the literal regex patterns found in the official schema.
# Anything not listed falls back to "X", which fails validation on purpose so
# schema drift is visible rather than silently mis-filed.
PATTERN_SAMPLES: dict[str, str] = {
    "[S][W][0-9]{8}": "SW00000000",
    "Y|N": "N",
    "-|.{44}": "-",
    "2026": "2026",
    "ITR-1": "ITR-1",
    "ITR-2": "ITR-2",
    "Ver1.0": "Ver1.0",
    "2026-07-31": "2026-07-31",
    r"([12]\d{3}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01]))": "2026-06-15",
    "[A-Z]{5}[0-9]{4}[A-Z]": "AAAAA0000A",
    "[A-Z]{3}[P][A-Z][0-9]{4}[A-Z]": "AAAPA0000A",
    r"([\.a-zA-Z0-9_\-])+@([a-zA-Z0-9_\-])+(([a-zA-Z0-9_\-])*\.([a-zA-Z0-9_\-])+)+": "a@b.co",
}


def deref(schema: dict, node: Any, _depth: int = 0) -> Any:
    """Resolve ``$ref`` and merge single-branch ``allOf`` into one node."""
    if _depth > 40 or not isinstance(node, dict):
        return node
    if "$ref" in node:
        return deref(schema, schema["definitions"][node["$ref"].split("/")[-1]], _depth + 1)
    if "allOf" in node:
        merged: dict = {}
        for sub in node["allOf"]:
            resolved = deref(schema, sub, _depth + 1)
            if isinstance(resolved, dict):
                merged.update(resolved)
        for key, value in node.items():
            if key != "allOf":
                merged[key] = value
        return merged
    return node


def zero(schema: dict, node: Any) -> Any:
    """A minimal, schema-shaped value: zeros, empty lists, sample strings."""
    node = deref(schema, node)
    if not isinstance(node, dict):
        return None
    if "enum" in node:
        return node["enum"][0]
    for key in ("oneOf", "anyOf"):
        if key in node:
            return zero(schema, node[key][0])

    node_type = node.get("type")
    if isinstance(node_type, list):
        node_type = node_type[0]

    if node_type == "object" or "properties" in node:
        props = node.get("properties") or {}
        return {
            req: zero(schema, props[req])
            for req in node.get("required", [])
            if req in props
        }
    if node_type == "array":
        return []
    if node_type in ("integer", "number"):
        minimum = node.get("minimum")
        if isinstance(minimum, (int, float)) and minimum > 0:
            return minimum if node_type == "number" else int(minimum)
        return 0
    if node_type == "boolean":
        return False
    if node_type == "string":
        pattern = node.get("pattern")
        return PATTERN_SAMPLES.get(pattern, "X")
    return None


def build_skeleton(
    schema: dict, form_key: str = "ITR2", extra_schedules: tuple[str, ...] = ()
) -> dict:
    """``{"ITR": {<form_key>: <skeleton>}}`` for the given schema.

    The skeleton always contains every *required* branch. ``extra_schedules``
    names optional schedules the builder intends to populate, so they too start
    as a required-only skeleton instead of being absent.
    """
    doc = {"ITR": zero(schema, schema["properties"]["ITR"])}
    body = doc["ITR"][form_key]
    for name in extra_schedules:
        if name not in body and name in schema["definitions"]:
            body[name] = zero(schema, schema["definitions"][name])
    return doc


def template(schema: dict, node: Any) -> Any:
    """A skeleton value for an object/array-item node (used to build rows)."""
    return zero(schema, node)


def merge(base: dict, overlay: dict) -> dict:
    """Deep-merge ``overlay`` into ``base`` in place (overlay wins on scalars)."""
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


# ── Shared field conventions ──────────────────────────────────────────────────
#
# Both forms use the same encodings for these, so they live here rather than in
# each builder: rupees are integers rounded half-up, a bad PAN or state code is
# replaced by a valid placeholder (never emitted as-is), and a mobile number is
# reduced to its last 10 digits.

def rupees(x: float) -> int:
    """Nearest rupee, half-up — the Common Offline Utility's convention."""
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def safe_pan(pan: str) -> str:
    pan = (pan or "").strip().upper()
    return pan if len(pan) == 10 else "AAAAA0000A"


def state_code(code: str) -> str:
    code = (code or "").strip()
    if code.isdigit() and 1 <= int(code) <= 37:
        return f"{int(code):02d}"
    return "99"


def mobile(mobile_number: Optional[str]) -> int:
    digits = "".join(ch for ch in (mobile_number or "") if ch.isdigit())
    return int(digits[-10:]) if len(digits) >= 5 else 9999999999


def chapter_via_block(
    schema: dict, node: Any, declared: dict[str, float]
) -> tuple[dict, list[str]]:
    """Fill a Chapter VI-A node from ``{section_name: amount}``.

    ``section_name`` is the **schema property name** (``Section80C``, ``Section80D``,
    ...) so a typo cannot invent a field: anything the schema does not define is
    skipped and returned so the caller can warn about it. ``TotalChapVIADeductions``
    is always the sum of the sections actually placed.
    """
    block = zero(schema, node)
    known = set(deref(schema, node).get("properties") or {})
    unknown = [k for k in declared if k not in known]
    total = 0
    for key, amount in declared.items():
        if key in known and key != "TotalChapVIADeductions":
            value = rupees(amount)
            block[key] = value
            total += value
    if "TotalChapVIADeductions" in known:
        block["TotalChapVIADeductions"] = total
    return block, sorted(unknown)


def chapter_via_declared(salary: list) -> dict[str, float]:
    """Sum the Chapter VI-A claims declared across Form 16s."""
    declared: dict[str, float] = {}
    for f in salary or []:
        for key, amount in (getattr(f, "chapter_via", None) or {}).items():
            declared[key] = declared.get(key, 0.0) + float(amount or 0.0)
    return declared


def chapter_via_blocks(
    schema: dict,
    usr_node: Any,
    allowed_node: Any,
    declared: dict[str, float],
    applied: int,
    *,
    form: str,
) -> tuple[dict, dict]:
    """The ``(UsrDeductUndChapVIA, DeductUndChapVIA)`` pair for one return.

    ``declared`` is the taxpayer's section-wise claim (schema section names); the
    user block reports it as claimed and the allowed block reports what is
    deductible. This builder does not model the per-section statutory limits, so
    the two agree by construction and the *only* check is that they agree with the
    figure the tax computation actually applied. If they do not — the claim
    exceeded the income it comes from — that is a filing that cannot be made, so
    it is refused rather than silently rounded to fit.
    """
    usr, unknown_usr = chapter_via_block(schema, usr_node, declared)
    allowed, unknown_allowed = chapter_via_block(schema, allowed_node, declared)
    unknown = sorted(set(unknown_usr) | set(unknown_allowed))
    if unknown:
        raise ValueError(
            f"Unrecognised Chapter VI-A section name(s) for {form}: "
            + ", ".join(unknown)
        )
    claimed = usr.get("TotalChapVIADeductions", 0)
    if claimed != applied or allowed.get("TotalChapVIADeductions", 0) != applied:
        raise ValueError(
            f"Chapter VI-A claim of Rs {claimed:,} exceeds what is allowable "
            f"here (Rs {applied:,} was applied) — review the deduction before filing"
        )
    return usr, allowed
