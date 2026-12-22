import os
import sqlite3
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.repositories.local_backup import LocalBackup


def test_copies_recent_changes_and_keeps_only_its_last_six(tmp_path):
    path = tmp_path / "data.db"
    writer = sqlite3.connect(path)
    writer.execute("pragma journal_mode=wal"); writer.execute("pragma wal_autocheckpoint=0")
    writer.execute("create table t (n)")
    folder = tmp_path / "inbox-backups"
    folder.mkdir()
    (folder / "mine.db").write_text("not made by the tracker")
    now = [datetime(2026, 12, 21, 10)]
    db = sessionmaker(create_engine(f"sqlite:///{path}"))()
    backup = LocalBackup(db, clock=lambda: now[0])
    made = []
    for n in range(8):
        writer.execute("insert into t values (?)", (n,)); writer.commit()       # still only in the -wal file
        now[0] += timedelta(minutes=1)
        made.append(backup.take())
    assert sorted(p.name for p in folder.iterdir()) == sorted([*(os.path.basename(m) for m in made[-6:]), "mine.db"])
    with sqlite3.connect(made[-1]) as copy:
        assert copy.execute("select count(*) from t").fetchone() == (8,)
    assert os.stat(made[-1]).st_mode & 0o077 == 0


def test_a_database_in_memory_has_nothing_to_copy():
    assert LocalBackup(sessionmaker(create_engine("sqlite://"))()).take() is None
