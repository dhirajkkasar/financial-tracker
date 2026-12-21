"""Stand-ins for the Keychain and the mailbox."""
from app.services.inbox.mailbox import MailboxError


class FakeSecretStore:
    def __init__(self, **values):
        self.values = values

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value


class FakeMailbox:
    """Holds messages; set `error` to make every call fail the way Gmail would."""

    def __init__(self, *messages, error=None):
        self.messages, self.error = list(messages), error

    def headers(self, skip):
        if self.error:
            raise MailboxError(self.error)
        return [m for m in self.messages if m.key not in skip]
