import pytest
from pathlib import Path
from app.importers.epf_pdf_parser import EPFPDFParser

pytestmark = pytest.mark.smoke
FIXTURES = Path(__file__).parent.parent / "fixtures"


def test_epf_parser_real_pdf():
    result = EPFPDFParser().parse((FIXTURES / "XXXXX00000000000000000.pdf").read_bytes())
    assert result.member_id == "XXXXX00000000000000000"
    assert len(result.transactions) > 0
    assert len(result.errors) == 0
