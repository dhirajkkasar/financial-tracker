"""Telling the user that something needs them, without opening the website."""
from __future__ import annotations

import logging
import subprocess
from typing import Protocol

logger = logging.getLogger(__name__)


class INotifier(Protocol):
    def notify(self, title: str, message: str) -> None: ...


class NullNotifier:
    def notify(self, title: str, message: str) -> None:
        pass


class MacNotifier:
    """A macOS notification. The text is passed as arguments, never put into the script."""

    _SCRIPT = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"

    def notify(self, title: str, message: str) -> None:
        try:
            subprocess.run(["osascript", "-e", self._SCRIPT, title, message], check=False, timeout=10, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Could not show a notification: %s", exc)
