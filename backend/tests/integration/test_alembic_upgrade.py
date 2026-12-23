"""A fresh SQLite database must reach the current schema (the documented setup)."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from app.models import ImportBatch, ImportChange, InboxFile, InboxMessage, MemberAddress

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade(db, revision="head"):
    run = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision], cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{db}"}, capture_output=True, text=True,
    )
    assert run.returncode == 0, run.stderr[-1500:]


def _tables(conn):
    return {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}


def test_fresh_sqlite_database_upgrades_to_head(tmp_path):
    db = tmp_path / "fresh.db"
    _upgrade(db)
    with sqlite3.connect(db) as conn:
        assert {"itr_returns", "tax_loss_carryforwards", "transactions",
                "import_batches", "import_changes", "inbox_messages", "inbox_files", "member_addresses"} <= _tables(conn)


def test_database_in_use_gains_import_batches_and_keeps_its_rows(tmp_path):
    db = tmp_path / "used.db"
    _upgrade(db, "e7a1b2c3d4f5")
    with sqlite3.connect(db) as conn:
        assert "import_batches" not in _tables(conn)
        conn.execute("insert into members (pan, name, is_default, created_at) "
                     "values ('ABCDE1234F', 'Asha', 1, '2026-01-01 00:00:00')")
        conn.execute("insert into assets (member_id, name, asset_type, asset_class, currency, is_active, created_at) "
                     "values (1, 'ACME', 'STOCK_IN', 'EQUITY', 'INR', 1, '2026-01-01 00:00:00')")
        before = conn.execute("select * from assets").fetchall()
    _upgrade(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("select * from assets").fetchall() == before
        for model in (ImportBatch, ImportChange, InboxFile, InboxMessage, MemberAddress):
            columns = {r[1] for r in conn.execute(f"pragma table_info({model.__tablename__})")}
            assert columns == {c.name for c in model.__table__.columns}


def test_household_data_survives_the_goal_and_target_migrations(tmp_path):
    """Goals keep their rows and gain a monthly amount; the new tables match their models."""
    from app.models import AllocationPlan, Goal, StatementReminder, TaxPayment

    db = tmp_path / "used.db"
    _upgrade(db, "a7c2e9d4b6f1")
    with sqlite3.connect(db) as conn:
        conn.execute("insert into goals (name, target_amount_inr, target_date, assumed_return_pct, created_at) "
                     "values ('Retirement', 100, '2040-01-01', 9.5, '2026-01-01 00:00:00')")
    _upgrade(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("select name, assumed_return_pct, monthly_contribution_inr from goals").fetchall() == [
            ("Retirement", 9.5, 0)]
        for model in (AllocationPlan, Goal, StatementReminder, TaxPayment):
            columns = {r[1] for r in conn.execute(f"pragma table_info({model.__tablename__})")}
            assert columns == {c.name for c in model.__table__.columns}
