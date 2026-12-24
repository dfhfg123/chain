"""Local secret encryption helpers (Fernet key stored with 0600 permissions)."""
from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken

from . import config


def _key() -> bytes:
    path = config.secret_key_path()
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(key)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return key


def encrypt_text(plain: str | None) -> str | None:
    if plain is None or plain == "":
        return None
    return Fernet(_key()).encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_text(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return Fernet(_key()).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, Exception):
        return None
