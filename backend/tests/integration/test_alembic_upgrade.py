"""A fresh SQLite database must reach the current schema (the documented setup)."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_fresh_sqlite_database_upgrades_to_head(tmp_path):
    db = tmp_path / "fresh.db"
    run = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{db}"}, capture_output=True, text=True,
    )
    assert run.returncode == 0, run.stderr[-1500:]
    with sqlite3.connect(db) as conn:
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"itr_returns", "tax_loss_carryforwards", "transactions"} <= tables
