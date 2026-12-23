"""The IMAP adapter, against a scripted connection: read-only, and strict about who sent what."""
import imaplib
import socket
import ssl

import pytest

from app.services.inbox.mailbox import GmailMailbox, MailboxError, dkim_domains
from tests.inbox_fakes import DUMMY_APP_KEY_SAVED, FakeSecretStore

HEADER = (b"Delivered-To: statements@example.com\r\n"
          b"Authentication-Results: mx.google.com;\r\n       dkim=pass header.i=@provider.example header.s=k1;\r\n"
          b"       spf=pass (google.com: domain of a@fwd.example designates 1.2.3.4) smtp.mailfrom=a@fwd.example\r\n"
          b"From: Provider <eCAS@provider.example>\r\nSubject: =?utf-8?q?Your?=\r\n statement\r\n"
          b"Date: Wed, 09 Dec 2026 10:00:00 +0530\r\n\r\n")


class Connection:
    def __init__(self, uids=b"5 7", login_error=None):
        self.calls, self._uids, self._login_error = [], uids, login_error

    def login(self, user, password):
        if self._login_error:
            raise self._login_error
        self.calls.append(("login", user, password))

    def select(self, name, readonly=False):
        self.calls.append(("select", name, readonly))
        return "OK", [b"2"]

    def response(self, code):
        return code, [b"42"]

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [b"7" if "in:sent" in args[-1] else self._uids]
        found = []
        for u in args[0].split(","):
            found += [(f"1 (UID {u} BODY[HEADER] {{{len(HEADER)}}}".encode(), HEADER), b")"]
        return "OK", found

    def logout(self):
        self.calls.append(("logout",))


def box(conn, **secrets):
    secrets = secrets or {"mailbox_address": "statements@example.com", "mailbox_app_password": DUMMY_APP_KEY_SAVED}
    return GmailMailbox(FakeSecretStore(**secrets), connect=lambda: conn)


def test_reads_headers_without_marking_anything_as_read():
    conn = Connection()
    first, second = box(conn).headers(skip=set())
    assert (first.key, second.key) == ("42:5", "42:7")
    assert (first.sender, first.subject, first.dkim_domains) == ("eCAS@provider.example", "Your statement", ("provider.example",))
    assert ("select", "INBOX", True) in conn.calls and conn.calls[-1] == ("logout",)
    assert {c[0] for c in conn.calls} == {"login", "select", "SEARCH", "FETCH", "logout"}
    assert all("PEEK" in c[2] for c in conn.calls if c[0] == "FETCH")


def test_skips_known_messages_and_an_empty_mailbox():
    conn = Connection()
    assert [m.key for m in box(conn).headers(skip={"42:5"})] == ["42:7"]
    assert [c[1] for c in conn.calls if c[0] == "FETCH"] == ["7"]
    assert box(Connection(uids=b"")).headers(skip=set()) == []


@pytest.mark.parametrize("error, hint", [
    (imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)"), "app password"),
    (imaplib.IMAP4.error(b"[ALERT] Application-specific password required"), "app password"),
    (socket.gaierror("no such host"), "reach"),
    (TimeoutError(), "too long"),
])
def test_failures_become_a_plain_reason_without_the_password(error, hint):
    with pytest.raises(MailboxError) as e:
        box(Connection(login_error=error)).headers(skip=set())
    assert hint in str(e.value) and DUMMY_APP_KEY_SAVED not in str(e.value)


def test_fetches_whole_messages_only_from_the_same_mailbox():
    conn = Connection()
    assert box(conn).fetch(["42:7"]) == {"42:7": HEADER}
    assert [c[1:] for c in conn.calls if c[0] == "FETCH"] == [("7", "(UID BODY.PEEK[])")]
    with pytest.raises(MailboxError, match="again"):
        box(Connection()).fetch(["41:7"])       # Gmail renumbered the mailbox since


def test_failed_logout_does_not_hide_the_reason():
    conn = Connection(login_error=imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED]"))
    conn.logout = lambda: (_ for _ in ()).throw(imaplib.IMAP4.abort("closed"))
    with pytest.raises(MailboxError, match="app password"):
        box(conn).headers(skip=set())


def test_not_set_up_yet():
    with pytest.raises(MailboxError, match="inbox setup"):
        box(Connection(), mailbox_address="statements@example.com").headers(skip=set())


@pytest.mark.parametrize("headers, domains", [
    (["mx.google.com; dkim=pass header.i=@a.example header.s=x; dkim=pass header.d=B.example"], ("a.example", "b.example")),
    (["mx.google.com; dkim=fail header.i=@a.example"], ()),
    (["mx.google.com; dkim=pass (test) header.i=user@a.example"], ("a.example",)),
    # Only Gmail's own result, which it puts first, counts.
    (["mx.google.com; dkim=none", "mx.google.com; dkim=pass header.i=@a.example"], ()),
    (["evil.example; dkim=pass header.i=@a.example"], ()),
    # A return address or comment written to look like a result.
    (['mx.google.com; spf=pass smtp.mailfrom="x; dkim=pass header.i=@a.example ;"@evil.example'], ()),
    (["mx.google.com; spf=pass (x; dkim=pass header.i=@a.example) smtp.mailfrom=y"], ()),
    (['mx.google.com; spf=pass smtp.mailfrom="x; dkim=pass header.i=@a.example'], ()),
    (['mx.google.com; spf=pass smtp.mailfrom="x\\"; dkim=pass header.i=@a.example ;"@evil.example'], ()),
    ([], ()),
])
def test_only_genuine_gmail_dkim_results_count(headers, domains):
    assert dkim_domains(headers) == domains


def test_connects_only_to_a_server_that_proves_it_is_gmail(monkeypatch):
    import ssl
    from app.services.inbox import mailbox
    seen = {}
    monkeypatch.setattr(mailbox.imaplib, "IMAP4_SSL", lambda host, **kw: seen.update(host=host, **kw))
    mailbox._connect()
    assert seen["host"] == "imap.gmail.com" and seen["timeout"]
    assert seen["ssl_context"].verify_mode == ssl.CERT_REQUIRED and seen["ssl_context"].check_hostname


@pytest.mark.parametrize("error, hint", [
    (TimeoutError("timed out"), "too long"),
    (ssl.SSLCertVerificationError("self-signed certificate"), "identity"),
    (imaplib.IMAP4.abort("socket error: EOF"), "dropped"),
    (socket.gaierror("no such host"), "internet connection"),
])
def test_connection_problems_are_told_apart_and_logged(error, hint, caplog):
    def connect():
        raise error
    secrets = FakeSecretStore(mailbox_address="statements@example.com", mailbox_app_password=DUMMY_APP_KEY_SAVED)
    with pytest.raises(MailboxError, match=hint):
        GmailMailbox(secrets, connect=connect).headers(skip=set())
    assert type(error).__name__ in caplog.text and DUMMY_APP_KEY_SAVED not in caplog.text


def test_marks_only_what_gmail_has_under_sent():
    assert [(m.key, m.sent_from_here) for m in box(Connection()).headers(skip=set())] == [("42:5", False), ("42:7", True)]
