"""Shared cryptographic envelope, error, and timestamp helpers for handoff & full backup.

Placed outside ``src.webui.services`` so sibling service modules (``handoff_sync`` and
``full_backup``) share these primitives without introducing ``service -> service`` coupling.
"""

from __future__ import annotations

from datetime import datetime, timezone
import secrets
from typing import Any


DFHE1_MAGIC = b"DFHE1"


class HandoffError(Exception):
    """Structured error raised by cross-device handoff and full-backup operations."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def encrypt_handoff_payload(raw_bytes: bytes, passphrase: str) -> bytes:
    """Encrypt an archive using PBKDF2-HMAC-SHA256 + AES-256-GCM (format DFHE1)."""
    if not passphrase:
        return raw_bytes
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    key = kdf.derive(passphrase.encode("utf-8"))
    ciphertext = AESGCM(key).encrypt(nonce, raw_bytes, DFHE1_MAGIC)
    return DFHE1_MAGIC + salt + nonce + ciphertext


def decrypt_handoff_payload(payload: bytes, passphrase: str) -> bytes:
    """Decrypt a DFHE1 envelope or pass through unencrypted zip payloads."""
    if not payload.startswith(DFHE1_MAGIC):
        return payload
    if not passphrase:
        raise HandoffError("HANDOFF_PASSPHRASE_REQUIRED", "Encrypted handoff package requires passphrase", status=400)
    if len(payload) < len(DFHE1_MAGIC) + 16 + 12 + 16:
        raise HandoffError("HANDOFF_CORRUPT_ENVELOPE", "Encrypted handoff package is truncated", status=400)
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    offset = len(DFHE1_MAGIC)
    salt = payload[offset : offset + 16]
    nonce = payload[offset + 16 : offset + 28]
    ciphertext = payload[offset + 28 :]
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    key = kdf.derive(passphrase.encode("utf-8"))
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, DFHE1_MAGIC)
    except Exception as exc:
        raise HandoffError(
            "HANDOFF_DECRYPT_FAILED",
            "Failed to decrypt handoff package (wrong passphrase or corrupted data)",
            status=400,
        ) from exc
