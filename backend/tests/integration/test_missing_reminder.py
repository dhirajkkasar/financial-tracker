"""A missing statement can be put off for a month."""
from datetime import datetime, timedelta

import pytest

from app.models import InboxFile, StatementReminder


@pytest.fixture
def late(client, db):
    m = client.post("/members", json={"pan": "ABCDE1234F", "name": "Asha"}).json()["id"]
    db.add(InboxFile(message_key="m1", digest="x", filename="a.pdf", sender="a@example.com", subject="s", reasons=[],
                     received_at=datetime.now() - timedelta(days=50), kind="nps", member_id=m, status="saved"))
    db.commit()
    return m


def _missing(client):
    return [(r["member_id"], r["kind"]) for r in client.get("/inbox/missing").json()]


def test_put_off_until_next_month(client, db, late):
    assert _missing(client) == [(late, "nps")]
    resp = client.post("/inbox/missing/later", json={"member_id": late, "kind": "nps"})
    assert resp.status_code == 200
    until = datetime.fromisoformat(resp.json()["hidden_until"]).date()
    assert 28 <= (until - datetime.now().date()).days <= 31
    assert _missing(client) == []
    client.post("/inbox/missing/later", json={"member_id": late, "kind": "nps"})      # twice is fine
    assert db.query(StatementReminder).count() == 1
    db.query(StatementReminder).update({"hidden_until": datetime.now().date()})
    db.commit()
    assert _missing(client) == [(late, "nps")]


def test_only_a_monthly_statement_of_a_member_can_be_put_off(client, late):
    assert client.post("/inbox/missing/later", json={"member_id": late, "kind": "zerodha"}).status_code == 422
    assert client.post("/inbox/missing/later", json={"member_id": 999, "kind": "nps"}).status_code == 404
