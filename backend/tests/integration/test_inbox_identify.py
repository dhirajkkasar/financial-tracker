"""From an email to a known statement of a known member, or a reason why not. Nothing is saved."""

import pytest
from sqlalchemy import text

from app.api.dependencies import get_mailbox, get_secret_store
from app.main import app
from tests.factories import make_member
from tests.fd_advices import hdfc_branch, icici, sbi
from tests.inbox_fakes import DUMMY_CAMS_KEY, FakeMailbox, FakeSecretStore, mail, pdf

ASHA, RAVI, STRANGER = "ABCDE1234F", "PQRSX6789Z", "ZZZZZ9999Z"
CDSL, NPS, CAMS = "eCAS@cdslstatement.com", "nps-statements@mailer.proteantech.in", "donotreply@camsonline.com"
CAMS_TEXT = ("Consolidated Account Statement", "Folio No: 123 / 0 PAN: {pan} KYC: OK", "Opening Unit Balance: 0.000")
CDSL_TEXT = ("CONSOLIDATED ACCOUNT STATEMENT", "CDSL Demat Accounts", "Your Demat Account and Mutual Fund Folios", "PAN : {pan}")
NPS_TEXT = ("NPS TRANSACTION STATEMENT", "PRAN 1234", "Subscriber Name ASHA TESTER", "Nominee Ravi")
IBKR_CSV = b"Symbol,TradeID,DateTime,TransactionType,Quantity,TradePrice\n"


def filled(lines, pan=ASHA):
    return [line.format(pan=pan) for line in lines]


@pytest.fixture
def members(db):
    ids = make_member(db, pan=ASHA, name="Asha").id, make_member(db, pan=RAVI, name="Ravi").id
    db.commit()
    return ids


@pytest.fixture
def store(members):
    return FakeSecretStore(cams_password=DUMMY_CAMS_KEY, **{f"birth_date:{members[0]}": "1985-04-12", f"birth_date:{members[1]}": "1982-11-03"})


@pytest.fixture
def box():
    return FakeMailbox()


@pytest.fixture
def api(client, store, box, members):
    app.dependency_overrides[get_secret_store] = lambda: store
    app.dependency_overrides[get_mailbox] = lambda: box
    r = client.put("/inbox/settings", json={"member_addresses": {members[0]: ["Asha@Home.example"]}})
    assert r.status_code == 200, r.text
    return client


def identify(api):
    r = api.post("/inbox/identify")
    assert r.status_code == 200, r.text
    return r.json()


def only_file(api):
    [m] = identify(api)
    [f] = m["files"]
    return f


@pytest.mark.parametrize("sender, lines, password, kind, status", [
    (CDSL, CDSL_TEXT, ASHA, "cdsl", "ready"),
    (NPS, NPS_TEXT, "asha1204", "nps", "ready"),
    (CAMS, CAMS_TEXT, DUMMY_CAMS_KEY, "cas", "ready"),
    (CAMS, CAMS_TEXT, ASHA.lower(), "cas", "ready"),                 # MFU
    ("support@paasa.co", ("Weekly snapshot", "Investor", "Name Asha Tester", "Direct Investing"), "asha1985", "paasa", "ready"),
    ("asha@home.example", ("Consolidated Transaction Statement (CoTS)", "First: ASHA TESTER", "PAN ABCDE1234F"), ASHA.lower(), "mfu", "waiting"),
])
def test_each_providers_password_opens_its_statement(api, box, members, sender, lines, password, kind, status):
    box.deliver(mail(sender, ("s.pdf", pdf(*filled(lines), password=password))))
    f = only_file(api)
    assert (f["kind"], f["member_id"], f["status"]) == (kind, members[0], status)
    assert f["reason"] == (None if status == "ready" else "format not supported yet")


@pytest.mark.parametrize("signed_by, trusted", [("mfcentral.com", True), ("sendmail.example", False)])
def test_mf_central_is_trusted_when_it_signed_the_email(api, box, signed_by, trusted):
    box.deliver(mail("donotreply@mfcentral.com", ("s.pdf", pdf("x")), signed_by=signed_by))
    [m] = identify(api)
    assert (m["reason"] is None) == trusted


def test_unknown_and_unsigned_senders_are_ignored_without_opening_them(api, box):
    box.deliver(mail("news@jobs.example", ("s.pdf", pdf("x"))))
    box.deliver(mail(CDSL, ("s.pdf", pdf("x")), signed_by=""))
    box.deliver(mail(CDSL, ("s.pdf", pdf("x")), signed_by="evil.example"))
    box.deliver(mail("eCAS@cdslstatement.com.evil.example", ("s.pdf", pdf("x"))))
    box.deliver(mail("asha@home.example", ("s.pdf", pdf("x")), signed_by="evil.example"))
    got = identify(api)
    assert [m["status"] for m in got] == ["ignored"] * 5 and all(m["files"] == [] for m in got)
    assert [("not on the list" in m["reason"], "signature" in m["reason"]) for m in got] == [
        (True, False), (False, True), (False, True), (True, False), (False, True)]
    assert box.fetched == []


def test_nothing_attached(api, box):
    box.deliver(mail("donotreply@interactivebrokers.com"))
    [m] = identify(api)
    assert (m["status"], m["reason"]) == ("ignored", "no PDF or CSV attached")


def test_wrong_password_and_damaged_file_wait(api, box):
    box.deliver(mail(CDSL, ("a.pdf", pdf("x", password="something else")), ("b.pdf", b"%PDF-1.4 broken")))
    [m] = identify(api)
    assert [(f["status"], f["kind"]) for f in m["files"]] == [("waiting", None)] * 2
    assert "password" in m["files"][0]["reason"] and "damaged" in m["files"][1]["reason"]


def test_statement_of_someone_else_or_of_two_members_waits(api, box):
    box.deliver(mail(CAMS, ("a.pdf", pdf(*filled(CAMS_TEXT, STRANGER))), ("b.pdf", pdf(*filled(CAMS_TEXT), *filled(CAMS_TEXT, RAVI)))))
    [m] = identify(api)
    assert [f["status"] for f in m["files"]] == ["waiting"] * 2 and [f["member_id"] for f in m["files"]] == [None] * 2
    assert "not in the tracker" in m["files"][0]["reason"] and STRANGER not in m["files"][0]["reason"]
    assert "more than one member" in m["files"][1]["reason"]


def test_password_owner_and_pan_disagreeing_waits(api, box):
    box.deliver(mail(CDSL, ("a.pdf", pdf(*filled(CDSL_TEXT, RAVI), password=ASHA))))
    assert "more than one member" in only_file(api)["reason"]


def test_holder_name_counts_but_a_nominee_does_not(api, box, members):
    box.deliver(mail("asha@home.example", ("n.pdf", pdf("NPS TRANSACTION STATEMENT", "PRAN 1", "Subscriber Name MR RAVI TESTER", "Nominee Asha"))))
    assert only_file(api)["member_id"] == members[1]


def test_file_naming_nobody_goes_to_the_member_it_was_addressed_to(api, box, members):
    box.deliver(mail("donotreply@interactivebrokers.com", ("t.csv", IBKR_CSV), to="Asha <asha@home.example>"))
    f = only_file(api)
    assert (f["kind"], f["member_id"], f["status"]) == ("ibkr", members[0], "ready")
    box.messages.clear()
    box.deliver(mail("donotreply@interactivebrokers.com", ("t.csv", IBKR_CSV), to="other@home.example"))
    f = only_file(api)
    assert (f["member_id"], f["status"]) == (None, "waiting") and "whose" in f["reason"]


@pytest.mark.parametrize("name, body, kind", [
    ("a.csv", b"Date acquired,Quantity,Cost basis,Cost basis/share,Value,Gain/loss,Share source\n", "fidelity_open"),
    ("a.csv", b'Date acquired,Quantity,<span style="x">Date sold or transferred</span>,Proceeds,Cost basis\n', "fidelity_closed"),
    ("a.csv", b"symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id\n", "zerodha"),
    ("a.CSV", b"\xef\xbb\xbfNPS Transaction Statement for Tier I Account\nSubscriber Details\n", "nps"),
    ("a.csv", b",,,\nMr. X,State Bank of India,,\nx,Product                           :        PPF Account,,\n", "ppf"),
    ("a.pdf", pdf("Member Passbook", "Employees' Provident Fund Organisation"), "epf"),
])
def test_each_importable_file_is_recognised(api, box, members, name, body, kind):
    box.deliver(mail("asha@home.example", (name, body)))
    f = only_file(api)
    assert (f["kind"], f["member_id"], f["status"]) == (kind, members[0], "ready")


@pytest.mark.parametrize("lines, kind", [
    (("Consolidated Transaction Statement (CoTS)", "PAN ABCDE1234F"), "mfu"),
])
def test_formats_without_a_parser_wait(api, box, lines, kind):
    box.deliver(mail("asha@home.example", ("a.pdf", pdf(*lines))))
    f = only_file(api)
    assert (f["kind"], f["status"], f["reason"]) == (kind, "waiting", "format not supported yet")


def test_unrecognised_file_waits(api, box):
    box.deliver(mail("asha@home.example", ("a.pdf", pdf("Electricity bill"))))
    f = only_file(api)
    assert (f["kind"], f["status"]) == (None, "waiting") and "recognise" in f["reason"]


def test_emails_forwarded_as_attachments_are_opened(api, box, members):
    one = mail(CAMS, ("one.pdf", pdf(*filled(CAMS_TEXT))), signed_by="")
    two = mail("whoever@anywhere.example", ("two.csv", IBKR_CSV), signed_by="")
    box.deliver(mail("asha@home.example", one, ("two.eml", two)))
    [m] = identify(api)
    assert [(f["filename"], f["kind"], f["status"]) for f in m["files"]] == [("one.pdf", "cas", "ready"), ("two.csv", "ibkr", "ready")]


def test_same_file_sent_twice_is_used_once(api, box):
    same = ("s.pdf", pdf(*filled(CAMS_TEXT)))
    box.deliver(mail(CAMS, same)); box.deliver(mail("asha@home.example", same))
    assert [m["files"][0]["status"] for m in identify(api)] == ["ready", "duplicate"]


def test_identifying_changes_nothing_and_reveals_no_password(api, box, db):
    def everything():
        return {t: db.execute(text(f"select count(*) from {t}")).scalar() for t in ("transactions", "assets", "inbox_messages", "import_batches")}
    box.deliver(mail(CAMS, ("s.pdf", pdf(*filled(CAMS_TEXT), password=DUMMY_CAMS_KEY))))
    before = everything()
    out = repr(identify(api))
    assert everything() == before and len(identify(api)) == 1
    assert DUMMY_CAMS_KEY not in out and ASHA not in out


def test_an_address_belongs_to_one_member_and_can_be_replaced(api, members):
    asha, ravi = members
    r = api.put("/inbox/settings", json={"member_addresses": {ravi: ["asha@home.example"]}})
    assert r.status_code == 422 and "already" in r.text
    assert api.put("/inbox/settings", json={"member_addresses": {asha: ["new@home.example"]}}).json()["member_addresses"] == {
        str(asha): ["new@home.example"]}
    assert api.put("/inbox/settings", json={"member_addresses": {ravi: ["asha@home.example"]}}).status_code == 200


BOX = "statements@home.example"


def test_file_sent_from_the_mailbox_to_itself_is_used(api, box, members):
    raw = mail(BOX, ("s.pdf", pdf(*filled(CAMS_TEXT))), signed_by="", to=BOX)
    box.deliver(raw)                            # only claims to be from here
    box.deliver(raw, sent_from_here=True)       # Gmail says it was sent from here
    forged, own = identify(api)
    assert (forged["status"], forged["files"]) == ("ignored", [])
    assert own["files"][0]["member_id"] == members[0]


def test_fd_advice_belongs_to_the_holder_not_the_nominee_or_sender(api, box, members):
    box.deliver(mail(BOX, ("fd.pdf", sbi()), to=BOX, signed_by=""), sent_from_here=True)
    box.deliver(mail("asha@home.example", ("fd.pdf", sbi(account="00000012345678902"))))
    for m in identify(api):
        assert (m["files"][0]["kind"], m["files"][0]["member_id"], m["files"][0]["status"]) == ("sbi_fd", members[1], "ready")


def test_huf_deposit_is_the_hufs_even_though_it_is_in_the_kartas_name(api, box, db, store):
    huf = make_member(db, pan="AAAHT1234K", name="HUF"); db.commit()
    huf_birth_date = "2015-08-02"
    store.values[f"birth_date:{huf.id}"] = huf_birth_date
    # ICICI makes the password from the karta's name and the HUF's own date (DDMM).
    icici_key = "asha" + huf_birth_date[8:10] + huf_birth_date[5:7]
    box.deliver(mail("asha@home.example", ("a.pdf", icici(password=icici_key)), ("b.pdf", icici(account="500000000002"))))
    [m] = identify(api)
    assert [(f["kind"], f["member_id"], f["status"]) for f in m["files"]] == [("icici_fd", huf.id, "ready")] * 2


@pytest.mark.parametrize("subject, whose, status", [
    ("HDFC FD Ravi", 1, "ready"), ("Fixed Deposit", None, "waiting"), ("FD Asha and Ravi", None, "waiting")])
def test_subject_says_whose_a_self_sent_file_is_when_the_file_does_not(api, box, members, subject, whose, status):
    box.deliver(mail(BOX, ("fd.pdf", pdf("HDFC BANK", "FIXED DEPOSIT ADVICE")), to=BOX, signed_by="", subject=subject), sent_from_here=True)
    f = only_file(api)
    assert (f["kind"], f["member_id"], f["status"]) == ("hdfc_fd", None if whose is None else members[whose], status)


def test_subject_does_not_override_what_the_file_says(api, box, members):
    box.deliver(mail("asha@home.example", ("fd.pdf", sbi()), subject="SBI FD Asha"))
    assert only_file(api)["member_id"] == members[1]


@pytest.mark.parametrize("name, whose", [("ASHARAVITESTER", 0), ("RAVITESTER", 1)])
def test_members_name_as_middle_name_does_not_confuse_the_holder(api, box, members, name, whose):
    box.deliver(mail("asha@home.example", ("fd.pdf", hdfc_branch(name))))
    f = only_file(api)
    assert (f["kind"], f["member_id"], f["status"]) == ("hdfc_fd", members[whose], "ready")
