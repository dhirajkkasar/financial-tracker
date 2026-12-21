"""A local copy of the database, taken before the inbox writes to it."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Protocol

from sqlalchemy.orm import Session

_KEEP = 6


class IBackup(Protocol):
    def take(self) -> Optional[str]:
        """Where the copy is, or None when there is no database file. Raises OSError or sqlite3.Error."""
        ...


class LocalBackup:
    def __init__(self, db: Session, clock: Callable[[], datetime] = datetime.now):
        self._url = db.get_bind().url
        self._clock = clock

    def take(self) -> Optional[str]:
        path = self._url.database
        if self._url.get_backend_name() != "sqlite" or not path or path == ":memory:":
            return None
        path = Path(path).resolve()
        folder = path.parent / "inbox-backups"
        folder.mkdir(mode=0o700, exist_ok=True)
        prefix = f"{path.stem}.before-inbox-"
        target = folder / f"{prefix}{self._clock():%Y%m%d-%H%M%S}.db"
        unfinished = target.with_suffix(".tmp")
        os.close(os.open(unfinished, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600))
        # SQLite's own copy includes changes still in the -wal file, which copying the file would miss.
        with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(unfinished)) as dst:
            src.backup(dst)
        unfinished.replace(target)
        for old in sorted(folder.glob(f"{prefix}*.db"))[:-_KEEP]:
            old.unlink()
        return str(target)
