"""Transit adapter. Response bodies and credentials never cross the error boundary."""

import base64
import logging
import re
import threading
import time
from collections.abc import Sequence
from contextlib import contextmanager

import httpx
from opentelemetry import trace
from prometheus_client import Counter, Gauge

from app.shared.crypto.ports import (
    DataKey,
    KekVersions,
    KeyAccessDenied,
    KeyDestroyed,
    KeyServiceUnavailable,
    KeyVersionRetired,
    PiiIntegrityError,
    key_names,
    wrap_version,
)

OPERATIONS = Counter(
    "key_service_operations_total", "Key service operations", ["operation", "outcome"]
)
UP = Gauge("talentflow_key_service_up", "OpenBao health probe")
logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)


class OpenBaoKeyService:
    def __init__(
        self,
        *,
        address: str,
        role_id: str = "",
        secret_id: str = "",
        token: str = "",
        mount: str = "transit",
        hmac_version: int = 1,
        timeout: float = 2,
        transport=None,
    ):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", mount) or hmac_version < 1 or not 0 < timeout <= 2:
            raise ValueError("Invalid key service configuration")
        if token and (role_id or secret_id):
            raise ValueError("Key service authentication is mutually exclusive")
        for name in ("httpx", "httpcore", "urllib3", "hvac"):
            logging.getLogger(name).setLevel(logging.WARNING)
        self._client = httpx.Client(
            base_url=address.rstrip("/") + "/v1/",
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )
        self._role_id, self._secret_id = role_id, secret_id
        self._token, self._operator_token = token, bool(token)
        self._refresh_at, self._expires_at = 0.0, 0.0
        self._lock = threading.RLock()
        self._mount, self._hmac_version = mount, hmac_version
        self._probe_at, self._probe_ok = 0.0, False

    @contextmanager
    def _operation(self, operation, tenant_id="", batch_size=1):
        # No record_exception: even sanitized exceptions may retain a raw client context.
        with tracer.start_as_current_span(
            f"keyservice.{operation}", record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attributes(
                {"operation": operation, "tenant_id": tenant_id, "batch_size": batch_size}
            )
            outcome = "ok"
            try:
                yield span
            except KeyAccessDenied:
                outcome = "forbidden"
                logger.error("Key service authorization failed")
                raise
            except PiiIntegrityError:
                outcome = "integrity_error"
                logger.error("Key service integrity check failed")
                raise
            except Exception:
                outcome = "unavailable"
                raise
            finally:
                span.set_attribute("outcome", outcome)
                OPERATIONS.labels(operation, outcome).inc()

    def _send(self, method, path, *, payload=None, token="", missing_ok=False):
        __tracebackhide__ = True  # pytest must not print credential-bearing call arguments
        try:
            response = self._client.request(
                method, path, json=payload, headers={"X-Vault-Token": token} if token else {}
            )
        except httpx.HTTPError:
            raise KeyServiceUnavailable() from None
        if response.status_code == 403:
            raise KeyAccessDenied() from None
        if response.status_code == 404:
            if missing_ok:
                return None
            raise KeyDestroyed() from None
        if response.status_code >= 500 or response.status_code in (429, 401):
            raise KeyServiceUnavailable() from None
        if response.status_code >= 400:
            if "encryption key not found" in response.text:
                raise KeyDestroyed() from None
            # Known version-retirement text is inspected but never carried into errors.
            if (
                "minimum decryption version" in response.text
                or "ciphertext or key version" in response.text
            ):
                raise KeyVersionRetired() from None
            raise PiiIntegrityError() from None
        if response.status_code == 204:
            return {}
        try:
            return response.json()
        except ValueError:
            raise KeyServiceUnavailable() from None

    def _authenticate(self):
        __tracebackhide__ = True
        with self._lock:
            if self._operator_token:
                if self._expires_at and time.monotonic() >= self._expires_at:
                    raise KeyServiceUnavailable() from None
                return self._token
            now = time.monotonic()
            if self._token and now < self._refresh_at:
                return self._token
            if self._token and now < self._expires_at:
                try:
                    result = self._send(
                        "POST", "auth/token/renew-self", token=self._token, payload={}
                    )
                except KeyServiceUnavailable:
                    self._token = ""
                else:
                    self._set_token(result)
                    return self._token
            if not self._role_id or not self._secret_id:
                raise KeyServiceUnavailable() from None
            result = self._send(
                "POST",
                "auth/approle/login",
                payload={"role_id": self._role_id, "secret_id": self._secret_id},
            )
            self._set_token(result)
            return self._token

    def _set_token(self, result):
        __tracebackhide__ = True
        try:
            auth = result["auth"]
            ttl = int(auth["lease_duration"])
            if not 0 < ttl <= 3600:
                raise ValueError
            self._token = auth["client_token"]
            self._expires_at = time.monotonic() + ttl
            self._refresh_at = time.monotonic() + ttl * 2 / 3
        except (KeyError, ValueError, TypeError):
            raise KeyServiceUnavailable() from None

    def _request(self, method, path, payload=None, *, missing_ok=False):
        __tracebackhide__ = True
        result = self._send(
            method,
            f"{self._mount}/{path}",
            payload=payload,
            token=self._authenticate(),
            missing_ok=missing_ok,
        )
        return result

    @staticmethod
    def _decode(value):
        try:
            decoded = base64.b64decode(value, validate=True)
            if len(decoded) != 32:
                raise ValueError
            return bytearray(decoded)
        except (ValueError, TypeError):
            raise PiiIntegrityError() from None

    def _batch(self, path, inputs, **params):
        if not inputs:
            return []
        result = self._request("POST", path, {"batch_input": inputs, **params})
        try:
            batch = result["data"]["batch_results"]
            if len(batch) != len(inputs) or any(
                not isinstance(item, dict) or "error" in item for item in batch
            ):
                raise ValueError
            return batch
        except (KeyError, TypeError, ValueError):
            raise PiiIntegrityError() from None

    def generate_dek(self, tenant_id):
        name, _ = key_names(tenant_id)
        with self._operation("datakey", tenant_id):
            result = self._request("POST", f"datakey/plaintext/{name}", {"bits": 256})
            try:
                data = result["data"]
                return DataKey(self._decode(data["plaintext"]), data["ciphertext"])
            except (KeyError, TypeError):
                raise PiiIntegrityError() from None

    def unwrap_deks(self, tenant_id: str, wrapped: Sequence[str]):
        name, _ = key_names(tenant_id)
        with self._operation("decrypt", tenant_id, len(wrapped)):
            return [
                self._decode(item.get("plaintext"))
                for item in self._batch(f"decrypt/{name}", [{"ciphertext": v} for v in wrapped])
            ]

    def rewrap(self, tenant_id, wrapped):
        name, _ = key_names(tenant_id)
        with self._operation("rewrap", tenant_id, len(wrapped)):
            try:
                return [
                    (item["ciphertext"], wrap_version(item["ciphertext"]))
                    for item in self._batch(f"rewrap/{name}", [{"ciphertext": v} for v in wrapped])
                ]
            except (KeyError, TypeError):
                raise PiiIntegrityError() from None

    def blind_index(self, tenant_id, inputs):
        _, name = key_names(tenant_id)
        with self._operation("hmac", tenant_id, len(inputs)) as span:
            span.set_attribute("key_version", self._hmac_version)
            result = self._batch(
                f"hmac/{name}/sha2-256",
                [
                    {"input": base64.b64encode(value).decode(), "key_version": self._hmac_version}
                    for value in inputs
                ],
                key_version=self._hmac_version,
            )
            try:
                output = []
                for item in result:
                    prefix, version, digest = item["hmac"].split(":")
                    if prefix != "vault" or version != f"v{self._hmac_version}":
                        raise ValueError
                    output.append(bytes(self._decode(digest)))
                return output
            except (KeyError, TypeError, ValueError):
                raise PiiIntegrityError() from None

    def kek_versions(self, tenant_id):
        name, _ = key_names(tenant_id)
        with self._operation("versions", tenant_id):
            try:
                result = self._request("GET", f"keys/{name}")["data"]
                return KekVersions(
                    int(result["latest_version"]), int(result["min_decryption_version"])
                )
            except (KeyError, TypeError, ValueError):
                raise PiiIntegrityError() from None

    def rotate_kek(self, tenant_id):
        name, _ = key_names(tenant_id)
        with self._operation("rotate", tenant_id):
            self._request("POST", f"keys/{name}/rotate", {})

    def retire_kek_versions(self, tenant_id, below):
        name, _ = key_names(tenant_id)
        if below < 1:
            raise ValueError("Invalid minimum key version")
        with self._operation("retire", tenant_id):
            self._request("POST", f"keys/{name}/config", {"min_decryption_version": below})

    def provision_tenant_keys(self, tenant_id):
        kek, hmac_name = key_names(tenant_id)
        with self._operation("provision", tenant_id):
            for name, kind in ((kek, "aes256-gcm96"), (hmac_name, "hmac")):
                self._request(
                    "POST",
                    f"keys/{name}",
                    {
                        "type": kind,
                        "exportable": False,
                        "allow_plaintext_backup": False,
                        "auto_rotate_period": "0",
                        **({"key_size": "32"} if kind == "hmac" else {}),
                    },
                )

    def destroy_tenant_keys(self, tenant_id):
        with self._operation("destroy", tenant_id):
            names = key_names(tenant_id)
            for name in names:
                # Resume safely after a failure between the two deletes.
                if self._request("GET", f"keys/{name}", missing_ok=True) is not None:
                    self._request("POST", f"keys/{name}/config", {"deletion_allowed": True})
                    self._request("DELETE", f"keys/{name}")
            for name in names:
                if self._request("GET", f"keys/{name}", missing_ok=True) is not None:
                    raise KeyServiceUnavailable() from None

    def ping(self):
        with self._lock:
            if time.monotonic() >= self._probe_at:
                try:
                    with self._operation("ping"):
                        self._send("GET", "sys/health")
                except (KeyServiceUnavailable, KeyDestroyed, PiiIntegrityError):
                    self._probe_ok = False
                else:
                    self._probe_ok = True
                UP.set(int(self._probe_ok))
                self._probe_at = time.monotonic() + 5
            if not self._probe_ok:
                raise KeyServiceUnavailable() from None

    def close(self):
        self._token = self._secret_id = ""
        self._client.close()
