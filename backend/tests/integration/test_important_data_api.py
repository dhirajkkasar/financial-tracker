import pytest


def make_important_data(**overrides):
    return {
        "category": "BANK",
        "label": "HDFC Savings",
        "fields": {"account_number": "12345", "ifsc": "HDFC0001234"},
        **overrides,
    }


def test_create_important_data(client):
    resp = client.post("/important-data", json=make_important_data())
    assert resp.status_code == 201
    data = resp.json()
    assert data["label"] == "HDFC Savings"
    assert data["category"] == "BANK"
    assert data["fields"]["account_number"] == "12345"


def test_list_by_category(client):
    client.post("/important-data", json=make_important_data(category="BANK", label="HDFC"))
    client.post("/important-data", json=make_important_data(category="IDENTITY", label="PAN", fields={"pan": "ABCDE1234F"}))

    resp = client.get("/important-data?category=BANK")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["category"] == "BANK"


def test_update_important_data(client):
    create_resp = client.post("/important-data", json=make_important_data())
    item_id = create_resp.json()["id"]

    resp = client.put(f"/important-data/{item_id}", json={"label": "Updated Label"})
    assert resp.status_code == 200
    assert resp.json()["label"] == "Updated Label"


def test_delete_important_data(client):
    create_resp = client.post("/important-data", json=make_important_data())
    item_id = create_resp.json()["id"]

    del_resp = client.delete(f"/important-data/{item_id}")
    assert del_resp.status_code == 204

    get_resp = client.get(f"/important-data/{item_id}")
    assert get_resp.status_code == 404


def test_get_important_data_not_found(client):
    resp = client.get("/important-data/99999")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_list_all_without_filter(client):
    client.post("/important-data", json=make_important_data(label="Item 1"))
    client.post("/important-data", json=make_important_data(label="Item 2"))
    resp = client.get("/important-data")
    assert resp.status_code == 200
    assert len(resp.json()) == 2


# ── whose card it is, and the kinds of card ───────────────────────────────

def _member(client, pan="ABCDE1234F", name="Asha"):
    return client.post("/members", json={"pan": pan, "name": name}).json()["id"]


def test_a_card_belongs_to_a_member_or_is_shared(client):
    asha = _member(client)
    own = client.post("/important-data", json=make_important_data(member_id=asha)).json()
    shared = client.post("/important-data", json=make_important_data(category="UTILITY", label="Electricity")).json()

    assert own["member_id"] == asha
    assert shared["member_id"] is None


def test_an_update_changes_only_what_is_sent_and_null_makes_a_card_shared(client):
    asha = _member(client)
    card = client.post("/important-data", json=make_important_data(member_id=asha, notes="Joint account")).json()

    renamed = client.put(f"/important-data/{card['id']}", json={"label": "Renamed"}).json()
    assert (renamed["member_id"], renamed["notes"]) == (asha, "Joint account")

    cleared = client.put(f"/important-data/{card['id']}", json={"member_id": None, "notes": None}).json()
    assert (cleared["member_id"], cleared["notes"], cleared["label"]) == (None, None, "Renamed")


def test_a_name_or_category_cannot_be_emptied(client):
    card = client.post("/important-data", json=make_important_data()).json()
    for body in ({"label": None}, {"label": "  "}, {"category": None}):
        assert client.put(f"/important-data/{card['id']}", json=body).status_code == 422
    assert client.post("/important-data", json=make_important_data(label=" ")).status_code == 422


def test_an_unknown_member_is_refused(client):
    assert client.post("/important-data", json=make_important_data(member_id=99)).status_code == 404
    card = client.post("/important-data", json=make_important_data()).json()
    assert client.put(f"/important-data/{card['id']}", json={"member_id": 99}).status_code == 404


@pytest.mark.parametrize("category", [
    "EMPLOYER", "CARD", "LOAN", "PROPERTY", "VEHICLE", "UTILITY", "CONTACT", "DOCUMENT", "LINK",
])
def test_every_kind_of_card_is_kept(client, category):
    client.post("/important-data", json=make_important_data(category=category))
    assert [c["category"] for c in client.get(f"/important-data?category={category}").json()] == [category]


def test_holdings_no_card_mentions_are_listed_per_member(client):
    asha = _member(client)
    client.post("/assets", json={"name": "Acme Inc", "identifier": "ACME", "asset_type": "STOCK_US",
                                 "asset_class": "EQUITY", "currency": "USD", "member_id": asha})
    client.post("/assets", json={"name": "Old Inc", "identifier": "OLD", "asset_type": "STOCK_US",
                                 "asset_class": "EQUITY", "currency": "USD", "member_id": asha, "is_active": False})

    assert client.get("/important-data/gaps").json() == [
        {"member_id": asha, "category": "ACCOUNT", "holding": "ACME"}]

    client.post("/important-data", json=make_important_data(
        category="ACCOUNT", label="A broker", fields={"Holds": "ACME"}, member_id=asha))
    assert client.get("/important-data/gaps").json() == []
