"""Real Form 16 PDF, when the owner has placed one (never committed)."""
from pathlib import Path

import pytest

from app.engine.form16_parser import parse_form16_pdf

pytestmark = pytest.mark.smoke
PDF = Path(__file__).parent.parent / "fixtures" / "form16_real.pdf"


def test_real_form16_parses_without_warnings():
    if not PDF.exists():
        pytest.skip("form16_real.pdf not available")
    f = parse_form16_pdf(PDF.read_bytes())
    assert f.warnings == []
    assert f.gross_salary > f.perquisites
    assert f.tds > 0
