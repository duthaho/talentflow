"""Semantic test adapter; never selected in production."""

import base64
import hashlib
import hmac
import os
from collections.abc import Sequence

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.shared.crypto.ports import (
    DataKey,
    KekVersions,
    KeyDestroyed,
    KeyVersionRetired,
    PiiIntegrityError,
    key_names,
    wrap_version,
)


class InMemoryKeyService:
    def __init__(self, *, hmac_version: int = 1, production: bool = False):
        if production:
            raise ValueError("Production forbids the memory key service")
        if hmac_version != 1:
            raise ValueError("Memory HMAC key has only version 1")
        self._keys: dict[str, list[bytes]] = {}
        self._minimum: dict[str, int] = {}
        self._hmac: dict[str, bytes] = {}

    def _versions(self, tenant_id):
        name, _ = key_names(tenant_id)
        if name not in self._keys:
            raise KeyDestroyed() from None
        return name, self._keys[name]

    def provision_tenant_keys(self, tenant_id):
        name, _ = key_names(tenant_id)
        self._keys.setdefault(name, [os.urandom(32)])
        self._hmac.setdefault(name, os.urandom(32))
        self._minimum.setdefault(name, 1)

    def _wrap(self, tenant_id, plaintext):
        name, keys = self._versions(tenant_id)
        nonce = os.urandom(12)
        payload = nonce + AESGCM(keys[-1]).encrypt(nonce, plaintext, name.encode())
        return f"vault:v{len(keys)}:" + base64.b64encode(payload).decode()

    def generate_dek(self, tenant_id):
        plaintext = os.urandom(32)
        return DataKey(plaintext, self._wrap(tenant_id, plaintext))

    def unwrap_deks(self, tenant_id: str, wrapped: Sequence[str]):
        name, keys = self._versions(tenant_id)
        result = []
        for value in wrapped:
            version = wrap_version(value)
            if version < self._minimum[name]:
                raise KeyVersionRetired() from None
            try:
                payload = base64.b64decode(value.split(":", 2)[2], validate=True)
                plaintext = AESGCM(keys[version - 1]).decrypt(
                    payload[:12], payload[12:], name.encode()
                )
                if len(plaintext) != 32:
                    raise ValueError
                result.append(bytearray(plaintext))
            except (ValueError, IndexError, InvalidTag):
                raise PiiIntegrityError() from None
        return result

    def rewrap(self, tenant_id, wrapped):
        return [
            (v, wrap_version(v))
            for key in self.unwrap_deks(tenant_id, wrapped)
            for v in [self._wrap(tenant_id, bytes(key))]
        ]

    def blind_index(self, tenant_id, inputs):
        name, _ = self._versions(tenant_id)
        return [hmac.digest(self._hmac[name], value, hashlib.sha256) for value in inputs]

    def kek_versions(self, tenant_id):
        name, keys = self._versions(tenant_id)
        return KekVersions(len(keys), self._minimum[name])

    def rotate_kek(self, tenant_id):
        _, keys = self._versions(tenant_id)
        keys.append(os.urandom(32))

    def retire_kek_versions(self, tenant_id, below):
        name, keys = self._versions(tenant_id)
        if not self._minimum[name] <= below <= len(keys):
            raise ValueError("Invalid minimum key version")
        self._minimum[name] = below

    def destroy_tenant_keys(self, tenant_id):
        name, _ = self._versions(tenant_id)
        del self._keys[name], self._hmac[name], self._minimum[name]

    def ping(self):
        pass

    def close(self):
        self._keys.clear()
        self._hmac.clear()
        self._minimum.clear()
