"""Runtime composition; provision credentials are loaded only by provisioning."""

import os
from pathlib import Path

from app.shared.crypto.memory import InMemoryKeyService
from app.shared.crypto.openbao import OpenBaoKeyService
from app.shared.crypto.ports import KeyDestroyed, KeyServiceUnavailable, PiiIntegrityError


def _credential(name):
    path = os.environ.get(name + "_FILE")
    try:
        return Path(path).read_text().strip() if path else os.environ.get(name, "")
    except (OSError, UnicodeError):
        raise KeyServiceUnavailable() from None


def build_key_service(settings, *, provision=False):
    if settings.key_service_backend == "memory":
        return InMemoryKeyService(
            production=settings.app_env == "production",
            hmac_version=settings.pii_blind_index_key_version,
        )
    prefix = "OPENBAO_PROVISION" if provision else "OPENBAO"
    return OpenBaoKeyService(
        address=settings.openbao_addr,
        mount=settings.openbao_transit_mount,
        role_id=_credential(prefix + "_ROLE_ID"),
        secret_id=_credential(prefix + "_SECRET_ID"),
        hmac_version=settings.pii_blind_index_key_version,
        timeout=settings.openbao_timeout_seconds,
    )


def provision_new_tenant(settings, runtime_service, tenant_id):
    if settings.key_service_backend == "memory":
        runtime_service.provision_tenant_keys(tenant_id)
    else:
        service = build_key_service(settings, provision=True)
        try:
            service.provision_tenant_keys(tenant_id)
        except (KeyDestroyed, PiiIntegrityError):
            raise KeyServiceUnavailable() from None
        finally:
            service.close()


def build_operator_key_service(settings, policy):
    """Exchange on-demand operator AppRole credentials for one <=15 minute token.

    Never renew or re-login during the command, and reject service/root policies.
    The bootstrap deliberately gives operators no token lookup/renew privileges.
    """
    __tracebackhide__ = True
    if settings.key_service_backend != "openbao" or policy not in {
        "tf-key-rotate",
        "tf-tenant-purge",
    }:
        raise KeyServiceUnavailable() from None
    service = build_key_service(settings)
    try:
        result = service._send(
            "POST",
            "auth/approle/login",
            payload={"role_id": service._role_id, "secret_id": service._secret_id},
        )
        auth = result["auth"]
        if not 0 < int(auth["lease_duration"]) <= 900 or set(auth["policies"]) != {policy}:
            raise KeyServiceUnavailable() from None
        service._set_token(result)
        service._operator_token = True
        service._role_id = service._secret_id = ""
        return service
    except (KeyError, TypeError, ValueError):
        service.close()
        raise KeyServiceUnavailable() from None
    except Exception:
        service.close()
        raise
