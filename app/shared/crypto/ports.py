"""Framework-free key-service contract. Errors never accept sensitive payloads."""

import re
from collections.abc import Sequence
from typing import NamedTuple, Protocol
from uuid import UUID


class KeyServiceUnavailable(Exception):
    def __init__(self):
        super().__init__("Key service is unavailable")


class KeyAccessDenied(KeyServiceUnavailable):
    pass


class KeyDestroyed(Exception):
    def __init__(self):
        super().__init__("Key is unavailable")


class PiiIntegrityError(Exception):
    def __init__(self):
        super().__init__("PII integrity check failed")


class KeyVersionRetired(KeyServiceUnavailable):
    pass


def key_names(tenant_id: str) -> tuple[str, str]:
    tenant = str(UUID(tenant_id))
    return f"tf-kek-{tenant}", f"tf-hmac-{tenant}"


def wrap_version(wrapped: str) -> int:
    match = re.fullmatch(r"vault:v([1-9][0-9]*):[A-Za-z0-9+/=]+", wrapped)
    if not match:
        raise PiiIntegrityError() from None
    return int(match[1])


class DataKey:
    __slots__ = ("plaintext", "wrapped", "kek_version")

    def __init__(self, plaintext: bytes | bytearray, wrapped: str):
        if len(plaintext) != 32:
            raise PiiIntegrityError() from None
        self.kek_version = wrap_version(wrapped)
        self.plaintext = bytearray(plaintext)
        self.wrapped = wrapped

    def __repr__(self):
        return "DataKey(<redacted>)"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("DataKey cannot be serialized") from None


class KekVersions(NamedTuple):
    latest: int
    min_decryption_version: int


class KeyService(Protocol):
    def generate_dek(self, tenant_id: str) -> DataKey: ...
    def unwrap_deks(self, tenant_id: str, wrapped: Sequence[str]) -> list[bytearray]: ...
    def rewrap(self, tenant_id: str, wrapped: Sequence[str]) -> list[tuple[str, int]]: ...
    def blind_index(self, tenant_id: str, inputs: Sequence[bytes]) -> list[bytes]: ...
    def kek_versions(self, tenant_id: str) -> KekVersions: ...
    def rotate_kek(self, tenant_id: str) -> None: ...
    def retire_kek_versions(self, tenant_id: str, below: int) -> None: ...
    def provision_tenant_keys(self, tenant_id: str) -> None: ...
    def destroy_tenant_keys(self, tenant_id: str) -> None: ...
    def ping(self) -> None: ...
    def close(self) -> None: ...
