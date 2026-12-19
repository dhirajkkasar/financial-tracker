from datetime import date


def make_asset(**overrides):
    return {"name": "Test Asset", "asset_type": "STOCK_IN",
            "asset_class": "EQUITY", "identifier": "RELIANCE", **overrides}


def make_transaction(**overrides):
    return {"type": "BUY", "date": "2023-01-01",
            "units": 10.0, "price_per_unit": 2500.0,
            "amount_inr": -25000.0, "charges_inr": 0.0, **overrides}


def make_cashflow(date_, amount):
    return (date_, amount)


def make_member(db, pan="ABCDE1234F", name="Test Member", **overrides):
    """Create and flush a Member on the given session; returns the ORM object."""
    from app.models.member import Member

    member = Member(pan=pan, name=name, **overrides)
    db.add(member)
    db.flush()
    return member


# Everything a return must state about its taxpayer before it can be generated.
ITR_IDENTITY = {
    "dob": "1985-04-12", "aadhaar": "999999990019",
    "address": {"line1": "1 Test Road", "line2": "Indiranagar", "city": "Bengaluru",
                "state_code": "29", "pin": 560038, "mobile": "9876543210",
                "email": "taxpayer@example.com"},
    "bank_accounts": [{"bank_name": "Test Bank", "account_number": "123456789", "ifsc": "TEST0000001",
                       "is_refund_account": True}],
    "verification": {"father_name": "Test Father"},
}
