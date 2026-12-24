"""Stand-ins for the Keychain and the mailbox, and made-up emails to put in it."""
from email.message import EmailMessage

from fpdf import FPDF

from app.services.inbox.mailbox import MailboxError, parse_header

# Made-up credentials for tests, never real ones: one place, so no test spells them out.
DUMMY_APP_KEY = "fake fake fake fake"           # Gmail shows app passwords as 4 groups of 4 letters
DUMMY_APP_KEY_SAVED = DUMMY_APP_KEY.replace(" ", "")
DUMMY_CAMS_KEY = "dummy-cams"
DUMMY_CAMS_KEY_CHANGED = "dummy-cams-changed"
DUMMY_BAD_APP_KEY = "dummy-not-16-letters"


class FakeSecretStore:
    def __init__(self, **values):
        self.values = values

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value


class NoSender:
    def send(self, to, subject, body, html):
        pass


class FakeMailbox:
    """Holds messages; set `error` to make every call fail the way Gmail would."""

    def __init__(self, *messages, error=None):
        self.messages, self.error = list(messages), error
        self.raw = {}
        self.fetched = []

    def deliver(self, raw, sent_from_here=False):
        key = f"1:{len(self.messages) + 1}"
        self.raw[key] = raw
        self.messages.append(parse_header(key, raw, sent_from_here))
        return key

    def headers(self, skip):
        if self.error:
            raise MailboxError(self.error)
        return [m for m in self.messages if m.key not in skip]

    def fetch(self, keys):
        self.fetched += keys
        return {k: self.raw[k] for k in keys}


def pdf(*lines, password=None):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=8)
    for line in lines:
        doc.cell(text=line, new_x="LMARGIN", new_y="NEXT")
    if password:
        doc.set_encryption(owner_password="owner", user_password=password)
    return bytes(doc.output())


def mail(sender, *files, signed_by=None, to="asha@home.example", subject="Your statement"):
    """One email as Gmail delivers it. A file is (name, bytes), or an email to attach whole."""
    msg = EmailMessage()
    domain = signed_by if signed_by is not None else sender.split("@")[1]
    msg["Authentication-Results"] = f"mx.google.com; dkim={'pass header.i=@' + domain if domain else 'none'}"
    msg["From"], msg["To"], msg["Subject"] = f"Someone <{sender}>", to, subject
    msg["Date"] = "Wed, 09 Dec 2026 10:00:00 +0530"
    msg.set_content("Please find attached.")
    for f in files:
        if isinstance(f, bytes):
            from email import message_from_bytes, policy
            msg.add_attachment(message_from_bytes(f, policy=policy.default))
        else:
            kind = ("application", "pdf") if f[0].lower().endswith(".pdf") else ("application", "octet-stream")
            msg.add_attachment(f[1], maintype=kind[0], subtype=kind[1], filename=f[0])
    return msg.as_bytes()
