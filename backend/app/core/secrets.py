from __future__ import annotations

import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

_KEYRING_SERVICE = "ScoreOS"
_KEYRING_USERNAME = "master_fernet_key_v1"


class SecretStore:
    """Encrypts sensitive provider credentials at rest locally.

    Master key resolution order:
    1. OS keyring (Windows Credential Manager / macOS Keychain / SecretService)
    2. Restricted local keyfile inside ``data/config/secret.key`` (git-ignored)
    """

    def __init__(self, key_file_path: Path, use_keyring: bool = True) -> None:
        self._key_file_path = key_file_path
        self._use_keyring = use_keyring
        self._fernet: Fernet | None = None

    def _should_use_keyring(self) -> bool:
        if not self._use_keyring:
            return False
        env_flag = os.environ.get("SCOREOS_USE_KEYRING", "").strip().lower()
        if env_flag in ("0", "false", "no", "off"):
            return False
        # Skip OS keyring inside containers/headless Linux where DBus can hang
        if Path("/.dockerenv").exists():
            return False
        if os.name != "nt" and not os.environ.get("DISPLAY") and not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return False
        return True

    def _load_or_create_key(self) -> bytes:
        if self._should_use_keyring():
            try:
                import keyring  # type: ignore

                stored = keyring.get_password(_KEYRING_SERVICE, _KEYRING_USERNAME)
                if stored:
                    return stored.encode("utf-8")
                if not self._key_file_path.exists():
                    new_key = Fernet.generate_key()
                    keyring.set_password(_KEYRING_SERVICE, _KEYRING_USERNAME, new_key.decode("utf-8"))
                    return new_key
            except Exception as exc:
                logger.debug("OS keyring unavailable, falling back to local keyfile: %s", exc)

        if self._key_file_path.exists():
            raw = self._key_file_path.read_bytes().strip()
            if raw:
                return raw

        self._key_file_path.parent.mkdir(parents=True, exist_ok=True)
        new_key = Fernet.generate_key()
        self._key_file_path.write_bytes(new_key)
        try:
            os.chmod(self._key_file_path, 0o600)
        except OSError:
            pass
        return new_key

    @property
    def fernet(self) -> Fernet:
        if self._fernet is None:
            self._fernet = Fernet(self._load_or_create_key())
        return self._fernet

    def encrypt(self, plaintext: str | None) -> str | None:
        if not plaintext or not plaintext.strip():
            return None
        return self.fernet.encrypt(plaintext.strip().encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str | None) -> str | None:
        if not ciphertext:
            return None
        try:
            return self.fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            logger.error("Failed to decrypt stored API key: %s", exc)
            return None
