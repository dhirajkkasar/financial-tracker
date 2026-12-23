from app.engine.family_info import Card, Holding, missing_cards


def _gaps(holdings, cards=()):
    return [(g.member_id, g.category, g.holding) for g in missing_cards(holdings, cards)]


def test_each_fund_house_needs_a_card_once():
    funds = [Holding(1, "MF", "Edelweiss Liquid Fund"), Holding(1, "MF", "Edelweiss Mid Cap Fund"),
             Holding(1, "MF", "UTI Nifty 50 Index Fund")]
    assert _gaps(funds, [Card(1, "MF_FOLIO", "UTI")]) == [(1, "MF_FOLIO", "Edelweiss")]


def test_a_deposit_needs_a_card_for_its_bank():
    deposits = [Holding(1, "FD", "FD 1", bank="HDFC Bank"), Holding(1, "RD", "RD 1", bank="SBI")]
    assert _gaps(deposits, [Card(1, "BANK", "HDFC")]) == [(1, "BANK", "SBI")]


def test_a_card_of_another_member_does_not_count_but_a_shared_one_does():
    deposit = [Holding(2, "FD", "FD 1", bank="SBI")]
    assert _gaps(deposit, [Card(1, "BANK", "SBI")]) == [(2, "BANK", "SBI")]
    assert _gaps(deposit, [Card(None, "BANK", "SBI")]) == []


def test_a_name_inside_another_word_does_not_count():
    assert _gaps([Holding(1, "STOCK_US", "Agilent", identifier="A")],
                 [Card(1, "ACCOUNT", "A broker holding AMZN")]) == []
    assert _gaps([Holding(1, "STOCK_US", "Ford", identifier="F")],
                 [Card(1, "ACCOUNT", "Fidelity")]) == [(1, "ACCOUNT", "F")]


def test_shares_bonds_and_gold_etfs_need_the_demat_account():
    held = [Holding(1, "STOCK_IN", "Some Co"), Holding(1, "SGB", "SGB 2029"),
            Holding(1, "GOLD", "Gold ETF", identifier="INF000A00000")]
    assert _gaps(held) == [(1, "ACCOUNT", "Demat account")]
    assert _gaps(held, [Card(1, "ACCOUNT", "Zerodha Demat / Trading")]) == []


def test_retirement_accounts_are_found_by_their_name_or_number():
    held = [Holding(1, "NPS", "Scheme E"), Holding(1, "EPF", "EPF"), Holding(1, "PPF", "PPF")]
    assert _gaps(held) == [(1, "ACCOUNT", "NPS"), (1, "ACCOUNT", "EPF"), (1, "ACCOUNT", "PPF")]
    assert _gaps(held, [Card(1, "EMPLOYER", "Employment UAN PRAN (NPS)"), Card(1, "BANK", "SBI (PPF)")]) == []


def test_physical_gold_and_property():
    held = [Holding(1, "GOLD", "Physical Gold"), Holding(1, "REAL_ESTATE", "Lakeview Flat 4")]
    assert _gaps(held) == [(1, "ACCOUNT", "Physical gold"), (1, "PROPERTY", "Lakeview Flat 4")]
    assert _gaps(held, [Card(None, "DOCUMENT", "Locker: gold"), Card(None, "PROPERTY", "Lakeview Society")]) == []
