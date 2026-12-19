"""Rebuild the household's own filed ITR-2s. Skipped where those private files are absent."""
import json
import os
from pathlib import Path

import pytest

from app.engine.itr.schema_validation import validate_itr_json
from tests.filed_return import differences, rebuild

pytestmark = pytest.mark.smoke
ROOT = Path(os.getenv("ITR_ARCHIVE_DIR") or "~/Documents/ITR").expanduser()


def _filed():
    for path in sorted(ROOT.glob("*/AY2026-27/filed/*.json")):
        doc = json.loads(path.read_text())
        if "ITR2" in doc.get("ITR", {}):
            yield doc


def test_filed_returns_are_reproduced():
    docs = list(_filed())
    if not docs:
        pytest.skip("no filed ITR-2 JSON on this machine")
    for doc in docs:
        # The official file also passes our own checks, so they demand nothing extra. The one
        # exception is a real omission: foreign income filed without Schedule FA.
        issues = {i.path for i in validate_itr_json(doc, "2026-27").issues}
        assert issues <= {"PartB_TTI.AssetOutIndiaFlag"}
        assert differences(doc["ITR"]["ITR2"], rebuild(doc["ITR"]["ITR2"])) == []
