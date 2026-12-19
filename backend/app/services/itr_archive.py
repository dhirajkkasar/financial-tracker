"""Keep generated and filed JSONs as files, one folder per PAN and assessment year.

    <root>/<PAN>/AY<YYYY-YY>/{generated,filed}/

Off unless a root is configured. A file is never overwritten.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Optional


class ItrArchive:
    def __init__(self, root: Optional[Path]):
        self._root = Path(root).expanduser() if root else None

    def save(self, pan: str, ay_label: str, kind: str, form: str, text: str) -> Optional[Path]:
        """Write the document under a name made from its content; the same text is kept once."""
        if self._root is None:
            return None
        if not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", pan) or not re.fullmatch(r"\d{4}-\d{2}", ay_label):
            raise ValueError("Not a valid PAN or assessment year")
        folder = self._root / pan / f"AY{ay_label}" / kind
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{form}-{hashlib.sha256(text.encode()).hexdigest()[:10]}.json"
        if not path.exists():
            path.write_text(text)
        return path
