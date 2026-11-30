"""
Transparent encryption for sensitive DB columns.
Uses Fernet (AES-128-CBC + HMAC-SHA256) with a key from FIELD_ENCRYPTION_KEY env var.

If FIELD_ENCRYPTION_KEY is not set, falls back to storing plaintext (dev-mode).
Set it to a 32-byte URL-safe base64 key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
"""
import base64
import json
import os
from typing import Any

from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator


def _get_fernet():
    # Read from env directly to avoid circular import with app.config
    key = os.environ.get("FIELD_ENCRYPTION_KEY", "")
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode() if isinstance(key, str) else key)
    except Exception:
        return None


def encrypt_value(data: Any) -> str:
    """Serialize and encrypt a value. Returns plaintext JSON if no key configured."""
    text = json.dumps(data, default=str)
    f = _get_fernet()
    if f is None:
        return text
    return f.encrypt(text.encode()).decode()


def decrypt_value(raw: str) -> Any:
    """Decrypt and deserialize a value. Handles both encrypted and plaintext JSON."""
    if not raw:
        return None
    f = _get_fernet()
    if f is not None:
        try:
            decrypted = f.decrypt(raw.encode()).decode()
            return json.loads(decrypted)
        except Exception:
            pass
    # Fallback: try plaintext JSON (pre-encryption data or no key set)
    try:
        return json.loads(raw)
    except Exception:
        return raw


class EncryptedJSON(TypeDecorator):
    """
    SQLAlchemy column type that transparently encrypts JSON values at rest.
    Stored as Text; encrypted with Fernet when FIELD_ENCRYPTION_KEY is set.
    Falls back to plaintext JSON in dev (no key configured).
    """
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt_value(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return decrypt_value(value)
