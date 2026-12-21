"""What the mailbox can bring comes by email. Typing and uploading are for the rest, after seeing the risk."""
import pytest

from app.api.dependencies import get_backup, get_secret_store
from app.main import app
from app.models.asset import AssetClass, AssetType
from app.repositories.unit_of_work import UnitOfWork
from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD
from tests.factories import make_member
from tests.fd_advices import hdfc
from tests.inbox_fakes import FakeSecretStore, mail
from tests.integration.test_inbox_check import FakeBackup, api, backup, box, check, members  # noqa: F401  (fixtures)

HEAD = "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time\n"
BUY = "ACME,INE000A01010,2026-03-24,NSE,EQ,EQ,buy,false,100,10,1,1,2026-03-24T10:31:34\n"
SELL = "ACME,INE000A01010,2026-04-24,NSE,EQ,EQ,sell,false,150,10,2,2,2026-04-24T10:31:34\n"


@pytest.fixture(autouse=True)
def rules_on(monkeypatch):
    monkeypatch.delenv("ALLOW_MANUAL_ENTRY", raising=False)


@pytest.fixture
def server(client, db):
    """No mailbox set up."""
    store, copies = FakeSecretStore(), FakeBackup()
    app.dependency_overrides[get_secret_store] = lambda: store
    app.dependency_overrides[get_backup] = lambda: copies
    client.store, client.backup, client.member = store, copies, make_member(db).id
    db.commit()
    return client


def connect(server):
    server.store.values.update({ADDRESS: "box@home.example", APP_PASSWORD: "x"})


def asset(db, kind, identifier=None, member=1):
    with UnitOfWork(db) as uow:
        return uow.assets.create(name=f"A {kind}", identifier=identifier, asset_type=AssetType[kind], asset_class=AssetClass.EQUITY,
                                 currency="INR", is_active=True, member_id=member).id


def new(server, kind, confirm=False, **extra):
    return server.post(f"/assets?confirm={str(confirm).lower()}", json={"name": "X", "asset_type": kind, "asset_class": "EQUITY",
                                                                        "member_id": server.member, **extra})


BLOCKED = ["STOCK_IN", "STOCK_US", "RSU", "MF", "NPS", "EPF", "PPF"]


@pytest.mark.parametrize("kind", BLOCKED)
def test_what_has_a_statement_cannot_be_typed_in(server, db, kind):
    r = new(server, kind, confirm=True)
    assert r.status_code == 403 and "statement" in r.text
    a = asset(db, kind, member=server.member)
    txn = {"type": "BUY", "date": "2026-01-01", "units": 1, "price_per_unit": 1, "amount_inr": -1}
    calls = [server.post(f"/assets/{a}/transactions?confirm=true", json=txn), server.put(f"/assets/{a}?confirm=true", json={"identifier": "Y"}),
             server.delete(f"/assets/{a}?confirm=true"), server.put(f"/assets/{a}/transactions/1?confirm=true", json=txn),
             server.delete(f"/assets/{a}/transactions/1?confirm=true"),
             server.post(f"/assets/{a}/valuations?confirm=true", json={"date": "2026-01-01", "value_inr": 5, "source": "manual"}),
             server.delete(f"/assets/{a}/valuations/1?confirm=true")]
    assert [c.status_code for c in calls] == [403] * 7


@pytest.mark.parametrize("kind", ["REAL_ESTATE", "GOLD", "SGB", "RD"])
def test_what_has_none_is_saved_once_the_risk_was_shown(server, kind):
    r = new(server, kind)
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFIRMATION_NEEDED" and "Nothing checks" in r.text
    r = new(server, kind, confirm=True)
    assert r.status_code == 201
    txn = {"type": "BUY", "date": "2026-01-01", "units": 1, "price_per_unit": 1, "amount_inr": -1}
    path = f"/assets/{r.json()['id']}/transactions"
    assert server.post(path, json=txn).status_code == 409
    assert server.post(path + "?confirm=true", json=txn).status_code == 201


def test_gold_etf_is_a_demat_holding_and_not_typed_in(server, db):
    a = asset(db, "GOLD", "INF000G01015", server.member)
    assert server.put(f"/assets/{a}?confirm=true", json={"name": "Z"}).status_code == 403
    assert new(server, "GOLD", confirm=True, identifier="INF000G01015").status_code == 403


@pytest.mark.parametrize("bank, status", [("HDFC", 403), ("State Bank of India", 403), ("icici bank", 403), ("Other Co-op", 201)])
def test_a_deposit_is_typed_in_only_for_a_bank_without_a_reader(server, bank, status):
    a = new(server, "FD", confirm=True).json()["id"]
    terms = {"bank": bank, "fd_type": "FD", "principal_amount": 1000, "interest_rate_pct": 7, "compounding": "QUARTERLY",
             "start_date": "2026-01-01", "maturity_date": "2027-01-01"}
    assert server.post(f"/assets/{a}/fd-detail?confirm=true", json=terms).status_code == status
    seen = server.get("/entry-rules", params={"asset_type": "FD", "bank": bank}).json()
    assert seen["status"] == ("blocked" if status == 403 else "confirm") and seen["message"]


def test_the_server_can_be_opened_for_a_repair(server, monkeypatch):
    monkeypatch.setenv("ALLOW_MANUAL_ENTRY", "1")
    assert new(server, "STOCK_IN").status_code == 201


def upload(server, content, source="zerodha", fmt="csv", member=None):
    return server.post(f"/import/preview-file?source={source}&format={fmt}&member_id={member or server.member}", files={"file": (f"f.{fmt}", content)})


def test_with_a_mailbox_files_come_by_email(server):
    connect(server)
    r = upload(server, HEAD + BUY)
    assert r.status_code == 403 and "Email it" in r.text
    # These need a rate typed in, which an email cannot carry.
    r = server.post(f"/import/preview-file?source=ibkr&format=csv&member_id={server.member}", files={"file": ("t.csv", b"x")})
    assert r.status_code != 403


def test_the_email_route_works_for_a_tradebook(api, box, db):
    box.deliver(mail("asha@home.example", ("t.csv", (HEAD + BUY).encode())))
    [f] = check(api)["files"]
    assert (f["status"], f["added"]) == ("saved", 1)


def test_clean_upload_is_backed_up_and_saved(server):
    p = upload(server, HEAD + BUY).json()
    assert p["risks"] == [] and server.backup.taken == 0
    assert server.post(f"/import/commit-file/{p['preview_id']}").json()["inserted"] == 1
    assert server.backup.taken == 1


def test_risky_upload_needs_a_second_yes(server, db):
    p = upload(server, HEAD + BUY + SELL).json()
    assert len(p["risks"]) == 1 and "50 more units sold than bought" in p["risks"][0]
    r = server.post(f"/import/commit-file/{p['preview_id']}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFIRMATION_NEEDED" and "sold than bought" in r.text
    assert server.backup.taken == 0 and UnitOfWork(db).assets.list(active=None) == []
    assert server.post(f"/import/commit-file/{p['preview_id']}?accept_risks=true").json()["inserted"] == 2


def test_upload_shows_the_same_doubts_as_the_mailbox(server):
    p = upload(server, hdfc(maturity="2,99,746.00"), "hdfc_fd", "pdf").json()
    assert any("maturity amount" in r for r in p["risks"])
