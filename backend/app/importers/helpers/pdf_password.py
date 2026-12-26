"""Tell a locked PDF from a damaged one."""
from __future__ import annotations

from pdfminer.pdfdocument import PDFEncryptionError

LOCKED_PDF = "This PDF is password-protected. Open it, save a copy without the password, and upload that"


def is_locked(exc: BaseException) -> bool:
    """pdfplumber wraps pdfminer's error, and neither has any text: only the type says it."""
    return any(isinstance(e, PDFEncryptionError) for e in (exc, *exc.args))
