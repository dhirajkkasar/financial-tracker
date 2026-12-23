"""A monthly statement is missing when a member who gets it has had none for 35 days."""
from datetime import datetime

from app.services.inbox.expected import missing_statements

NOW = datetime(2026, 12, 22)


def test_monthly_statement_not_seen_for_35_days_is_missing():
    files = [(1, "nps", datetime(2026, 11, 10)), (1, "nps", datetime(2026, 10, 10)), (1, "cdsl", datetime(2026, 12, 5))]
    assert missing_statements(files, NOW) == [{"member_id": 1, "kind": "nps", "last_received": datetime(2026, 11, 10)}]


def test_only_monthly_statements_are_expected():
    assert missing_statements([(1, "hdfc_fd", datetime(2025, 1, 1)), (2, "cas", datetime(2025, 1, 1)), (2, None, None)], NOW) == []


def test_expected_per_member():
    files = [(1, "mfcentral", datetime(2026, 12, 10)), (2, "mfcentral", datetime(2026, 9, 10))]
    assert [m["member_id"] for m in missing_statements(files, NOW)] == [2]


def test_an_emails_time_is_kept_in_local_time():
    """Fidelity writes US time, Indian providers IST: both become this computer's local time, like the schedule's."""
    from datetime import timezone
    from app.services.inbox.mailbox import parse_header
    raw = b"From: a@b.example\r\nDate: Wed, 09 Dec 2026 10:00:00 -0500\r\nSubject: x\r\n\r\nbody"
    received = parse_header("k", raw).received_at
    assert received.tzinfo is None
    assert received == datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def test_import_times_are_sent_as_utc():
    from app.schemas.responses.imports import ImportBatchResponse
    b = ImportBatchResponse(id=1, source="cas", inserted=0, skipped=0, pruned=0, changes=0, created_at=datetime(2026, 12, 22, 5, 24))
    assert b.model_dump_json().count("2026-12-22T05:24:00Z") == 1


def test_one_month_after_keeps_the_day_or_takes_the_last_one():
    from datetime import date
    from app.services.inbox.expected import one_month_after
    assert one_month_after(date(2026, 12, 23)) == date(2027, 1, 23)
    assert one_month_after(date(2027, 1, 31)) == date(2027, 2, 28)
    assert one_month_after(date(2027, 3, 31)) == date(2027, 4, 30)
    assert one_month_after(date(2027, 1, 29)) == date(2027, 2, 28)
