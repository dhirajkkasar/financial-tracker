"""The ``income_tax`` block of a financial year's rules file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

RULES_DIR = Path("app/config/tax_rates")


@lru_cache(maxsize=None)
def _load(path: Path) -> dict:
    raw = yaml.safe_load(path.read_text()) if path.exists() else {}
    return (raw or {}).get("income_tax") or {}


def income_tax_rules(fy_label: str, regime: str = "new", config_dir: Path = RULES_DIR) -> dict:
    """The new regime's rules, or the old regime's own block."""
    block = _load(Path(config_dir) / f"{fy_label}.yaml")
    return block if regime == "new" else block.get("old_regime") or {}
