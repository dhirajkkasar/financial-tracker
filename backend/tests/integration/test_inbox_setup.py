"""Mailbox settings, connection test and the list of messages still to read."""
import logging
from datetime import datetime

import pytest
from sqlalchemy import text

from app.api.dependencies import get_mailbox, get_secret_store
from app.main import app
from app.services.inbox.mailbox import MessageHeader
from tests.factories import make_member
from tests.inbox_fakes import DUMMY_APP_KEY, DUMMY_APP_KEY_SAVED, DUMMY_BAD_APP_KEY, DUMMY_CAMS_KEY, DUMMY_CAMS_KEY_CHANGED, FakeMailbox, FakeSecretStore

SETTINGS = {"address": "Statements@Example.com", "app_password": DUMMY_APP_KEY, "cams_password": DUMMY_CAMS_KEY}


@pytest.fixture
def store():
    return FakeSecretStore()


@pytest.fixture
def box():
    return FakeMailbox()


@pytest.fixture
def api(client, store, box):
    app.dependency_overrides[get_secret_store] = lambda: store
    app.dependency_overrides[get_mailbox] = lambda: box
    return client


def message(key, sender="eCAS@provider.example", dkim=("provider.example",)):
    return MessageHeader(key=key, sender=sender, subject="Your statement", received_at=datetime(2026, 12, 9), dkim_domains=dkim)


def test_nothing_is_set_up_at_first(api):
    assert api.get("/inbox/settings").json() == {
        "address": None, "app_password_set": False, "cams_password_set": False, "members_with_birth_date": [], "member_addresses": {}}


def test_settings_are_kept_in_the_secret_store_and_never_returned_or_logged(api, db, store, caplog):
    caplog.set_level(logging.DEBUG)
    asha = make_member(db); db.commit()
    asha_id = asha.id
    r = api.put("/inbox/settings", json={**SETTINGS, "birth_dates": {str(asha_id): "1985-04-12"}})
    assert r.status_code == 200, r.text
    assert r.json() == {"address": "statements@example.com", "app_password_set": True, "cams_password_set": True,
                        "members_with_birth_date": [asha_id], "member_addresses": {}}
    assert store.values == {"mailbox_address": "statements@example.com", "mailbox_app_password": DUMMY_APP_KEY_SAVED,
                            "cams_password": DUMMY_CAMS_KEY, f"birth_date:{asha_id}": "1985-04-12"}
    seen = r.text + api.get("/inbox/settings").text + caplog.text
    for table in [t[0] for t in db.execute(text("select name from sqlite_master where type='table'")).all()]:
        seen += repr(db.execute(text(f"select * from {table}")).all())
    for secret in (DUMMY_APP_KEY, DUMMY_APP_KEY_SAVED, DUMMY_CAMS_KEY, "1985-04-12"):
        assert secret not in seen


def test_leaving_a_setting_out_keeps_the_saved_one(api, store):
    api.put("/inbox/settings", json=SETTINGS)
    assert api.put("/inbox/settings", json={"cams_password": DUMMY_CAMS_KEY_CHANGED}).status_code == 200
    assert store.values["mailbox_app_password"] == DUMMY_APP_KEY_SAVED
    assert store.values["cams_password"] == DUMMY_CAMS_KEY_CHANGED


@pytest.mark.parametrize("bad, hint", [
    ({"app_password": DUMMY_BAD_APP_KEY}, "16 letters"),
    ({"address": "not-an-address"}, "address"),
    ({"birth_dates": {"1": "2999-01-01"}}, "birth"),
    ({"birth_dates": {"999": "1985-04-12"}}, "member"),
])
def test_bad_settings_are_refused_without_repeating_them_or_saving_any(api, db, store, bad, hint):
    make_member(db); db.commit()
    r = api.put("/inbox/settings", json={"cams_password": DUMMY_CAMS_KEY, **bad})
    assert r.status_code == 422 and hint in r.text
    assert DUMMY_BAD_APP_KEY not in r.text and store.values == {}


def test_connection_test_says_it_works(api, box):
    api.put("/inbox/settings", json=SETTINGS)
    box.messages = [message("1:1"), message("1:2")]
    assert api.post("/inbox/test").json() == {"ok": True, "reason": None, "unprocessed": 2}


def test_connection_test_gives_the_reason_it_failed(api, box):
    box.error = "Gmail refused the sign-in."
    assert api.post("/inbox/test").json() == {"ok": False, "reason": "Gmail refused the sign-in.", "unprocessed": None}
    r = api.get("/inbox/messages")
    assert r.status_code == 502 and "refused" in r.text


def test_messages_already_dealt_with_are_not_listed_again(api, db, box):
    box.messages = [message("1:1"), message("1:2", dkim=())]
    db.execute(text("insert into inbox_messages (message_key, status, created_at) values ('1:1', 'saved', '2026-12-20 00:00:00')"))
    db.commit()
    [m] = api.get("/inbox/messages").json()
    assert (m["key"], m["sender"], m["subject"], m["dkim_domains"]) == ("1:2", "eCAS@provider.example", "Your statement", [])
