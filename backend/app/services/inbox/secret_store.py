"""Where the mailbox password and the statement passwords live: never the database, .env or logs."""
from __future__ import annotations

from typing import Optional, Protocol

from app.middleware.error_handler import AppError

SERVICE = "fintrack-inbox"


class SecretStoreError(AppError):
    status_code = 503
    code = "SECRET_STORE_UNAVAILABLE"


class ISecretStore(Protocol):
    def get(self, name: str) -> Optional[str]: ...
    def set(self, name: str, value: str) -> None: ...


class KeychainSecretStore:
    """The macOS login Keychain, one item per secret."""

    def get(self, name: str) -> Optional[str]:
        return self._call("get_password", name)

    def set(self, name: str, value: str) -> None:
        self._call("set_password", name, value)

    @staticmethod
    def _call(method: str, *args):
        try:
            from keyring.backends.macOS import Keyring     # installed on macOS only
        except ImportError as exc:
            raise SecretStoreError("The statements inbox needs the macOS Keychain, which this machine lacks.") from exc
        try:
            return getattr(Keyring(), method)(SERVICE, *args)
        except Exception as exc:
            raise SecretStoreError("The Keychain refused access. Unlock it, choose Allow, and try again.") from exc
