"""Strict v1 AES-256-GCM codec; no caller-supplied nonce or plaintext fallback."""

import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.shared.crypto.ports import PiiIntegrityError


def associated_data(*, table: str, column: str, tenant_id: str, row_id: str) -> bytes:
    parts = ("v1", table, column, tenant_id, row_id)
    return b"".join(struct.pack(">I", len(part.encode())) + part.encode() for part in parts)


def seal(plaintext: str, key: bytes | bytearray, *, aad: bytes) -> bytes:
    if len(key) != 32:
        raise PiiIntegrityError() from None
    nonce = os.urandom(12)
    return b"v1:" + nonce + AESGCM(bytes(key)).encrypt(nonce, plaintext.encode(), aad)


def open_value(value: bytes, key: bytes | bytearray, *, aad: bytes) -> str:
    if not value.startswith(b"v1:") or len(value) < 31 or len(key) != 32:
        raise PiiIntegrityError() from None
    try:
        return AESGCM(bytes(key)).decrypt(value[3:15], value[15:], aad).decode()
    except (InvalidTag, ValueError, UnicodeError):
        raise PiiIntegrityError() from None
