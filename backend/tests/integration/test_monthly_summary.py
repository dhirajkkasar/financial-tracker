"""The monthly email: net worth and its change, returns by type, what was imported, what needs the user, FDs maturing.
Amounts are in, by the user's choice; account numbers, PANs, folios and file names are not."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.models.asset import Asset, AssetClass, AssetType
from app.models.fd_detail import CompoundingType, FDDetail, FDType
from app.models.member import Member
from app.models.member_address import MemberAddress
from app.models.snapshot import PortfolioSnapshot
from app.repositories.unit_of_work import UnitOfWork
from app.schemas.inbox import CheckedFile, CheckResponse
from app.services.inbox.summary import MonthlySummary, inr

TODAY = date(2026, 12, 22)


class FakeSender:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body, html):
        self.sent.append((to, subject, body, html))


@pytest.fixture
def household(db):
    me = Member(pan="ABCDE1234F", name="Asha", is_default=True)
    other = Member(pan="ABCDE1235F", name="Ravi", is_default=False)
    db.add_all([me, other])
    db.flush()
    db.add_all([MemberAddress(member_id=me.id, address="asha@home.example"),
                MemberAddress(member_id=other.id, address="ravi@home.example")])
    fd = Asset(name="HDFC FD 50300000007777", identifier="HDFC:50300000007777:2025-12-01", asset_type=AssetType.FD,
               asset_class=AssetClass.DEBT, currency="INR", member_id=other.id)
    db.add(fd)
    db.flush()
    db.add(FDDetail(asset_id=fd.id, bank="HDFC", fd_type=FDType.FD, principal_amount=50_000_000, interest_rate_pct=7.0,
                    compounding=CompoundingType.QUARTERLY, start_date=date(2025, 12, 1), maturity_date=TODAY + timedelta(days=20),
                    maturity_amount=53_600_000))
    db.add(PortfolioSnapshot(date=TODAY - timedelta(days=31), total_value_paise=900_000_00, breakdown_json="{}", member_id=me.id))
    db.add(PortfolioSnapshot(date=TODAY - timedelta(days=31), total_value_paise=100_000_00, breakdown_json="{}", member_id=other.id))
    db.commit()
    return me, other


def goal(target, current):
    return SimpleNamespace(target_amount_inr=target, current_value_inr=current)


def summary(db, sender, missing=(), goals=()):
    overview = {"total_current_value": 1_050_000.0}
    breakdown = {"breakdown": [{"asset_type": "MF", "total_invested": 520_000.0, "total_current_value": 600_000.0, "xirr": 0.1234, "alltime_pnl": 80_000.0},
                               {"asset_type": "FD", "total_invested": 430_000.0, "total_current_value": 450_000.0, "xirr": None, "alltime_pnl": None}]}
    return MonthlySummary(lambda: UnitOfWork(db), overview=lambda: overview, breakdown=lambda: breakdown,
                          missing=lambda: list(missing), goals=lambda: list(goals), sender=sender, today=lambda: TODAY)


def checked(**kw):
    base = dict(filename="5030XXXXXX7777.pdf", sender="x@y.example", subject="Advice for ABCDE1234F", kind="hdfc_fd", member_id=2)
    return CheckedFile(**{**base, **kw})


def test_the_email_goes_to_the_default_member_with_the_month_in_figures(db, household):
    sender = FakeSender()
    result = CheckResponse(dry_run=False, ignored=3, files=[
        checked(status="saved", added=2),
        checked(status="waiting", kind="cdsl", member_id=1, reasons=["Units do not reach the closing balance of ABCDE1234F"]),
        checked(status="matched", kind="nps", member_id=1, reasons=["GOLDBEES: 710 in the demat account, 500 in the tracker"]),
    ])
    summary(db, sender, missing=[{"member_id": 2, "kind": "mfcentral", "last_received": datetime(2026, 10, 10)}]).send(result)

    [(to, subject, body, html)] = sender.sent
    assert to == "asha@home.example"
    assert subject == "Portfolio for December 2026"
    assert "Net worth ₹10,50,000, up ₹50,000 (5.0%) since 21 Nov 2026" in body
    assert "Mutual Funds: ₹5,20,000 · ₹6,00,000 · 12.34%" in body
    for part in (body, html):       # the plain text and the HTML say the same
        for figure in ("Mutual Funds", "₹5,20,000", "₹6,00,000", "12.34%"):
            assert figure in part
        assert "₹80,000" not in part and "P&L" not in part and "P&amp;L" not in part
        assert "HDFC FD advice for Ravi: 2 added" in part
        assert "CDSL eCAS for Asha is waiting" in part
        assert "GOLDBEES: 710 in the demat account, 500 in the tracker" in part
        assert "MF Central CAS for Ravi has not come since 10 Oct 2026" in part
        assert "HDFC FD of Ravi, ₹5,00,000, matures on 11 Jan 2027: ₹5,36,000" in part
        for secret in ("ABCDE1234F", "7777", "50300000007777", ".pdf"):
            assert secret not in part and secret not in subject


def test_all_goals_together_as_on_the_overview_page(db, household):
    sender = FakeSender()
    summary(db, sender, goals=[goal(3_000_000.0, 900_000.0), goal(1_000_000.0, 100_000.0)]).send(
        CheckResponse(dry_run=False, ignored=0, files=[]))
    _, _, body, html = sender.sent[0]
    for part in (body, html):
        assert "All goals together" in part and "25.0%" in part
        assert "₹10.0 L of ₹40.0 L" in part and "₹30.0 L to go" in part
    assert 'width="25.0%"' in html


@pytest.mark.parametrize("goals, said, pct", [([goal(100_000.0, 150_000.0)], "Targets reached", "100.0%"),
                                              ([goal(100_000.0, 0.0)], "₹1.0 L to go", "0.0%")])
def test_a_full_and_an_empty_goal_bar(db, household, goals, said, pct):
    sender = FakeSender()
    summary(db, sender, goals=goals).send(CheckResponse(dry_run=False, ignored=0, files=[]))
    html = sender.sent[0][3]
    assert said in html and pct in html and 'width="0.0%"' not in html


def test_no_goals_means_no_goal_bar(db, household):
    sender = FakeSender()
    summary(db, sender).send(CheckResponse(dry_run=False, ignored=0, files=[]))
    assert "All goals" not in sender.sent[0][2] and "All goals" not in sender.sent[0][3]


def test_names_are_escaped_in_the_html(db, household):
    household[1].name = "Ravi <b>&"
    db.commit()
    sender = FakeSender()
    summary(db, sender).send(CheckResponse(dry_run=False, ignored=0, files=[checked(status="saved", added=1)]))
    assert "Ravi &lt;b&gt;&amp;" in sender.sent[0][3] and "Ravi <b>&" not in sender.sent[0][3]


def test_no_earlier_snapshot_means_no_change_line(db, household):
    db.query(PortfolioSnapshot).delete()
    db.commit()
    sender = FakeSender()
    summary(db, sender).send(CheckResponse(dry_run=False, ignored=0, files=[]))
    body = sender.sent[0][2]
    assert "Net worth ₹10,50,000." in body and "Nothing new arrived" in body


def test_without_an_address_for_the_default_member_nothing_is_sent(db, household):
    db.query(MemberAddress).delete()
    db.commit()
    sender = FakeSender()
    summary(db, sender).send(CheckResponse(dry_run=False, ignored=0, files=[]))
    assert sender.sent == []


@pytest.mark.parametrize("paise, text", [(0, "₹0"), (99_00, "₹99"), (1_23_456_78, "₹1,23,457"), (-12_34_567_00, "−₹12,34,567")])
def test_inr(paise, text):
    assert inr(paise / 100) == text


class FakeSmtp:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append(("send", msg["From"], msg["To"], msg["Subject"],
                           msg.get_body(("plain",)).get_content(), msg.get_body(("html",)).get_content()))


def test_sent_from_the_statements_mailbox_with_its_app_password():
    from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD
    from app.services.inbox.summary import GmailSender
    from tests.inbox_fakes import FakeSecretStore
    smtp = FakeSmtp()
    secrets = FakeSecretStore(**{ADDRESS: "box@home.example", APP_PASSWORD: "app-pass"})
    GmailSender(secrets, connect=lambda: smtp).send("asha@home.example", "Portfolio", "Net worth ₹1\n", "<p>₹1</p>\n")
    assert smtp.calls == [("login", "box@home.example", "app-pass"),
                          ("send", "box@home.example", "asha@home.example", "Portfolio", "Net worth ₹1\n", "<p>₹1</p>\n")]


def test_no_mailbox_means_nothing_sent():
    from app.services.inbox.summary import GmailSender
    from tests.inbox_fakes import FakeSecretStore
    smtp = FakeSmtp()
    with pytest.raises(Exception, match="not set up"):
        GmailSender(FakeSecretStore(), connect=lambda: smtp).send("a@b.example", "s", "b", "<p>b</p>")
    assert smtp.calls == []


def test_the_scheduled_check_sends_the_email_and_a_failed_send_does_not_fail_the_check(db, household):
    from app.services.inbox.summary import check_and_report

    class Broken:
        def send(self, *a):
            raise OSError("no network")

    class Notes:
        sent = []

        def notify(self, title, message):
            self.sent.append(message)

    result = CheckResponse(dry_run=False, ignored=0, files=[])
    sender = FakeSender()
    assert check_and_report(lambda: result, summary(db, sender), Notes())() is result
    assert len(sender.sent) == 1
    notes = Notes()
    assert check_and_report(lambda: result, summary(db, Broken()), notes)() is result
    assert notes.sent == ["The monthly email could not be sent: no network"]


def test_files_of_one_kind_are_one_line(db, household):
    sender = FakeSender()
    result = CheckResponse(dry_run=False, ignored=0, files=[
        checked(status="matched", kind="mfcentral"), checked(status="matched", kind="mfcentral"),
        checked(status="saved", added=0), checked(status="saved", added=1),
    ])
    summary(db, sender).send(result)
    body = sender.sent[0][2]
    assert "MF Central CAS for Ravi: 2 files, already in the tracker" in body
    assert "HDFC FD advice for Ravi: 2 files, 1 added, the rest corrected" in body


@pytest.fixture
def check_now(client, household):
    """POST /inbox/check with an empty mailbox; `sender` may be made to fail."""
    from app.api.dependencies import get_backup, get_mailbox, get_secret_store, get_summary_sender
    from app.main import app
    from tests.inbox_fakes import FakeMailbox, FakeSecretStore

    def run(sender, box=None, dry_run=False):
        app.dependency_overrides.update({
            get_secret_store: lambda: FakeSecretStore(), get_mailbox: lambda: box or FakeMailbox(), get_backup: lambda: None,
            get_summary_sender: lambda: sender})
        return client.post(f"/inbox/check?dry_run={str(dry_run).lower()}")
    return run


def test_check_now_sends_the_email_every_time(check_now):
    sender = FakeSender()
    assert check_now(sender).status_code == 200
    assert check_now(sender).status_code == 200
    assert [to for to, *_ in sender.sent] == ["asha@home.example"] * 2
    assert sender.sent[0][1] == f"Portfolio for {date.today():%B %Y}"


def test_a_dry_run_sends_no_email(check_now):
    sender = FakeSender()
    assert check_now(sender, dry_run=True).status_code == 200
    assert sender.sent == []


def test_check_now_succeeds_when_the_email_cannot_go(check_now):
    class Broken:
        def send(self, *a):
            raise OSError("no network")
    assert check_now(Broken()).status_code == 200


def test_a_check_that_fails_sends_no_email(check_now):
    from tests.inbox_fakes import FakeMailbox
    sender = FakeSender()
    assert check_now(sender, box=FakeMailbox(error="Gmail did not answer")).status_code >= 400
    assert sender.sent == []
