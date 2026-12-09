"""B5/B6: there is one production setter and it binds values transaction-locally."""

import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.shared.tenant_context import bind_tenant


def test_context_sql_is_confined_to_one_module():
    for path in Path("app").rglob("*.py"):
        if path == Path("app/shared/tenant_context.py"):
            continue
        assert not re.search(
            r"set_config\s*\(|SET\s+(?:LOCAL\s+|SESSION\s+)?app\.", path.read_text(), re.I
        ), str(path)


@pytest.mark.parametrize("value", ["x'; RESET ROLE; --", "", "a" * 37, "a b", None])
def test_invalid_tenant_is_rejected_before_state_or_sql(value):
    session = Mock(info={})
    with pytest.raises(ValueError, match="Invalid tenant"):
        bind_tenant(session, value)
    assert session.info == {}
    session.connection.assert_not_called()


def test_tenant_value_is_bound_and_local_on_an_open_transaction():
    session = Mock(info={})
    session.get_bind.return_value.dialect.name = "postgresql"
    bind_tenant(session, "tenant-a")
    statement, parameters = session.connection.return_value.execute.call_args.args
    assert str(statement) == "SELECT set_config('app.tenant_id', :tenant_id, true)"
    assert parameters == {"tenant_id": "tenant-a"}


@pytest.mark.parametrize("in_transaction", [False, True])
def test_verified_request_rejects_rebinding_before_state_or_sql(in_transaction):
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="tenant-a"))
    session = Mock(info={"event_request": request, "tenant_id": "tenant-a"})
    session.in_transaction.return_value = in_transaction
    with pytest.raises(ValueError, match="Cannot rebind a verified request"):
        bind_tenant(session, "tenant-b")
    assert session.info["tenant_id"] == "tenant-a"
    session.connection.assert_not_called()


def test_verified_request_allows_binding_same_tenant():
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="tenant-a"))
    session = Mock(info={"event_request": request})
    session.in_transaction.return_value = False
    bind_tenant(session, "tenant-a")
    assert session.info["tenant_id"] == "tenant-a"
