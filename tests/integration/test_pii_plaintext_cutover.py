"""DUTH-216: NULL-only migration, full catalog scan and real 68.3 rollback."""

import json
import os
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.modules.candidates.persistence import CandidateConsent
from app.modules.candidates.pii import CandidatePiiVault
from tests.integration.test_pii_reads_openbao import (
    bao as bao_fixture,
)
from tests.integration.test_pii_reads_openbao import (
    graph as graph_fixture,
)
from tests.integration.test_pii_reads_openbao import (
    real_api as api_fixture,
)
from tests.pii_scan import scan_sentinels

bao = bao_fixture
graph = graph_fixture
real_api = api_fixture
pytestmark = pytest.mark.pii_openbao
PII_SCHEMA_REVISION = "d216a001"


def migrate(setup, monkeypatch, revision, *, down=False):
    monkeypatch.setenv("MIGRATION_DATABASE_URL", setup.url.render_as_string(hide_password=False))
    config = Config()
    config.set_main_option("script_location", "migrations")
    (command.downgrade if down else command.upgrade)(config, revision)


def test_catalog_scan_staff_careers_and_negative_controls(real_api, graph):
    _, client, headers, body, _ = real_api
    setup, _, tenants, _, job = graph
    with setup.connect() as c:
        consent_count = c.scalar(
            text("SELECT count(*) FROM candidate_consents WHERE text_enc IS NOT NULL")
        )
    sentinels = ("SentinelFirstZqx", "SentinelLastZqx", "sentinel-zqx@example.test")
    staff = body | dict(zip(("first_name", "last_name", "email"), sentinels, strict=True))
    result = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "sentinel"}, json=staff
    )
    assert result.status_code == 201, result.text
    assert (
        client.patch(
            f"/v1/requisitions/{job}/publication", headers=headers, json={"published": True}
        ).status_code
        == 200
    )
    careers = client.post(
        f"/v1/public/tenants/{tenants[0]}/requisitions/{job}/applications",
        data=dict(
            first_name=sentinels[0],
            last_name=sentinels[1],
            email="careers-" + sentinels[2],
            consent_version="careers-v1",
            consent_accepted="true",
            website="",
        ),
        files={"cv": ("resume.pdf", b"%PDF-1.4\nsynthetic\n", "application/pdf")},
    )
    assert careers.status_code == 202, careers.text
    sentinels += ("processes your application and CV",)
    with setup.begin() as c:
        leaks, inventory = scan_sentinels(c, sentinels)
        assert leaks == set()
        tables = {table for table, _ in inventory}
        assert {
            "candidate_cases",
            "candidate_consents",
            "audit_events",
            "outbox_events",
            "idempotency_records",
            "webhook_events",
            "webhook_deliveries",
            "onboarding_sagas",
        } <= tables
        assert (
            c.scalar(text("SELECT count(*) FROM candidate_consents WHERE text_enc IS NOT NULL"))
            == consent_count + 1
        )
        if "text" in {column["name"] for column in inspect(c).get_columns("candidate_consents")}:
            assert (
                c.scalar(text("SELECT count(*) FROM candidate_consents WHERE text IS NOT NULL"))
                == 0
            )
        # An unlisted table proves discovery is catalog-driven, across every
        # representation (including bytes that cannot be decoded as UTF-8).
        c.execute(
            text(
                'CREATE TABLE "scan control" (plain text, document jsonb, raw_bytes bytea, words text[], blobs bytea[])'
            )
        )
        c.execute(
            text(
                'INSERT INTO "scan control" VALUES (:s, CAST(:j AS jsonb), :b, ARRAY[:s], ARRAY[:b])'
            ),
            dict(
                s=sentinels[0],
                j=json.dumps({"nested": [sentinels[0]]}),
                b=b"\xff" + sentinels[0].encode(),
            ),
        )
        leaks, _ = scan_sentinels(c, sentinels)
        assert leaks == {
            ("scan control", col) for col in ("plain", "document", "raw_bytes", "words", "blobs")
        }
        c.execute(text('DROP TABLE "scan control"'))
        assert scan_sentinels(c, sentinels)[0] == set()


def test_null_only_migration_and_68_3_release_rollback(real_api, graph, monkeypatch, tmp_path):
    app, _, headers, body, case_id = real_api
    setup, sessions, _, user, job = graph
    with Session(setup) as session, session.begin():
        session.info["key_service"] = app.state.key_service
        consent = CandidateConsent(
            candidate_case_id=case_id,
            tenant_id=headers["X-Tenant-Id"],
            version="careers-v1",
            accepted_at=datetime.now(UTC),
        )
        CandidatePiiVault(session).consent(consent, text="MigrationConsentSentinel")
        session.add(consent)
    migrate(setup, monkeypatch, "d214a001", down=True)
    before = {
        table: [
            (col["name"], str(col["type"]), col["nullable"], col["default"])
            for col in inspect(setup).get_columns(table)
        ]
        for table in ("candidate_cases", "candidate_consents")
    }
    with setup.begin() as c:
        c.execute(
            text(
                "UPDATE candidate_consents SET text='MigrationConsentSentinel' WHERE candidate_case_id=:id"
            ),
            {"id": case_id},
        )
        consent_enc = c.scalar(
            text("SELECT text_enc FROM candidate_consents WHERE candidate_case_id=:id"),
            {"id": case_id},
        )
        c.execute(
            text("UPDATE idempotency_records SET body=CAST(:body AS json) WHERE subject_id=:id"),
            {"body": json.dumps(body), "id": case_id},
        )
        c.execute(
            text(
                "UPDATE candidate_cases SET first_name=:first_name,last_name=:last_name,email=:email WHERE id=:id"
            ),
            body | {"id": case_id},
        )
        encrypted = c.execute(
            text(
                "SELECT first_name_enc,last_name_enc,email_enc,email_bidx,name_tokens_bidx FROM candidate_cases WHERE id=:id"
            ),
            {"id": case_id},
        ).one()
    migrate(setup, monkeypatch, "d216a001")
    assert before == {
        table: [
            (col["name"], str(col["type"]), col["nullable"], col["default"])
            for col in inspect(setup).get_columns(table)
        ]
        for table in before
    }
    with setup.connect() as c:
        assert c.execute(
            text("SELECT text,text_enc FROM candidate_consents WHERE candidate_case_id=:id"),
            {"id": case_id},
        ).one() == (None, consent_enc)
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM idempotency_records WHERE subject_id IS NOT NULL AND body IS NOT NULL"
                )
            )
            == 0
        )
        assert c.execute(
            text("SELECT first_name,last_name,email FROM candidate_cases WHERE id=:id"),
            {"id": case_id},
        ).one() == (None, None, None)
        assert (
            c.execute(
                text(
                    "SELECT first_name_enc,last_name_enc,email_enc,email_bidx,name_tokens_bidx FROM candidate_cases WHERE id=:id"
                ),
                {"id": case_id},
            ).one()
            == encrypted
        )
    # Down/up preserves erased values and ciphertext; it cannot fabricate PII.
    migrate(setup, monkeypatch, "d214a001", down=True)
    migrate(setup, monkeypatch, "d216a001")
    # Execute the historical release, not a mock or the current mapper. Archive
    # locally so no branch switches or network access are required by the test.
    archive = tmp_path / "release.tar"
    rollback_sha = "1f32ac4d6ee69a80e197511c773394c5ddb03c83"
    if subprocess.run(["git", "cat-file", "-e", rollback_sha], capture_output=True).returncode:
        subprocess.run(
            ["git", "fetch", "--no-tags", "--depth=1", "origin", rollback_sha],
            check=True,
            capture_output=True,
            timeout=60,
        )
    with archive.open("wb") as stream:
        subprocess.run(["git", "archive", rollback_sha], stdout=stream, check=True)
    release = tmp_path / "release"
    release.mkdir()
    with tarfile.open(archive) as source:
        source.extractall(release, filter="data")
    probe = Path(__file__).parents[1] / "pii_rollback_probe.py"
    environment = os.environ | {
        "PYTHONPATH": str(release),
        "ROLLBACK_DATABASE_URL": sessions.kw["bind"].url.render_as_string(hide_password=False),
        "ROLLBACK_WORKER_URL": setup.url.render_as_string(hide_password=False),
        "ROLLBACK_CONTEXT": json.dumps(
            dict(headers=headers, body=body, case_id=case_id, user=user, job=job)
        ),
    }
    completed = subprocess.run(
        [sys.executable, "-c", probe.read_text()],
        cwd=release,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stderr


def seed_cleanup_guard(real_api, graph, monkeypatch, missing, *, purged=False):
    app, _, headers, body, case_id = real_api
    setup = graph[0]
    migrate(setup, monkeypatch, "d214a001", down=True)
    with Session(setup) as session, session.begin():
        consent = CandidateConsent(
            candidate_case_id=case_id,
            tenant_id=headers["X-Tenant-Id"],
            version="careers-v1",
            accepted_at=datetime.now(UTC),
        )
        CandidatePiiVault(session, app.state.key_service).consent(
            consent, text="GuardConsentSentinel"
        )
        session.add(consent)
    with setup.begin() as connection:
        connection.execute(
            text(
                "UPDATE candidate_cases SET first_name=:first_name,last_name=:last_name,email=:email WHERE id=:id"
            ),
            body | {"id": case_id},
        )
        connection.execute(
            text(
                "UPDATE candidate_consents SET text='GuardConsentSentinel' WHERE candidate_case_id=:id"
            ),
            {"id": case_id},
        )
        for column in missing:
            assert column in {"first_name_enc", "last_name_enc", "email_enc", "text_enc"}
            table, identity = (
                ("candidate_consents", "candidate_case_id")
                if column == "text_enc"
                else ("candidate_cases", "id")
            )
            connection.execute(
                text(f"UPDATE {table} SET {column}=NULL WHERE {identity}=:id"),
                {"id": case_id},
            )
        if purged:
            connection.execute(
                text("UPDATE candidate_cases SET anonymized_at=:now WHERE id=:id"),
                {"now": datetime.now(UTC), "id": case_id},
            )
    return setup, body, case_id


@pytest.mark.parametrize(
    ("missing", "cases", "consents"),
    [
        (("first_name_enc",), 1, 0),
        (("last_name_enc",), 1, 0),
        (("email_enc",), 1, 0),
        (("text_enc",), 0, 1),
        (("first_name_enc", "last_name_enc", "email_enc", "text_enc"), 1, 1),
    ],
)
def test_cleanup_guard_refuses_incomplete_live_pii(
    real_api, graph, monkeypatch, missing, cases, consents
):
    setup, body, case_id = seed_cleanup_guard(real_api, graph, monkeypatch, missing)
    with pytest.raises(RuntimeError) as error:
        migrate(setup, monkeypatch, "d216a001")
    # Exact count-only output: no PII, row IDs, or one-count-per-missing-field.
    assert str(error.value) == (
        "Cannot clear plaintext PII: incomplete live rows "
        f"(candidate_cases={cases}, candidate_consents={consents})"
    )
    with setup.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "d214a001"
        assert connection.execute(
            text("SELECT first_name,last_name,email FROM candidate_cases WHERE id=:id"),
            {"id": case_id},
        ).one() == (body["first_name"], body["last_name"], body["email"])
        assert (
            connection.scalar(
                text("SELECT text FROM candidate_consents WHERE candidate_case_id=:id"),
                {"id": case_id},
            )
            == "GuardConsentSentinel"
        )


def test_cleanup_guard_allows_only_purged_incomplete_rows(real_api, graph, monkeypatch):
    setup, _, case_id = seed_cleanup_guard(
        real_api,
        graph,
        monkeypatch,
        ("first_name_enc", "last_name_enc", "email_enc", "text_enc"),
        purged=True,
    )
    migrate(setup, monkeypatch, "d216a001")
    with setup.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "d216a001"
        assert connection.execute(
            text("SELECT first_name,last_name,email FROM candidate_cases WHERE id=:id"),
            {"id": case_id},
        ).one() == (None, None, None)
        assert connection.execute(
            text("SELECT text,text_enc FROM candidate_consents WHERE candidate_case_id=:id"),
            {"id": case_id},
        ).one() == (None, None)
        assert (
            connection.scalar(
                text("SELECT anonymized_at FROM candidate_cases WHERE id=:id"), {"id": case_id}
            )
            is not None
        )
