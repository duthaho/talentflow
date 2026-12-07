"""AC6/AC7, B1: exercise real role connections against disposable PostgreSQL."""

import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.shared.database import DatabaseRole, DatabaseWorker, build_engine
from tests.postgres import isolated_schema

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL", "").startswith("postgresql"),
    reason="requires disposable PostgreSQL role bootstrap",
)


def test_role_attributes_ownership_memberships_and_runtime_grants():
    setup = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    try:
        with setup.begin() as c:
            rows = c.execute(
                text(
                    "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls FROM pg_roles WHERE rolname IN ('talentflow_app', 'talentflow_worker', 'talentflow_migrator')"
                )
            ).all()
            assert {r[0]: tuple(r[1:]) for r in rows} == {
                "talentflow_app": (False, False, False, False, False),
                "talentflow_worker": (False, False, False, False, True),
                "talentflow_migrator": (False, False, False, False, True),
            }
            assert (
                c.scalar(
                    text(
                        "SELECT count(*) FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname LIKE 'talentflow_%')"
                    )
                )
                == 0
            )
            assert (
                c.scalar(
                    text(
                        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND pg_get_userbyid(c.relowner) <> 'talentflow_migrator'"
                    )
                )
                == 0
            )
            assert (
                c.scalar(
                    text(
                        "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND pg_get_userbyid(p.proowner) <> 'talentflow_migrator'"
                    )
                )
                == 0
            )
            assert (
                c.scalar(
                    text(
                        "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='public'"
                    )
                )
                == "talentflow_migrator"
            )
            assert c.scalar(text("SHOW log_connections")) == "on"
            tables = c.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
            ).all()
            assert "candidate_cases" in tables and "alembic_version" in tables
            for role in ("talentflow_app", "talentflow_worker"):
                assert not c.scalar(
                    text("SELECT has_schema_privilege(:role,'public','CREATE')"), {"role": role}
                )
                assert not c.scalar(
                    text("SELECT has_database_privilege(:role,current_database(),'CREATE')"),
                    {"role": role},
                )
                for table in tables:
                    for privilege in (
                        "SELECT",
                        "INSERT",
                        "UPDATE",
                        "DELETE",
                        "TRUNCATE",
                        "REFERENCES",
                        "TRIGGER",
                    ):
                        allowed = c.scalar(
                            text("SELECT has_table_privilege(:role, :table, :privilege)"),
                            dict(role=role, table=f"public.{table}", privilege=privilege),
                        )
                        assert allowed == (
                            table != "alembic_version"
                            and privilege in {"SELECT", "INSERT", "UPDATE", "DELETE"}
                        ), (role, table, privilege)
                assert not c.scalar(
                    text("SELECT pg_has_role(:role,'talentflow_migrator','MEMBER')"), {"role": role}
                )
            # Default privileges on future tables and sequences are narrow too.
            c.execute(text("CREATE TABLE public.duth210_future (id serial PRIMARY KEY)"))
            for role in ("talentflow_app", "talentflow_worker"):
                assert c.scalar(
                    text("SELECT has_table_privilege(:role,'public.duth210_future','INSERT')"),
                    {"role": role},
                )
                assert not c.scalar(
                    text("SELECT has_table_privilege(:role,'public.duth210_future','TRUNCATE')"),
                    {"role": role},
                )
                assert c.scalar(
                    text(
                        "SELECT has_sequence_privilege(:role,'public.duth210_future_id_seq','USAGE')"
                    ),
                    {"role": role},
                )
                assert not c.scalar(
                    text(
                        "SELECT has_sequence_privilege(:role,'public.duth210_future_id_seq','UPDATE')"
                    ),
                    {"role": role},
                )
            c.execute(text("DROP TABLE public.duth210_future"))
    finally:
        setup.dispose()


@pytest.mark.parametrize(
    "role,env", [(DatabaseRole.APP, "DATABASE_URL"), (DatabaseRole.WORKER, "WORKER_DATABASE_URL")]
)
def test_actual_runtime_connection_cannot_do_ddl_truncate_or_assume_migrator(role, env):
    engine = build_engine(
        os.environ[env],
        role=role,
        worker=DatabaseWorker.AUDIT_VERIFY if role is DatabaseRole.WORKER else None,
    )
    try:
        with engine.connect() as c:
            assert c.scalar(text("SELECT current_user")) == role.value
            if role is DatabaseRole.WORKER:
                assert c.scalar(text("SHOW application_name")) == "talentflow-audit-verify"
        for statement in (
            "CREATE TABLE public.forbidden (id integer)",
            "TRUNCATE public.candidate_cases CASCADE",
            "SET ROLE talentflow_migrator",
            "SELECT * FROM public.alembic_version",
        ):
            with engine.begin() as c, pytest.raises(DBAPIError) as caught:
                c.execute(text(statement))
            assert caught.value.orig.sqlstate == "42501"
    finally:
        engine.dispose()


def test_grants_upgrade_downgrade_and_reupgrade_as_migrator(monkeypatch):
    with isolated_schema(os.environ["DATABASE_URL"]) as (setup, runtime):
        monkeypatch.setenv(
            "MIGRATION_DATABASE_URL", setup.url.render_as_string(hide_password=False)
        )
        config = Config()
        config.set_main_option("script_location", "migrations")
        command.upgrade(config, "d210a001")
        with runtime.connect() as c:
            assert c.scalar(text("SELECT count(*) FROM candidate_cases")) == 0
        command.downgrade(config, "-1")
        with setup.connect() as c:
            schema = c.scalar(text("SELECT current_schema()"))
            assert not c.scalar(
                text("SELECT has_table_privilege('talentflow_app', :table, 'SELECT')"),
                {"table": f"{schema}.candidate_cases"},
            )
            assert not c.scalar(
                text(
                    "SELECT EXISTS (SELECT FROM pg_default_acl WHERE defaclnamespace = (SELECT oid FROM pg_namespace WHERE nspname=:schema))"
                ),
                {"schema": schema},
            )
        command.upgrade(config, "d210a001")
        with runtime.connect() as c:
            assert c.scalar(text("SELECT count(*) FROM candidate_cases")) == 0
