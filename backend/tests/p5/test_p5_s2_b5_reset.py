"""``P5-S2-B5-CORE-A`` — guarded demo reset against migration ``0008``.

All tests use **synthetic demo data only**, real Alembic-migrated ``0008``
SQLite files on ``tmp_path`` (plus a dedicated single-table isolation fixture
for the three ``WITHOUT ROWID`` RB3 tables whose ``0008`` ``BEFORE INSERT``
triggers require parent rows), and separate database connections where
concurrency or stale-cache isolation matters.

Explicitly distinguishes:
- **B5-core guarantees** (locked ``BEGIN IMMEDIATE`` auth + reset, exact
  ``0008`` immutable-history refusal inventory, scoped vs unrelated
  ``audit_event`` predicate, strategy H1a live stored-session verification for
  direct callers, caller-owned transaction non-mutation, strict lock-contention
  classification for ``503 E_DATABASE_BUSY`` + ``Retry-After: 1``, rollback on
  mid-reset failure, zero disk-file deletion), from
- **F0 preventive fencing (`F0_PREVENTIVE_FENCING` candidate)**: the historical
  evidence below stays documented verbatim, but the two open-race witnesses are
  now converted into preventive-fencing regression assertions. The historical
  race was: unmodified ``create_run_foundation`` (zero production HTTP callers)
  lacked ``BEGIN IMMEDIATE``, so under default ``pysqlite``
  ``isolation_level=""`` a sibling reset could commit between F0's read checks
  and F0's first ``INSERT INTO workflow_run`` (which used to succeed on
  reseeded deterministic UUIDs before an incidental downstream FK failure on
  ``run_selected_document``), and a sibling session revocation could commit a
  durable unauthorized run outright.
  F0 now samples its live authentication clock and validates stored authority
  and sources only *after* acquiring the SQLite writer lock, so the same
  interleavings must fail closed: a stale reset gap refuses with a neutral
  ``403`` and persists nothing, and a revocation that commits before the lock
  acquisition makes F0 refuse instead of writing a ghost run.
"""

from __future__ import annotations

import ast
import hashlib
import shutil
import sqlite3
import tempfile
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.auth.dependencies import current_time
from app.api.v1.demo.router import live_clock
from app.core.clock import format_utc, utc_now
from app.core.config import Settings, get_settings
from app.core.enums import Role
from app.core.errors import UNAUTHENTICATED_DETAIL, ApiError, ErrorCode
from app.core.policies import Principal
from app.db.base import Base
from app.db.models import (
    AuditEvent,
    CheckinIdempotency,
    Document,
    DocumentPageText,
    EvidenceLink,
    ExtractedFact,
    ExtractionAttempt,
    FactVerification,
    Observation,
    Patient,
    ReviewEvaluation,
    ReviewItem,
    RunGateEvaluation,
    RunSelectedDocument,
    RunSelectedObservation,
    RunSourceOmission,
    User,
    UserSession,
    VerificationIssue,
    WorkflowRun,
)
from app.db.session import create_db_engine, get_db_session
from app.main import create_app
from app.services.accounts import build_principal, issue_session, resolve_session
from app.services.demo import (
    DATABASE_BUSY_DETAIL,
    DATABASE_BUSY_RETRY_AFTER_SECONDS,
    DEMO_RESET_BLOCKED_DETAIL,
    INCOMPLETE_SCHEMA_DETAIL,
    WORKFLOW_HISTORY_TABLES,
    _is_sqlite_lock_contention,
    has_active_workflow_state,
    reset_demo,
    reset_demo_authenticated,
)
from app.services.p4_rb3_review_persistence import (
    RB3_PINNED_POLICY_SHA256,
    persist_run_review_items,
)
from app.services.p5_run_foundation import create_run_foundation
from app.services.p5_run_gate import evaluate_run_verification_gate
from app.services.seed import seed_demo_data

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = REPO_ROOT / "backend" / "migrations"

BASE_NOW = datetime(2026, 11, 14, 12, 0, 0, tzinfo=UTC)
#: Live authentication clock injected into F0 (``F0-C``). Deliberately *not*
#: ``BASE_NOW``: it is a separate present-day authentication instant inside the
#: synthetic session window, so a historical evaluation clock can never be the
#: thing that validates a live session.
F0_AUTH_CLOCK = BASE_NOW + timedelta(minutes=10)


def _clean_boundary(db: Session) -> None:
    """Deliberately end a fixture read transaction before calling F0 (``F0-A``).

    F0 acquires SQLite's writer lock itself, so it refuses a session that
    already holds a transaction, including the read-autobegin transaction a
    fixture ``SELECT`` creates. Pending fixture writes are asserted absent
    (never flushed); only a read transaction is ended here.
    """
    assert not (db.new or db.dirty or db.deleted), "setup left pending ORM changes"
    if db.in_transaction():
        db.rollback()


SEED_PASSWORD = "synthetic-reset-test-password-1!"
NEXT_SEED_PASSWORD = "synthetic-reset-next-password-2!"
REQUEST_ID = "77777777-7777-4777-8777-777777777777"
PATIENT_A_ID = "11111111-1111-4111-8111-111111111111"
PATIENT_B_ID = "22222222-2222-4222-8222-222222222222"
DOCTOR_ID = "2dba488a-1af9-5ce5-941c-d02af58fd501"
FAKE_UUID_1 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1"
FAKE_UUID_2 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2"
FAKE_UUID_3 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3"
FAKE_UUID_4 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa4"
FAKE_SHA_1 = "a" * 64
FAKE_SHA_2 = "b" * 64
FAKE_SHA_3 = "c" * 64
FAKE_SHA_4 = "d" * 64

ALL_WORKFLOW_RUN_STATUSES: tuple[str, ...] = (
    "queued",
    "running",
    "needs_verification",
    "awaiting_decision",
    "finalizing",
    "completed",
    "failed_retryable",
    "failed_terminal",
)


def _upgrade_to_head(db_path: Path) -> str:
    """Apply real Alembic migrations through ``0008`` onto ``db_path``."""
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return db_url


def _make_engine(db_path: Path, *, timeout_seconds: float | None = None) -> Engine:
    """Create a SQLite engine matching app defaults or with a short lock timeout."""
    url = f"sqlite:///{db_path.as_posix()}"
    if timeout_seconds is None:
        return create_db_engine(url)
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": timeout_seconds},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute(f"PRAGMA busy_timeout = {int(timeout_seconds * 1000)}")
        finally:
            cursor.close()

    return engine


def _make_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


_TEMPLATE_LOCK = threading.Lock()
_MIGRATED_TEMPLATE_PATH: Path | None = None
_ORM_TEMPLATE_PATH: Path | None = None
_TEMPLATE_DIR: tempfile.TemporaryDirectory[str] | None = None


def _get_migrated_seeded_template() -> Path:
    """Build one real Alembic-``0008`` seeded SQLite template, copied per test."""
    global _MIGRATED_TEMPLATE_PATH, _TEMPLATE_DIR
    with _TEMPLATE_LOCK:
        if _MIGRATED_TEMPLATE_PATH is None or not _MIGRATED_TEMPLATE_PATH.exists():
            if _TEMPLATE_DIR is None:
                _TEMPLATE_DIR = tempfile.TemporaryDirectory(prefix="p5_b5_tpl_")
            tpl = Path(_TEMPLATE_DIR.name) / "migrated_0008_seeded.db"
            _upgrade_to_head(tpl)
            eng = _make_engine(tpl)
            try:
                with _make_factory(eng)() as session:
                    seed_demo_data(session, password=SEED_PASSWORD, now=BASE_NOW)
                    session.commit()
            finally:
                eng.dispose()
            _MIGRATED_TEMPLATE_PATH = tpl
        return _MIGRATED_TEMPLATE_PATH


def _get_orm_seeded_template() -> Path:
    """Build one trigger-free ORM-schema seeded SQLite template for isolated RB3 checks."""
    global _ORM_TEMPLATE_PATH, _TEMPLATE_DIR
    with _TEMPLATE_LOCK:
        if _ORM_TEMPLATE_PATH is None or not _ORM_TEMPLATE_PATH.exists():
            if _TEMPLATE_DIR is None:
                _TEMPLATE_DIR = tempfile.TemporaryDirectory(prefix="p5_b5_tpl_")
            tpl = Path(_TEMPLATE_DIR.name) / "orm_seeded.db"
            eng = _make_engine(tpl)
            try:
                Base.metadata.create_all(eng)
                with _make_factory(eng)() as session:
                    seed_demo_data(session, password=SEED_PASSWORD, now=BASE_NOW)
                    session.commit()
            finally:
                eng.dispose()
            _ORM_TEMPLATE_PATH = tpl
        return _ORM_TEMPLATE_PATH


def _seed_file_db(
    db_path: Path, *, timeout_seconds: float | None = None
) -> tuple[Engine, sessionmaker[Session]]:
    shutil.copy2(_get_migrated_seeded_template(), db_path)
    engine = _make_engine(db_path, timeout_seconds=timeout_seconds)
    return engine, _make_factory(engine)


def _issue_user_session(
    factory: sessionmaker[Session],
    username: str,
    *,
    now: datetime = BASE_NOW,
    ttl_minutes: int = 60,
) -> tuple[str, Principal, str]:
    with factory() as session:
        user = session.execute(select(User).where(User.username == username)).scalar_one()
        raw_token, user_session = issue_session(
            session, user=user, now=now, ttl_minutes=ttl_minutes
        )
        session.commit()
        return raw_token, build_principal(user, user_session), user_session.id


def _make_client(
    factory: sessionmaker[Session],
    *,
    db_path: Path,
    demo_mode: bool = True,
    seed_password: str | None = NEXT_SEED_PASSWORD,
    clock_holder: dict[str, datetime] | None = None,
    live_clock_provider: Callable[[], Callable[[], datetime]] | None = None,
) -> TestClient:
    """Create a FastAPI TestClient wired to per-request fresh Sessions."""
    holder = clock_holder if clock_holder is not None else {"now": BASE_NOW}
    settings = Settings(
        app_env="test",
        demo_mode=demo_mode,
        database_url=f"sqlite:///{db_path.as_posix()}",
        demo_seed_password=SecretStr(seed_password) if seed_password is not None else None,
        session_ttl_minutes=60,
    )
    app = create_app(settings)

    def _override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[current_time] = lambda: holder["now"]
    if live_clock_provider is not None:
        app.dependency_overrides[live_clock] = live_clock_provider
    else:
        app.dependency_overrides[live_clock] = lambda: lambda: holder["now"]
    return TestClient(app, raise_server_exceptions=False)


def _insert_synthetic_p3_rows(session: Session) -> str:
    """Populate synthetic P2/P3 document + provenance + doc-only issue rows."""
    doc_id = "20000000-0000-4000-8000-000000000099"
    attempt_id = "21000000-0000-4000-8000-000000000099"
    fact_id = "22000000-0000-4000-8000-000000000099"
    page_id = "23000000-0000-4000-8000-000000000099"
    ver_id = "24000000-0000-4000-8000-000000000099"
    issue_id = "25000000-0000-4000-8000-000000000099"
    ts = format_utc(BASE_NOW)

    session.add(
        CheckinIdempotency(
            id="26000000-0000-4000-8000-000000000099",
            patient_id=PATIENT_A_ID,
            idempotency_key="synthetic-checkin-idem-key-01",
            request_fingerprint=hashlib.sha256(b"synthetic").hexdigest(),
            observation_id=session.execute(
                select(Observation.id).where(Observation.patient_id == PATIENT_A_ID).limit(1)
            ).scalar_one(),
            created_at=ts,
        )
    )
    session.add(
        Document(
            id=doc_id,
            patient_id=PATIENT_A_ID,
            uploaded_by_user_id=DOCTOR_ID,
            original_filename="synthetic_lab_a.pdf",
            stored_path="uploads/synthetic_lab_a.pdf",
            mime_type="application/pdf",
            sha256=hashlib.sha256(b"synthetic-pdf-bytes").hexdigest(),
            size_bytes=512,
            page_count=1,
            extraction_status="extracted",
            uploaded_at=ts,
        )
    )
    session.add(
        ExtractionAttempt(
            id=attempt_id,
            document_id=doc_id,
            path="pypdf",
            preprocessing="none",
            engine_confidence=0.99,
            text_char_count=26,
            page_from=0,
            page_to=0,
            succeeded=True,
            error_code=None,
            duration_ms=12,
            tool_version="synthetic-1.0",
            created_at=ts,
        )
    )
    session.add(
        DocumentPageText(
            id=page_id,
            document_id=doc_id,
            page_index=0,
            extractor="pypdf",
            tool_version="synthetic-1.0",
            text="Synthetic glucose 99 mg/dL",
            text_length=26,
            non_whitespace_chars=23,
            text_sha256=hashlib.sha256(b"Synthetic glucose 99 mg/dL").hexdigest(),
            created_at=ts,
        )
    )
    session.add(
        ExtractedFact(
            id=fact_id,
            document_id=doc_id,
            patient_id=PATIENT_A_ID,
            field_name="value",
            raw_text="99",
            normalized_value="99",
            unit="mg/dL",
            page_index=0,
            char_start=18,
            char_end=20,
            extractor="pypdf",
            quality_flags="[]",
            confidence=0.99,
            verification_status="verified",
            created_at=ts,
        )
    )
    session.add(
        FactVerification(
            id=ver_id,
            fact_id=fact_id,
            decision="verified",
            previous_value="99",
            new_value="99",
            new_unit="mg/dL",
            reason="synthetic confirmation",
            verified_by_user_id=DOCTOR_ID,
            decided_at=ts,
            source_image_compared=True,
            confirmed_value="99",
            confirmed_unit="mg/dL",
        )
    )
    session.add(
        VerificationIssue(
            id=issue_id,
            patient_id=PATIENT_A_ID,
            workflow_run_id=None,
            document_id=doc_id,
            issue_type="VI-001",
            reason_code="synthetic_doc_issue",
            fact_ids=f'["{fact_id}"]',
            blocking=True,
            message="Synthetic document-only verification issue",
            state="open",
            created_at=ts,
        )
    )
    return doc_id


def _insert_verified_f0_document(
    session: Session,
    *,
    patient_id: str,
    external_ref: str,
    label: str,
    upload_root: Path | None = None,
) -> str:
    """Insert a verified synthetic document eligible for F0/F1/RB3 persistence."""
    ts = format_utc(BASE_NOW)
    payload = f"synthetic-verified-doc-{label}".encode()
    rel_path = f"{label}-synthetic.pdf"
    if upload_root is not None:
        upload_root.mkdir(parents=True, exist_ok=True)
        (upload_root / rel_path).write_bytes(payload)

    doc = Document(
        patient_id=patient_id,
        uploaded_by_user_id=DOCTOR_ID,
        original_filename=rel_path,
        stored_path=rel_path,
        mime_type="application/pdf",
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        page_count=1,
        extraction_status="verified",
        document_patient_ref=external_ref,
        document_patient_refs=f'["{external_ref}"]',
        uploaded_at=ts,
    )
    session.add(doc)
    session.flush()
    for field_name, raw_text, normalized, unit in (
        ("report_date", "2026-11-02", "2026-11-02", None),
        ("test_name", "glucose", "glucose", None),
        ("value", "104", "104", "mg/dL"),
        ("unit", "mg/dL", "mg/dL", "mg/dL"),
    ):
        fact = ExtractedFact(
            document_id=doc.id,
            patient_id=patient_id,
            field_name=field_name,
            raw_text=raw_text,
            normalized_value=normalized,
            unit=unit,
            page_index=0,
            char_start=0,
            char_end=len(raw_text),
            verification_status="verified",
            created_at=ts,
        )
        session.add(fact)
        session.flush()
        session.add(
            FactVerification(
                fact_id=fact.id,
                decision="verified",
                verified_by_user_id=DOCTOR_ID,
                decided_at=ts,
            )
        )
    session.flush()
    return doc.id


def _insert_isolated_row(
    conn: sqlite3.Connection, table_name: str, *, status: str = "completed"
) -> None:
    """Insert a single synthetic row into ``table_name`` with FKs off."""
    ts = format_utc(BASE_NOW)
    conn.execute("PRAGMA foreign_keys = OFF")
    if table_name == "workflow_run":
        conn.execute(
            """
            INSERT INTO workflow_run (
                id, patient_id, doctor_id, workflow_version, state_schema_version,
                policy_version, as_of_utc, status, current_node, halt_reason,
                idempotency_key, retry_counts, mapping_version, checkpoint_ref,
                started_at, updated_at, ended_at
            ) VALUES (?, ?, ?, '1.0.0', '1.0.0', 'demo-policy-1.1.0', ?, ?, NULL, NULL,
                      ?, '{}', 'map-1.0.0', NULL, ?, ?, NULL)
            """,
            (FAKE_UUID_1, PATIENT_A_ID, DOCTOR_ID, ts, status, FAKE_SHA_1, ts, ts),
        )
    elif table_name == "run_selected_document":
        conn.execute(
            """
            INSERT INTO run_selected_document (
                id, workflow_run_id, document_id, source_sha256, source_status, created_at
            ) VALUES (?, ?, ?, ?, 'extracted', ?)
            """,
            (FAKE_UUID_1, FAKE_UUID_2, FAKE_UUID_3, FAKE_SHA_1, ts),
        )
    elif table_name == "run_selected_observation":
        conn.execute(
            """
            INSERT INTO run_selected_observation (
                id, workflow_run_id, observation_id, observation_created_at,
                trust_level, source_fact_id, created_at
            ) VALUES (?, ?, ?, ?, 'self_reported_validated', NULL, ?)
            """,
            (FAKE_UUID_1, FAKE_UUID_2, FAKE_UUID_3, ts, ts),
        )
    elif table_name == "run_source_omission":
        conn.execute(
            """
            INSERT INTO run_source_omission (
                id, workflow_run_id, document_id, vi002_issue_id, doctor_id,
                reason_code, source_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, 'selected_separate_recovery_source', ?, ?)
            """,
            (FAKE_UUID_1, FAKE_UUID_2, FAKE_UUID_3, FAKE_UUID_4, DOCTOR_ID, FAKE_SHA_1, ts),
        )
    elif table_name == "run_gate_evaluation":
        conn.execute(
            """
            INSERT INTO run_gate_evaluation (
                id, workflow_run_id, gate_version, input_fingerprint_sha256,
                idempotency_key, decision, unavailable_reason, blocking_fact_count,
                historical_excluded_vi002_ids, as_of_utc, evaluated_at
            ) VALUES (?, ?, '1.0.0', ?, ?, 'proceed', NULL, 0, '[]', ?, ?)
            """,
            (FAKE_UUID_1, FAKE_UUID_2, FAKE_SHA_1, FAKE_SHA_2, ts, ts),
        )
    elif table_name == "run_gate_blocker":
        conn.execute(
            """
            INSERT INTO run_gate_blocker (
                id, gate_evaluation_id, issue_type, reason_code, document_id, fact_ids
            ) VALUES (?, ?, 'VI-001', 'synthetic_blocker', NULL, '[]')
            """,
            (FAKE_UUID_1, FAKE_UUID_2),
        )
    elif table_name == "review_item":
        conn.execute(
            """
            INSERT INTO review_item (
                id, patient_id, workflow_run_id, rule_id, reason_code,
                workflow_hint, trust_basis, message, policy_version, demo_only,
                dedupe_key, state, provenance_status, stored_lineage_proved,
                display_order, created_at
            ) VALUES (?, ?, ?, 'DR-001', 'missing_baseline', 'data_quality',
                      'self_reported', 'Synthetic review item', 'demo-policy-1.1.0',
                      1, ?, 'open', 'fixture_asserted', 0, 0, ?)
            """,
            (FAKE_UUID_1, PATIENT_A_ID, FAKE_UUID_2, FAKE_SHA_1, ts),
        )
    elif table_name == "evidence_link":
        conn.execute(
            """
            INSERT INTO evidence_link (
                id, owner_type, owner_id, kind, document_id, observation_id,
                page_index, char_start, char_end, created_at
            ) VALUES (?, 'review_item', ?, 'observation', NULL, ?, NULL, NULL, NULL, ?)
            """,
            (FAKE_UUID_1, FAKE_UUID_2, FAKE_UUID_3, ts),
        )
    elif table_name == "review_evaluation":
        conn.execute(
            """
            INSERT INTO review_evaluation (
                id, workflow_run_id, patient_id, doctor_id, as_of_utc,
                policy_version, policy_reference_sha256, fingerprint_version,
                input_fingerprint_sha256, output_identity_sha256,
                gate_evaluation_id, gate_input_fingerprint_sha256,
                bridge_input_fingerprint_sha256, f2_contract_version,
                gate_version, rb2_policy_version, lineage_label_policy,
                dr006_policy, item_count, evidence_link_count, exclusion_count,
                audit_event_id, demo_only, created_at
            ) VALUES (?, ?, ?, ?, '2026-11-14T12:00:00Z',
                      'demo-policy-1.1.0', ?, 'rb3-full-input-1.0.0',
                      ?, ?, ?, ?, ?, '2.0.0', '1.0.0', 'demo-policy-1.1.0',
                      'a2_transport_label', 'prohibited_denied', 0, 0, 0, ?, 1, ?)
            """,
            (
                FAKE_UUID_1,
                FAKE_UUID_2,
                PATIENT_A_ID,
                DOCTOR_ID,
                RB3_PINNED_POLICY_SHA256,
                FAKE_SHA_1,
                FAKE_SHA_2,
                FAKE_UUID_3,
                FAKE_SHA_3,
                FAKE_SHA_4,
                FAKE_UUID_4,
                ts,
            ),
        )
    else:
        raise AssertionError(f"Unhandled table: {table_name}")
    conn.commit()


def _insert_audit_row(
    session: Session,
    *,
    event_id: str,
    event_type: str,
    workflow_run_id: str | None = None,
    idem_key: str,
) -> None:
    session.add(
        AuditEvent(
            id=event_id,
            event_type=event_type,
            actor_type="system",
            actor_id=None,
            patient_id=None,
            workflow_run_id=workflow_run_id,
            subject_type="synthetic",
            subject_id=None,
            outcome="ok",
            safe_detail="synthetic audit marker",
            idempotency_key=idem_key,
            created_at=format_utc(BASE_NOW),
        )
    )


def _assert_neutral_blocked_problem(payload: dict[str, Any]) -> None:
    assert payload["status"] == 409
    assert payload["code"] == ErrorCode.DEMO_RESET_BLOCKED.value
    assert payload["detail"] == DEMO_RESET_BLOCKED_DETAIL
    lowered = payload["detail"].lower()
    for forbidden in (
        "workflow_run",
        "review_item",
        "evidence_link",
        "review_evaluation",
        "verification_issue",
        "audit_event",
        FAKE_UUID_1,
        PATIENT_A_ID,
    ):
        assert forbidden not in lowered


# =============================================================================
# 1. Clean reset, P2/P3 compatibility, post-reset login & F0 lifecycle
# =============================================================================


def test_http_clean_reset_clears_p3_and_doc_only_issues_and_preserves_audit(
    tmp_path: Path,
) -> None:
    """Clean HTTP reset rebuilds fixtures, clears P3 rows and doc-only issues, keeps audit."""
    db_path = tmp_path / "clean_http.db"
    engine, factory = _seed_file_db(db_path)
    try:
        with factory() as session:
            before_obs = sorted(
                (r.id, r.value, r.measured_at)
                for r in session.execute(select(Observation)).scalars().all()
            )
            _insert_synthetic_p3_rows(session)
            _insert_audit_row(
                session,
                event_id="30000000-0000-4000-8000-000000000001",
                event_type="document.uploaded",
                idem_key="unrelated-audit-doc-upload",
            )
            _insert_audit_row(
                session,
                event_id="30000000-0000-4000-8000-000000000002",
                event_type="fact.verified",
                idem_key="unrelated-audit-fact-ver",
            )
            _insert_audit_row(
                session,
                event_id="30000000-0000-4000-8000-000000000003",
                event_type="workflow_note",
                idem_key="unrelated-audit-underscore",
            )
            _insert_audit_row(
                session,
                event_id="30000000-0000-4000-8000-000000000004",
                event_type="custom.workflow.marker",
                idem_key="unrelated-audit-infix",
            )
            session.commit()

        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        doctor_token, _, _ = _issue_user_session(factory, "demo_doctor")

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["cases_loaded"] == ["A_stable", "B_changed", "C_ambiguous_ocr"]
        assert "Synthetic demo data only" in body["disclaimer"]

        with factory() as session:
            after_obs = sorted(
                (r.id, r.value, r.measured_at)
                for r in session.execute(select(Observation)).scalars().all()
            )
            assert after_obs == before_obs
            assert session.execute(select(User)).scalars().all()
            assert len(session.execute(select(User)).scalars().all()) == 6
            assert len(session.execute(select(Patient)).scalars().all()) == 3
            assert session.execute(select(UserSession)).scalars().all() == []
            assert session.execute(select(CheckinIdempotency)).scalars().all() == []
            assert session.execute(select(Document)).scalars().all() == []
            assert session.execute(select(DocumentPageText)).scalars().all() == []
            assert session.execute(select(ExtractionAttempt)).scalars().all() == []
            assert session.execute(select(ExtractedFact)).scalars().all() == []
            assert session.execute(select(FactVerification)).scalars().all() == []
            assert session.execute(select(VerificationIssue)).scalars().all() == []

            event_types = set(session.execute(select(AuditEvent.event_type)).scalars().all())
            assert {
                "document.uploaded",
                "fact.verified",
                "workflow_note",
                "custom.workflow.marker",
                "demo.reset",
            }.issubset(event_types)

            for stale in (admin_token, doctor_token):
                with pytest.raises(ApiError) as caught:
                    resolve_session(session, raw_token=stale, now=BASE_NOW)
                assert caught.value.code is ErrorCode.UNAUTHENTICATED
    finally:
        engine.dispose()


def test_http_reset_never_deletes_disk_files_and_uses_single_connection(
    tmp_path: Path,
) -> None:
    """Reset is strictly DB-only: app DB, checkpoint DB, uploads, and logs survive verbatim."""
    db_path = tmp_path / "disk_safety.db"
    checkpoint_file = tmp_path / "checkpoints.sqlite"
    upload_file = tmp_path / "uploads" / "synthetic_scan.png"
    log_file = tmp_path / "runtime.log"
    upload_file.parent.mkdir(parents=True, exist_ok=True)
    checkpoint_file.write_bytes(b"synthetic-checkpoint-bytes-001")
    upload_file.write_bytes(b"synthetic-upload-bytes-002")
    log_file.write_text("synthetic runtime log line\n", encoding="utf-8")

    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")

        # Count raw DBAPI connections opened during the reset HTTP request:
        # same-connection reflection in seed.py & demo.py must not open a second one.
        raw_checkouts: list[int] = []

        @event.listens_for(engine, "checkout")
        def _on_checkout(dbapi_conn: Any, _rec: Any, _proxy: Any) -> None:
            raw_checkouts.append(id(dbapi_conn))

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200, resp.text
        assert len(set(raw_checkouts)) == 1
        assert len(raw_checkouts) == 1

        assert db_path.exists() and db_path.stat().st_size > 0
        assert checkpoint_file.read_bytes() == b"synthetic-checkpoint-bytes-001"
        assert upload_file.read_bytes() == b"synthetic-upload-bytes-002"
        assert log_file.read_text(encoding="utf-8") == "synthetic runtime log line\n"
    finally:
        engine.dispose()


def test_post_reset_login_and_f0_foundation_creation_then_refuses_second_reset(
    tmp_path: Path,
) -> None:
    """After reset, fresh login works, F0 creates a run, and subsequent reset returns 409."""
    db_path = tmp_path / "post_reset_lifecycle.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        client = _make_client(factory, db_path=db_path, seed_password=NEXT_SEED_PASSWORD)

        r_reset = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_reset.status_code == 200, r_reset.text

        # Old password must no longer work; new reseeded password works for doctor & admin.
        r_old_login = client.post(
            "/api/v1/auth/login",
            json={"username": "demo_doctor", "password": SEED_PASSWORD},
        )
        assert r_old_login.status_code == 401

        r_doc_login = client.post(
            "/api/v1/auth/login",
            json={"username": "demo_doctor", "password": NEXT_SEED_PASSWORD},
        )
        assert r_doc_login.status_code == 200, r_doc_login.text
        fresh_doc_token = r_doc_login.json()["access_token"]

        r_admin_login = client.post(
            "/api/v1/auth/login",
            json={"username": "demo_admin", "password": NEXT_SEED_PASSWORD},
        )
        assert r_admin_login.status_code == 200, r_admin_login.text
        fresh_admin_token = r_admin_login.json()["access_token"]

        with factory() as session:
            doc_sess, doc_user = resolve_session(session, raw_token=fresh_doc_token, now=BASE_NOW)
            doc_principal = build_principal(doc_user, doc_sess)
            verified_doc_id = _insert_verified_f0_document(
                session,
                patient_id=PATIENT_B_ID,
                external_ref="DEMO-B-001",
                label="post-reset-b",
            )
            obs_ids = tuple(
                session.execute(
                    select(Observation.id).where(Observation.patient_id == PATIENT_B_ID)
                )
                .scalars()
                .all()
            )
            session.commit()

        with factory() as session:
            _clean_boundary(session)
            receipt = create_run_foundation(
                session,
                principal=doc_principal,
                patient_id=PATIENT_B_ID,
                document_ids=(verified_doc_id,),
                observation_ids=obs_ids,
                omissions=(),
                client_request_id="req-post-reset-f0-001",
                as_of_utc=BASE_NOW,
                auth_clock=lambda: F0_AUTH_CLOCK,
            )
            session.commit()
            assert receipt.run_id

        # Second reset is now refused with 409 E_DEMO_RESET_BLOCKED.
        r_blocked = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {fresh_admin_token}"},
        )
        assert r_blocked.status_code == 409
        _assert_neutral_blocked_problem(r_blocked.json())
    finally:
        engine.dispose()


# =============================================================================
# 2. Exact migration-0008 immutable-history refusal inventory
# =============================================================================


@pytest.mark.parametrize("status", ALL_WORKFLOW_RUN_STATUSES)
def test_refuses_workflow_run_in_every_status(tmp_path: Path, status: str) -> None:
    """Any ``workflow_run`` row refuses reset regardless of its ``status`` column."""
    db_path = tmp_path / f"wf_status_{status}.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, admin_principal, admin_session_id = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        try:
            _insert_isolated_row(raw, "workflow_run", status=status)
        finally:
            raw.close()

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        _assert_neutral_blocked_problem(resp.json())

        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 409
            assert caught.value.code is ErrorCode.DEMO_RESET_BLOCKED
            assert session.get(UserSession, admin_session_id) is not None
            assert (
                session.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
                ).first()
                is None
            )
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "table_name",
    (
        "workflow_run",
        "run_selected_document",
        "run_selected_observation",
        "run_source_omission",
        "run_gate_evaluation",
        "run_gate_blocker",
    ),
)
def test_migrated_0008_refuses_isolated_orphan_row_in_f0_f1_tables(
    tmp_path: Path, table_name: str
) -> None:
    """Each 0006/0007 table blocks reset independently on a real migrated 0008 DB."""
    db_path = tmp_path / f"orphan_{table_name}.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        try:
            _insert_isolated_row(raw, table_name)
            for other in WORKFLOW_HISTORY_TABLES:
                cnt = raw.execute(f'SELECT COUNT(*) FROM "{other}"').fetchone()[0]
                assert cnt == (1 if other == table_name else 0)
        finally:
            raw.close()

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        _assert_neutral_blocked_problem(resp.json())
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "table_name",
    WORKFLOW_HISTORY_TABLES,
)
def test_isolated_single_table_refusal_for_all_nine_workflow_tables(
    tmp_path: Path, table_name: str
) -> None:
    """Verify all 9 tables (including RB3 tables) independently trigger refusal."""
    db_path = tmp_path / f"iso_all_{table_name}.db"
    shutil.copy2(_get_orm_seeded_template(), db_path)
    engine = _make_engine(db_path)
    try:
        factory = _make_factory(engine)

        _, admin_principal, _ = _issue_user_session(factory, "demo_admin")

        raw = sqlite3.connect(db_path)
        try:
            _insert_isolated_row(raw, table_name)
            for other in WORKFLOW_HISTORY_TABLES:
                cnt = raw.execute(f'SELECT COUNT(*) FROM "{other}"').fetchone()[0]
                assert cnt == (1 if other == table_name else 0)
        finally:
            raw.close()

        with factory() as session:
            assert has_active_workflow_state(session) is True
            session.rollback()
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 409
            assert caught.value.code is ErrorCode.DEMO_RESET_BLOCKED
    finally:
        engine.dispose()


def test_migrated_0008_full_f0_f1_rb3_chain_refuses_reset_and_preserves_rows(
    tmp_path: Path,
) -> None:
    """Real F0 -> F1 -> RB3 persistence chain on migrated 0008 DB refuses reset with 409."""
    db_path = tmp_path / "full_rb3_chain.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        _, doc_principal, _ = _issue_user_session(factory, "demo_doctor")

        upload_root = tmp_path / "uploads"
        with factory() as session:
            verified_doc_id = _insert_verified_f0_document(
                session,
                patient_id=PATIENT_B_ID,
                external_ref="DEMO-B-001",
                label="rb3-chain-b",
                upload_root=upload_root,
            )
            latest_sbp_id = session.execute(
                select(Observation.id)
                .where(
                    Observation.patient_id == PATIENT_B_ID,
                    Observation.measure_type == "systolic_bp",
                )
                .order_by(Observation.measured_at.desc())
                .limit(1)
            ).scalar_one()
            obs_ids = (latest_sbp_id,)
            session.commit()

        with factory() as session:
            _clean_boundary(session)
            f0 = create_run_foundation(
                session,
                principal=doc_principal,
                patient_id=PATIENT_B_ID,
                document_ids=(verified_doc_id,),
                observation_ids=obs_ids,
                omissions=(),
                client_request_id="req-rb3-chain-001",
                as_of_utc=BASE_NOW,
                auth_clock=lambda: F0_AUTH_CLOCK,
            )
            session.commit()

        with factory() as session:
            evaluate_run_verification_gate(
                session,
                principal=doc_principal,
                run_id=f0.run_id,
                validation_clock=BASE_NOW,
                upload_root=str(upload_root),
            )

        with factory() as session:
            persist_run_review_items(
                session,
                principal=doc_principal,
                run_id=f0.run_id,
                validation_clock=BASE_NOW,
                upload_root=str(upload_root),
            )

        with factory() as session:
            before_counts = {
                "workflow_run": len(session.execute(select(WorkflowRun)).scalars().all()),
                "run_selected_observation": len(
                    session.execute(select(RunSelectedObservation)).scalars().all()
                ),
                "run_gate_evaluation": len(
                    session.execute(select(RunGateEvaluation)).scalars().all()
                ),
                "review_item": len(session.execute(select(ReviewItem)).scalars().all()),
                "evidence_link": len(session.execute(select(EvidenceLink)).scalars().all()),
                "review_evaluation": len(session.execute(select(ReviewEvaluation)).scalars().all()),
            }
            assert before_counts["workflow_run"] == 1
            assert before_counts["run_gate_evaluation"] == 1
            assert before_counts["review_evaluation"] == 1
            assert before_counts["review_item"] >= 1
            assert before_counts["evidence_link"] >= 1

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        _assert_neutral_blocked_problem(resp.json())

        with factory() as session:
            assert (
                len(session.execute(select(WorkflowRun)).scalars().all())
                == before_counts["workflow_run"]
            )
            assert (
                len(session.execute(select(ReviewItem)).scalars().all())
                == before_counts["review_item"]
            )
            assert (
                len(session.execute(select(EvidenceLink)).scalars().all())
                == before_counts["evidence_link"]
            )
            assert (
                len(session.execute(select(ReviewEvaluation)).scalars().all())
                == before_counts["review_evaluation"]
            )
    finally:
        engine.dispose()


def test_run_scoped_verification_issue_refuses_while_document_only_allows(
    tmp_path: Path,
) -> None:
    """``verification_issue.workflow_run_id IS NOT NULL`` refuses; ``NULL`` allows."""
    db_path = tmp_path / "vi_scope.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        try:
            raw.execute("PRAGMA foreign_keys = OFF")
            raw.execute(
                """
                INSERT INTO verification_issue (
                    id, patient_id, workflow_run_id, document_id, issue_type,
                    reason_code, fact_ids, blocking, message, state, created_at
                ) VALUES (?, ?, ?, NULL, 'VI-001', 'synthetic_run_issue', '[]',
                          1, 'Run-scoped issue', 'open', ?)
                """,
                (FAKE_UUID_1, PATIENT_A_ID, FAKE_UUID_2, format_utc(BASE_NOW)),
            )
            raw.commit()
        finally:
            raw.close()

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        _assert_neutral_blocked_problem(resp.json())
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("event_type", "workflow_run_id"),
    [
        ("access.denied", FAKE_UUID_2),
        ("workflow.run.started", None),
        ("workflow.gate.evaluated", None),
        ("WORKFLOW.custom.mixed", None),
    ],
)
def test_scoped_workflow_audit_event_refuses_reset(
    tmp_path: Path, event_type: str, workflow_run_id: str | None
) -> None:
    """Workflow-scoped audit rows refuse reset even with all 9 workflow tables empty."""
    db_path = tmp_path / f"audit_{event_type.replace('.', '_')}.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        try:
            raw.execute("PRAGMA foreign_keys = OFF")
            raw.execute(
                """
                INSERT INTO audit_event (
                    id, event_type, actor_type, actor_id, patient_id,
                    workflow_run_id, subject_type, subject_id, outcome,
                    safe_detail, idempotency_key, created_at
                ) VALUES (?, ?, 'system', NULL, NULL, ?, 'synthetic', NULL,
                          'ok', 'synthetic workflow audit', ?, ?)
                """,
                (
                    FAKE_UUID_1,
                    event_type,
                    workflow_run_id,
                    f"idem-{event_type}",
                    format_utc(BASE_NOW),
                ),
            )
            raw.commit()
        finally:
            raw.close()

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 409
        _assert_neutral_blocked_problem(resp.json())
    finally:
        engine.dispose()


# =============================================================================
# 3. Same-clock auth boundary, BEGIN IMMEDIATE ordering & authority mutations
# =============================================================================


def test_http_reset_executes_begin_immediate_before_auth_reads_and_no_last_used_write(
    tmp_path: Path,
) -> None:
    """``BEGIN IMMEDIATE`` precedes any SELECT on session/user; refusal does no writes."""
    db_path = tmp_path / "sql_order.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, admin_session_id = _issue_user_session(factory, "demo_admin")
        with factory() as session:
            before_last_used = session.get(UserSession, admin_session_id).last_used_at  # type: ignore[union-attr]

        statements: list[str] = []

        @event.listens_for(engine, "before_cursor_execute")
        def _trace(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            statements.append(statement.strip())

        later_clock = {"now": BASE_NOW + timedelta(minutes=15)}
        client = _make_client(factory, db_path=db_path, demo_mode=False, clock_holder=later_clock)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 403
        assert resp.json()["code"] == ErrorCode.DEMO_MODE_REQUIRED.value

        non_pragma = [s for s in statements if not s.upper().startswith("PRAGMA")]
        assert non_pragma, "Expected traced SQL statements"
        assert non_pragma[0].upper() == "BEGIN IMMEDIATE"
        assert not any("UPDATE" in s.upper() and "session" in s.lower() for s in non_pragma)

        with factory() as session:
            after_last_used = session.get(UserSession, admin_session_id).last_used_at  # type: ignore[union-attr]
            assert after_last_used == before_last_used
    finally:
        engine.dispose()


def test_same_clock_auth_boundaries(tmp_path: Path) -> None:
    """``created_at <= now < expires_at``: exact created_at passes; -1s and ==expires fail."""
    db_path = tmp_path / "clock_boundary.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, admin_principal, _ = _issue_user_session(
            factory, "demo_admin", now=BASE_NOW, ttl_minutes=60
        )
        before_created = BASE_NOW - timedelta(seconds=1)
        exact_expiry = BASE_NOW + timedelta(minutes=60)

        # Before created_at -> 401 E_UNAUTHENTICATED (HTTP + direct)
        holder = {"now": before_created}
        client = _make_client(factory, db_path=db_path, clock_holder=holder)
        r_early = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_early.status_code == 401
        assert r_early.headers.get("WWW-Authenticate") == "Bearer"
        assert r_early.json()["code"] == ErrorCode.UNAUTHENTICATED.value
        assert r_early.json()["detail"] == UNAUTHENTICATED_DETAIL

        # Exact expires_at -> 401 E_UNAUTHENTICATED (HTTP + direct)
        holder["now"] = exact_expiry
        r_exp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_exp.status_code == 401
        assert r_exp.headers.get("WWW-Authenticate") == "Bearer"
        assert r_exp.json()["code"] == ErrorCode.UNAUTHENTICATED.value
        assert r_exp.json()["detail"] == UNAUTHENTICATED_DETAIL

        with factory() as session:
            for bad_clock in (before_created, exact_expiry):
                with pytest.raises(ApiError) as caught:
                    reset_demo(
                        session,
                        principal=admin_principal,
                        demo_mode=True,
                        seed_password=NEXT_SEED_PASSWORD,
                        now=bad_clock,
                        request_id=REQUEST_ID,
                    )
                assert caught.value.status_code == 401
                assert caught.value.code is ErrorCode.UNAUTHENTICATED

        # Exact created_at == now -> valid (200)
        holder["now"] = BASE_NOW
        r_exact = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_exact.status_code == 200, r_exact.text
    finally:
        engine.dispose()


def test_revoked_expired_deactivated_downgraded_and_synthetic_authority(
    tmp_path: Path,
) -> None:
    """Separate-connection authority changes take effect immediately under lock (H1a)."""
    db_path = tmp_path / "authority.db"
    engine, factory = _seed_file_db(db_path)
    try:
        client = _make_client(factory, db_path=db_path)

        # Missing / wrong-scheme / unknown token produce identical uniform 401 payload.
        missing = client.post("/api/v1/demo/reset")
        basic = client.post("/api/v1/demo/reset", headers={"Authorization": "Basic dXNlcjpwYXNz"})
        unknown = client.post(
            "/api/v1/demo/reset", headers={"Authorization": "Bearer unknown-token-value"}
        )
        for resp in (missing, basic, unknown):
            assert resp.status_code == 401
            assert resp.headers.get("WWW-Authenticate") == "Bearer"
            assert resp.json()["code"] == ErrorCode.UNAUTHENTICATED.value
            assert resp.json()["detail"] == UNAUTHENTICATED_DETAIL

        # H1a: synthetic Principal with no stored session row is rejected (no bypass).
        with factory() as session:
            admin_user = session.execute(
                select(User).where(User.username == "demo_admin")
            ).scalar_one()
            synthetic = Principal(
                user_id=admin_user.id,
                username=admin_user.username,
                display_name=admin_user.display_name,
                role=Role.DEMO_ADMIN,
                patient_id=None,
                session_id="synthetic-nonexistent-session",
            )
            session.rollback()
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=synthetic,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 401
            assert caught.value.code is ErrorCode.UNAUTHENTICATED

        # 1) Revoked on separate connection.
        tok_rev, prin_rev, sid_rev = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        raw.execute(
            "UPDATE session SET revoked_at = ? WHERE id = ?",
            (format_utc(BASE_NOW), sid_rev),
        )
        raw.commit()
        raw.close()
        r_rev = client.post("/api/v1/demo/reset", headers={"Authorization": f"Bearer {tok_rev}"})
        assert r_rev.status_code == 401
        assert r_rev.json()["detail"] == UNAUTHENTICATED_DETAIL
        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=prin_rev,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 401

        # 2) Expired on separate connection.
        tok_exp, prin_exp, sid_exp = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        raw.execute(
            "UPDATE session SET expires_at = ? WHERE id = ?",
            (format_utc(BASE_NOW - timedelta(seconds=1)), sid_exp),
        )
        raw.commit()
        raw.close()
        r_exp = client.post("/api/v1/demo/reset", headers={"Authorization": f"Bearer {tok_exp}"})
        assert r_exp.status_code == 401
        assert r_exp.json()["detail"] == UNAUTHENTICATED_DETAIL
        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=prin_exp,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 401

        # 3) Deactivated user on separate connection.
        tok_deact, prin_deact, _ = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        raw.execute("UPDATE user SET is_active = 0 WHERE username = 'demo_admin'")
        raw.commit()
        raw.close()
        r_deact = client.post(
            "/api/v1/demo/reset", headers={"Authorization": f"Bearer {tok_deact}"}
        )
        assert r_deact.status_code == 401
        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=prin_deact,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 401

        # 4) Reactivated user, downgraded role (demo_admin -> doctor) on separate connection,
        #    while a warm SQLAlchemy Session holds a stale identity-map User.
        raw = sqlite3.connect(db_path)
        raw.execute("UPDATE user SET is_active = 1, role = 'doctor' WHERE username = 'demo_admin'")
        raw.commit()
        raw.close()
        r_down = client.post("/api/v1/demo/reset", headers={"Authorization": f"Bearer {tok_deact}"})
        assert r_down.status_code == 403
        assert r_down.json()["code"] == ErrorCode.FORBIDDEN.value

        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=prin_deact,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 403
            assert caught.value.code is ErrorCode.FORBIDDEN
    finally:
        engine.dispose()


def test_direct_reset_rejects_naive_clock(tmp_path: Path) -> None:
    """Naive timestamps are rejected with 400 E_VALIDATION before opening a transaction."""
    db_path = tmp_path / "naive_clock.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, admin_principal, _ = _issue_user_session(factory, "demo_admin")
        naive = datetime(2026, 11, 14, 12, 0, 0)
        with factory() as session:
            with pytest.raises(ApiError) as c1:
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=naive,
                    request_id=REQUEST_ID,
                )
            assert c1.value.status_code == 400
            assert c1.value.code is ErrorCode.VALIDATION
            assert not session.in_transaction()

            with pytest.raises(ApiError) as c2:
                reset_demo_authenticated(
                    session,
                    raw_token=admin_token,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    clock=lambda: naive,
                    request_id=REQUEST_ID,
                )
            assert c2.value.status_code == 400
            assert c2.value.code is ErrorCode.VALIDATION
            assert not session.in_transaction()
    finally:
        engine.dispose()


# =============================================================================
# 4. Incompatible caller-owned transaction rejected WITHOUT commit or rollback
# =============================================================================


def test_rejects_caller_owned_transactions_without_commit_or_rollback(
    tmp_path: Path,
) -> None:
    """Active read tx, flushed write tx, and staged ORM objects stay untouched on 400."""
    db_path = tmp_path / "caller_tx.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, admin_principal, _ = _issue_user_session(factory, "demo_admin")

        # Case A: Open read transaction.
        with factory() as session:
            _ = session.execute(select(User.id).limit(1)).scalar_one()
            assert session.in_transaction()
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert session.in_transaction()
            session.rollback()

        # Case B: Flushed uncommitted write transaction (must be neither committed nor rolled back).
        marker_id = "88888888-8888-4888-8888-888888888881"
        with factory() as session:
            _insert_audit_row(
                session,
                event_id=marker_id,
                event_type="test.caller_marker",
                idem_key="caller-owned-tx-marker-1",
            )
            session.flush()
            assert session.in_transaction()

            with pytest.raises(ApiError) as caught:
                reset_demo_authenticated(
                    session,
                    raw_token=admin_token,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    clock=lambda: BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert session.in_transaction()

            # Still visible inside caller's transaction (not rolled back).
            assert session.get(AuditEvent, marker_id) is not None
            # Still invisible on a separate connection (not committed).
            with factory() as observer:
                assert observer.get(AuditEvent, marker_id) is None

            # Caller retains full ownership and commits cleanly.
            session.commit()

        with factory() as observer:
            assert observer.get(AuditEvent, marker_id) is not None

        # Case C: Unflushed staged object in db.new.
        staged_id = "88888888-8888-4888-8888-888888888882"
        with factory() as session:
            marker = AuditEvent(
                id=staged_id,
                event_type="test.staged_marker",
                actor_type="system",
                actor_id=None,
                patient_id=None,
                workflow_run_id=None,
                subject_type="synthetic",
                subject_id=None,
                outcome="ok",
                safe_detail="staged",
                idempotency_key="caller-staged-marker-2",
                created_at=format_utc(BASE_NOW),
            )
            session.add(marker)
            assert marker in session.new
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert marker in session.new
            session.rollback()
    finally:
        engine.dispose()


# =============================================================================
# 5. Verified SQLite lock contention vs unexpected OperationalError
# =============================================================================


def test_real_sqlite_lock_contention_returns_503_with_retry_after(tmp_path: Path) -> None:
    """Sibling connection holding ``BEGIN IMMEDIATE`` triggers 503 E_DATABASE_BUSY."""
    db_path = tmp_path / "lock_busy.db"
    engine, factory = _seed_file_db(db_path, timeout_seconds=0.05)
    try:
        admin_token, admin_principal, admin_session_id = _issue_user_session(factory, "demo_admin")
        blocker = sqlite3.connect(db_path, isolation_level=None, timeout=0.05)
        try:
            blocker.execute("BEGIN IMMEDIATE")

            client = _make_client(factory, db_path=db_path)
            resp = client.post(
                "/api/v1/demo/reset",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert resp.status_code == 503
            assert resp.headers.get("Retry-After") == DATABASE_BUSY_RETRY_AFTER_SECONDS
            payload = resp.json()
            assert payload["code"] == ErrorCode.DATABASE_BUSY.value
            assert payload["detail"] == DATABASE_BUSY_DETAIL
            assert "application/problem+json" in resp.headers["content-type"]

            with factory() as session:
                with pytest.raises(ApiError) as caught:
                    reset_demo(
                        session,
                        principal=admin_principal,
                        demo_mode=True,
                        seed_password=NEXT_SEED_PASSWORD,
                        now=BASE_NOW,
                        request_id=REQUEST_ID,
                    )
                assert caught.value.status_code == 503
                assert caught.value.code is ErrorCode.DATABASE_BUSY
                assert caught.value.headers == {"Retry-After": DATABASE_BUSY_RETRY_AFTER_SECONDS}
                assert not session.in_transaction()
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()

        # After lock release, existing session survived and reset succeeds cleanly.
        with factory() as session:
            assert session.get(UserSession, admin_session_id) is not None

        client = _make_client(factory, db_path=db_path)
        ok = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert ok.status_code == 200, ok.text
    finally:
        engine.dispose()


def test_unexpected_operational_errors_are_not_masked_as_database_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-lock SQLite OperationalErrors (schema, I/O, readonly, corrupt, full) stay 500."""
    # Real SQLite errorcode checks (Python 3.11+ sets sqlite_errorcode on sqlite3.OperationalError).
    mem = sqlite3.connect(":memory:")
    try:
        for bad_sql in (
            "SELECT * FROM no_such_table_xyz",
            'SELECT * FROM "database is locked"',
        ):
            with pytest.raises(sqlite3.OperationalError) as exc_info:
                mem.execute(bad_sql)
            wrapped = OperationalError(bad_sql, {}, exc_info.value)
            assert _is_sqlite_lock_contention(wrapped) is False
    finally:
        mem.close()

    # Extended busy/locked primary codes 5 and 6 match; codes 1/8/10/11/13/15 do NOT.
    class _StubDriverError(Exception):
        def __init__(self, msg: str, code: int | None) -> None:
            super().__init__(msg)
            self.sqlite_errorcode = code

    for busy_code in (5, 261, 517, 773, 6, 262):
        assert (
            _is_sqlite_lock_contention(
                OperationalError("BEGIN IMMEDIATE", {}, _StubDriverError("locked", busy_code))
            )
            is True
        )
    for non_busy_code in (1, 8, 10, 11, 13, 15):
        assert (
            _is_sqlite_lock_contention(
                OperationalError("SQL", {}, _StubDriverError("database is locked", non_busy_code))
            )
            is False
        )

    # Fallback when sqlite_errorcode is absent: strict prefix match only.
    assert (
        _is_sqlite_lock_contention(OperationalError("SQL", {}, Exception("database is locked")))
        is True
    )
    assert (
        _is_sqlite_lock_contention(
            OperationalError("SQL", {}, Exception("database table is locked"))
        )
        is True
    )
    assert (
        _is_sqlite_lock_contention(
            OperationalError("SQL", {}, Exception("no such table: database is locked"))
        )
        is False
    )
    assert (
        _is_sqlite_lock_contention(OperationalError("SQL", {}, Exception("disk I/O error")))
        is False
    )
    assert (
        _is_sqlite_lock_contention(
            OperationalError("SQL", {}, Exception("attempt to write a readonly database"))
        )
        is False
    )

    # Integration: HTTP returns 500 E_INTERNAL (no Retry-After), direct raises OperationalError.
    db_path = tmp_path / "schema_err.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, admin_principal, _ = _issue_user_session(factory, "demo_admin")

        def _boom(*_args: Any, **_kwargs: Any) -> Any:
            err = _StubDriverError("no such table: broken_table", 1)
            raise OperationalError("SELECT 1", {}, err)

        monkeypatch.setattr("app.services.demo.reset_demo_data", _boom)

        with factory() as session:
            with pytest.raises(OperationalError):
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert not session.in_transaction()

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 500
        assert "Retry-After" not in resp.headers
        assert resp.json()["code"] == ErrorCode.INTERNAL.value
    finally:
        engine.dispose()


# =============================================================================
# 6. Rollback after mid-reset failure (no partial reset)
# =============================================================================


def test_rollback_after_mid_reset_failure_leaves_zero_partial_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure after ``clear_demo_data`` rolls back completely inside ``BEGIN IMMEDIATE``."""
    db_path = tmp_path / "mid_failure.db"
    engine, factory = _seed_file_db(db_path)
    try:
        with factory() as session:
            doc_id = _insert_synthetic_p3_rows(session)
            session.commit()

        admin_token, _, admin_session_id = _issue_user_session(factory, "demo_admin")
        with factory() as session:
            before_audit_count = len(session.execute(select(AuditEvent)).scalars().all())

        def _fail_audit(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("injected mid-reset failure after reseed")

        monkeypatch.setattr("app.services.demo.append_audit_event", _fail_audit)

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 500
        assert resp.json()["code"] == ErrorCode.INTERNAL.value

        # Separate connection verifies pre-reset P3 document, session, users, and audit intact.
        with factory() as observer:
            assert observer.get(Document, doc_id) is not None
            assert observer.get(UserSession, admin_session_id) is not None
            assert len(observer.execute(select(User)).scalars().all()) == 6
            assert len(observer.execute(select(Observation)).scalars().all()) == 17
            assert len(observer.execute(select(AuditEvent)).scalars().all()) == before_audit_count
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
                ).first()
                is None
            )
    finally:
        engine.dispose()


# =============================================================================
# 7. Actual F0 / reset race investigation (B5_F0_FENCING=OPEN)
# =============================================================================


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
def test_f0_reset_race_investigation_distinguishes_unresolved_race_from_b5_guarantees(
    tmp_path: Path, journal_mode: str
) -> None:
    """Investigate actual F0 vs locked-reset interleavings on migrated ``0008``.

    Distinguishes four empirically demonstrated outcomes:

    1. **Empty selection (`document_ids=()`)**: rejected before any insert by
       ``create_run_foundation`` (``409 E_VALIDATION`` via
       ``empty_selected_source_set`` in ``p4_recovery_selection_candidate``).
    2. **Pre-INSERT TOCTOU race (`B5_F0_FENCING=OPEN`)**: unmodified
       ``create_run_foundation`` has no ``BEGIN IMMEDIATE``; under default
       ``pysqlite`` ``isolation_level=""``, its pre-insert auth/patient/document
       ``SELECT``s leave ``dbapi_connection.in_transaction == False``. A sibling
       ``reset_demo_authenticated`` commits ``200 OK`` inside that window,
       wiping the doctor session and deleting ``document`` while reseeding
       deterministic ``user``/``patient`` UUIDs. When F0 resumes with a deleted
       session, ``INSERT INTO workflow_run`` itself **succeeds**, and only the
       incidental downstream FK on ``run_selected_document.document_id`` fails
       with an unhandled ``IntegrityError`` (not a typed ``401``/``503``).
    3. **Mid-INSERT pre-COMMIT lock window (B5-core guarantee)**: once F0 has
       executed ``INSERT INTO workflow_run`` (implicitly holding SQLite's
       write lock), a sibling locked reset fails closed with ``503
       E_DATABASE_BUSY`` and ``Retry-After: 1``.
    4. **Post-COMMIT window (B5-core guarantee)**: once F0 commits, any
       subsequent locked reset fails closed with ``409 E_DEMO_RESET_BLOCKED``.
    """
    db_path = tmp_path / f"f0_race_{journal_mode.lower()}.db"
    engine_f0, factory_f0 = _seed_file_db(db_path, timeout_seconds=0.1)
    engine_reset = _make_engine(db_path, timeout_seconds=0.1)
    factory_reset = _make_factory(engine_reset)
    try:
        raw_mode = sqlite3.connect(db_path)
        try:
            active_mode = raw_mode.execute(f"PRAGMA journal_mode = {journal_mode}").fetchone()[0]
            assert active_mode.upper() == journal_mode
        finally:
            raw_mode.close()

        admin_token, _, _ = _issue_user_session(factory_reset, "demo_admin")
        _, doc_principal, doc_session_id = _issue_user_session(factory_f0, "demo_doctor")

        with factory_f0() as session:
            verified_doc_id = _insert_verified_f0_document(
                session,
                patient_id=PATIENT_B_ID,
                external_ref="DEMO-B-001",
                label=f"race-{journal_mode.lower()}-1",
            )
            obs_ids = tuple(
                session.execute(
                    select(Observation.id).where(Observation.patient_id == PATIENT_B_ID)
                )
                .scalars()
                .all()
            )
            session.commit()

        # (1) Empty document_ids=() is rejected by p4_recovery_selection_candidate before INSERT.
        with factory_f0() as session:
            with pytest.raises(ApiError) as empty_err:
                create_run_foundation(
                    session,
                    principal=doc_principal,
                    patient_id=PATIENT_B_ID,
                    document_ids=(),
                    observation_ids=obs_ids,
                    omissions=(),
                    client_request_id=f"req-empty-{journal_mode.lower()}-001",
                    as_of_utc=BASE_NOW,
                    auth_clock=lambda: F0_AUTH_CLOCK,
                )
            assert empty_err.value.status_code == 409
            assert empty_err.value.code is ErrorCode.VALIDATION
            session.rollback()

        # (2) HISTORICAL F0 OPEN RACE -> PREVENTIVE FENCING ASSERTION.
        #
        # Historical evidence (retained verbatim in PHASE_5_REPORT.md): F0 used
        # to read authority/sources with no writer lock, so a sibling reset could
        # commit inside that gap; F0 then inserted ``workflow_run`` past the
        # deleted session and only an incidental downstream FK aborted the call.
        #
        # The same interleaving is now driven at the *first available
        # instrumented boundary inside F0*, i.e. the ``BEGIN IMMEDIATE`` writer
        # lock. Two sub-stages are exercised so a regression at either point is
        # named explicitly:
        #   (2a) reset commits *before* F0 acquires the lock (the original gap);
        #   (2b) reset is attempted *while* F0 holds the lock (post-lock).
        lock_seen = threading.Event()
        release_f0 = threading.Event()
        hook_state: dict[str, Any] = {
            "mode": "gate_lock",
            "paused": False,
            "writer_lock_held": None,
            "workflow_run_insert_succeeded": False,
            "workflow_run_insert_attempted": False,
        }

        @event.listens_for(engine_f0, "before_cursor_execute")
        def _pause_before_writer_lock(
            conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            upper = statement.lstrip().upper()
            if hook_state["mode"] == "gate_lock" and not hook_state["paused"]:
                if upper.startswith("BEGIN IMMEDIATE"):
                    # Gated *before* the lock statement runs: this is exactly the
                    # historical read/validate window, expressed as one causal
                    # boundary instead of a sleep.
                    hook_state["paused"] = True
                    lock_seen.set()
                    assert release_f0.wait(timeout=10.0), "F0 release timed out"
                return
            if upper.startswith("INSERT INTO WORKFLOW_RUN"):
                hook_state["workflow_run_insert_attempted"] = True
                hook_state["writer_lock_held"] = bool(
                    conn.connection.dbapi_connection.in_transaction
                )

        @event.listens_for(engine_f0, "after_cursor_execute")
        def _observe_after_workflow_run_insert(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            if statement.lstrip().upper().startswith("INSERT INTO WORKFLOW_RUN"):
                hook_state["workflow_run_insert_succeeded"] = True

        f0_result: dict[str, Any] = {}

        def _run_f0() -> None:
            try:
                with factory_f0() as session:
                    create_run_foundation(
                        session,
                        principal=doc_principal,
                        patient_id=PATIENT_B_ID,
                        document_ids=(verified_doc_id,),
                        observation_ids=obs_ids,
                        omissions=(),
                        client_request_id=f"req-race-{journal_mode.lower()}-001",
                        as_of_utc=BASE_NOW,
                        auth_clock=lambda: F0_AUTH_CLOCK,
                    )
                    session.commit()
            except BaseException as exc:  # pragma: no cover - thread error capture
                f0_result["error"] = exc
                lock_seen.set()

        # ---- (2a) reset commits in the historical pre-lock window ----
        f0_thread = threading.Thread(target=_run_f0, daemon=True)
        f0_thread.start()
        assert lock_seen.wait(timeout=10.0), "F0 never reached the writer lock"
        with factory_reset() as reset_session:
            outcome = reset_demo_authenticated(
                reset_session,
                raw_token=admin_token,
                demo_mode=True,
                seed_password=NEXT_SEED_PASSWORD,
                clock=lambda: BASE_NOW,
                request_id=REQUEST_ID,
            )
            assert outcome.cases_loaded == ("A_stable", "B_changed", "C_ambiguous_ocr")
        # The reset deleted the doctor session and reseeded the synthetic rows.
        release_f0.set()
        f0_thread.join(timeout=10.0)
        assert not f0_thread.is_alive()

        # PREVENTIVE FENCING: F0 refuses the stale authority with a neutral
        # error and never executes ``INSERT INTO workflow_run`` at all.
        assert isinstance(f0_result.get("error"), ApiError), f0_result
        assert f0_result["error"].status_code == 403
        assert f0_result["error"].code is ErrorCode.FORBIDDEN
        assert hook_state["workflow_run_insert_attempted"] is False
        assert hook_state["workflow_run_insert_succeeded"] is False

        with factory_reset() as observer:
            assert observer.get(UserSession, doc_session_id) is None
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
            for model in (RunSelectedDocument, RunSelectedObservation, RunSourceOmission):
                assert observer.execute(select(model)).scalars().all() == []
            assert observer.execute(text("PRAGMA foreign_key_check")).fetchall() == []

        # ---- (2b) reset attempted while F0 holds the writer lock ----
        hook_state["mode"] = "hold_lock"
        hook_state["paused"] = False
        f0_holds_lock = threading.Event()
        release_locked_f0 = threading.Event()

        @event.listens_for(engine_f0, "after_cursor_execute")
        def _hold_after_lock(
            conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            # Pauses *after* ``BEGIN IMMEDIATE`` has actually run, i.e. while F0
            # holds SQLite's writer lock and is still reading stored authority.
            if hook_state["mode"] != "hold_lock" or hook_state["paused"]:
                return
            if statement.lstrip().upper().startswith("BEGIN IMMEDIATE"):
                assert conn.connection.dbapi_connection.in_transaction is True
                hook_state["paused"] = True
                f0_holds_lock.set()
                assert release_locked_f0.wait(timeout=10.0), "F0 release timed out"

        fresh_admin_token, _, _ = _issue_user_session(factory_reset, "demo_admin")
        _, doc_principal_2, _ = _issue_user_session(factory_f0, "demo_doctor")
        with factory_f0() as session:
            locked_doc_id = _insert_verified_f0_document(
                session,
                patient_id=PATIENT_B_ID,
                external_ref="DEMO-B-001",
                label=f"race-{journal_mode.lower()}-locked",
            )
            session.commit()

        locked_result: dict[str, Any] = {}

        def _run_f0_locked() -> None:
            try:
                with factory_f0() as session:
                    create_run_foundation(
                        session,
                        principal=doc_principal_2,
                        patient_id=PATIENT_B_ID,
                        document_ids=(locked_doc_id,),
                        observation_ids=obs_ids,
                        omissions=(),
                        client_request_id=f"req-race-{journal_mode.lower()}-locked",
                        as_of_utc=BASE_NOW,
                        auth_clock=lambda: F0_AUTH_CLOCK,
                    )
                    session.commit()
            except BaseException as exc:  # pragma: no cover - thread error capture
                locked_result["error"] = exc
                f0_holds_lock.set()

        locked_thread = threading.Thread(target=_run_f0_locked, daemon=True)
        locked_thread.start()
        assert f0_holds_lock.wait(timeout=10.0), "F0 never reached the writer lock"
        with factory_reset() as reset_session, pytest.raises(ApiError) as busy_err:
            reset_demo_authenticated(
                reset_session,
                raw_token=fresh_admin_token,
                demo_mode=True,
                seed_password=NEXT_SEED_PASSWORD,
                clock=lambda: BASE_NOW,
                request_id=REQUEST_ID,
            )
        # PREVENTIVE FENCING: a competing reset cannot bypass F0's writer lock.
        assert busy_err.value.status_code == 503
        assert busy_err.value.code is ErrorCode.DATABASE_BUSY
        assert busy_err.value.headers == {"Retry-After": DATABASE_BUSY_RETRY_AFTER_SECONDS}
        release_locked_f0.set()
        locked_thread.join(timeout=10.0)
        assert not locked_thread.is_alive()
        assert "error" not in locked_result, locked_result
        with factory_reset() as observer:
            assert observer.get(UserSession, doc_principal_2.session_id) is not None
            assert len(observer.execute(select(WorkflowRun)).scalars().all()) == 1

        # (3) Mid-INSERT pre-COMMIT window: B5-core returns 503 E_DATABASE_BUSY + Retry-After: 1.
        hook_state["mode"] = "off"
        fresh_admin_token, _, _ = _issue_user_session(factory_reset, "demo_admin")
        _, fresh_doc_principal, _ = _issue_user_session(factory_f0, "demo_doctor")
        with factory_f0() as session:
            verified_doc_id_2 = _insert_verified_f0_document(
                session,
                patient_id=PATIENT_B_ID,
                external_ref="DEMO-B-001",
                label=f"race-{journal_mode.lower()}-2",
            )
            session.commit()

        with factory_f0() as f0_session:
            receipt = create_run_foundation(
                f0_session,
                principal=fresh_doc_principal,
                patient_id=PATIENT_B_ID,
                document_ids=(verified_doc_id_2,),
                observation_ids=obs_ids,
                omissions=(),
                client_request_id=f"req-race-{journal_mode.lower()}-002",
                as_of_utc=BASE_NOW,
                auth_clock=lambda: F0_AUTH_CLOCK,
            )
            # F0 has flushed writes (holding SQLite writer lock) but not committed yet.
            with factory_reset() as reset_session:
                with pytest.raises(ApiError) as busy_err:
                    reset_demo_authenticated(
                        reset_session,
                        raw_token=fresh_admin_token,
                        demo_mode=True,
                        seed_password=NEXT_SEED_PASSWORD,
                        clock=lambda: BASE_NOW,
                        request_id=REQUEST_ID,
                    )
                assert busy_err.value.status_code == 503
                assert busy_err.value.code is ErrorCode.DATABASE_BUSY
                assert busy_err.value.headers == {"Retry-After": DATABASE_BUSY_RETRY_AFTER_SECONDS}
            f0_session.commit()
            assert receipt.run_id

        # (4) Post-COMMIT window: B5-core deterministically refuses with 409 E_DEMO_RESET_BLOCKED.
        with factory_reset() as reset_session:
            with pytest.raises(ApiError) as blocked_err:
                reset_demo_authenticated(
                    reset_session,
                    raw_token=fresh_admin_token,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    clock=lambda: BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert blocked_err.value.status_code == 409
            assert blocked_err.value.code is ErrorCode.DEMO_RESET_BLOCKED
    finally:
        engine_f0.dispose()
        engine_reset.dispose()


def test_f0_unfenced_pre_insert_session_revocation_commits_ghost_run(
    tmp_path: Path,
) -> None:
    """HISTORICAL NAME, PREVENTIVE ASSERTION: the ghost run is now refused.

    **Why the historical identity is kept (owner-authorized F0 R1, correction
    F03).** ``test_f0_unfenced_pre_insert_session_revocation_commits_ghost_run``
    names the *previously demonstrated defect*: unfenced F0 used to commit a
    durable ``workflow_run`` when the doctor's session was revoked after F0's
    ``SELECT``s but before its first ``INSERT`` — deleting/revoking a session
    trips no foreign key, so the unauthorized run was persisted and then blocked
    every later demo reset. The original authorization required existing test
    identities to be preserved, so the name stays and the body now asserts that
    the very interleaving it is named for can no longer happen. The historical
    failing evidence remains recorded verbatim in ``PHASE_5_REPORT.md``.

    The identical interleaving is preserved here — same migrated ``0008``
    database, independent real connections, deterministic synchronization, real
    session revocation — but the observation is now the guarded outcome:

    * the revocation is issued while F0 is paused at the causal boundary in
      front of F0's writer lock (the historical read/validate window);
    * F0 must refuse with the neutral ``403 E_FORBIDDEN`` authority error;
    * ``INSERT INTO workflow_run`` must never execute, so no ghost run, manifest
      or ``workflow.run.started`` audit row is persisted;
    * because no run exists, a subsequent demo reset must **not** be blocked by
      ``409 E_DEMO_RESET_BLOCKED`` — it succeeds, which is direct evidence that
      the ghost run is gone.
    """
    db_path = tmp_path / "f0_revoke_race.db"
    engine_f0, factory_f0 = _seed_file_db(db_path, timeout_seconds=1.0)
    engine_admin = _make_engine(db_path, timeout_seconds=1.0)
    factory_admin = _make_factory(engine_admin)
    try:
        admin_token, _, _ = _issue_user_session(factory_admin, "demo_admin")
        _, doc_principal, doc_session_id = _issue_user_session(factory_f0, "demo_doctor")
        with factory_f0() as session:
            doc_id = _insert_verified_f0_document(
                session,
                patient_id=PATIENT_B_ID,
                external_ref="DEMO-B-001",
                label="revoke-race",
            )
            obs_ids = tuple(
                session.execute(
                    select(Observation.id).where(Observation.patient_id == PATIENT_B_ID)
                )
                .scalars()
                .all()
            )
            session.commit()

        at_writer_lock = threading.Event()
        revocation_committed = threading.Event()
        hook_state: dict[str, Any] = {
            "paused": False,
            "insert_attempted": False,
            "insert_succeeded": False,
        }

        @event.listens_for(engine_f0, "before_cursor_execute")
        def _pause_before_writer_lock(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            upper = statement.lstrip().upper()
            if upper.startswith("BEGIN IMMEDIATE") and not hook_state["paused"]:
                # Historical window: F0 has not yet serialized itself against
                # sibling writers, so a revocation can still commit here.
                hook_state["paused"] = True
                at_writer_lock.set()
                assert revocation_committed.wait(timeout=10.0), "revocation timed out"
            elif upper.startswith("INSERT INTO WORKFLOW_RUN"):
                hook_state["insert_attempted"] = True

        @event.listens_for(engine_f0, "after_cursor_execute")
        def _observe_insert(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            if statement.lstrip().upper().startswith("INSERT INTO WORKFLOW_RUN"):
                hook_state["insert_succeeded"] = True

        out: dict[str, Any] = {}

        def _worker() -> None:
            try:
                with factory_f0() as session:
                    receipt = create_run_foundation(
                        session,
                        principal=doc_principal,
                        patient_id=PATIENT_B_ID,
                        document_ids=(doc_id,),
                        observation_ids=obs_ids,
                        omissions=(),
                        client_request_id="req-f0-revoke-race-001",
                        as_of_utc=BASE_NOW,
                        auth_clock=lambda: F0_AUTH_CLOCK,
                    )
                    session.commit()
                    out["run_id"] = receipt.run_id
            except BaseException as exc:  # pragma: no cover - thread error capture
                out["error"] = exc
                at_writer_lock.set()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        assert at_writer_lock.wait(timeout=10.0), "F0 never reached the writer lock"

        # Sibling connection revokes the doctor session inside F0's entry window.
        raw = sqlite3.connect(db_path)
        try:
            raw.execute(
                "UPDATE session SET revoked_at = ? WHERE id = ?",
                (format_utc(BASE_NOW), doc_session_id),
            )
            raw.commit()
        finally:
            raw.close()
        revocation_committed.set()

        t.join(timeout=10.0)
        assert not t.is_alive()

        # PREVENTIVE FENCING: neutral authority refusal, and no write at all.
        assert isinstance(out.get("error"), ApiError), out
        assert out["error"].status_code == 403
        assert out["error"].code is ErrorCode.FORBIDDEN
        assert "run_id" not in out
        assert hook_state["insert_attempted"] is False
        assert hook_state["insert_succeeded"] is False

        with factory_admin() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
            for model in (RunSelectedDocument, RunSelectedObservation, RunSourceOmission):
                assert observer.execute(select(model)).scalars().all() == []
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "workflow.run.started")
                )
                .scalars()
                .all()
                == []
            )
            assert observer.execute(text("PRAGMA foreign_key_check")).fetchall() == []
            sess = observer.get(UserSession, doc_session_id)
            assert sess is not None and sess.revoked_at is not None

        # Because no ghost run was persisted, the reset is *not* blocked by
        # workflow history. (The revoked doctor session is replaced by the
        # reseed, so the reset succeeds and leaves the database clean.)
        with factory_admin() as reset_session:
            outcome = reset_demo_authenticated(
                reset_session,
                raw_token=admin_token,
                demo_mode=True,
                seed_password=NEXT_SEED_PASSWORD,
                clock=lambda: BASE_NOW,
                request_id=REQUEST_ID,
            )
            assert outcome.cases_loaded == ("A_stable", "B_changed", "C_ambiguous_ocr")
        with factory_admin() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        engine_f0.dispose()
        engine_admin.dispose()


# =============================================================================
# 8. P5-S2-B5-CORE-R1 — Post-lock live clock sampling & malformed 0008 guard
# =============================================================================


def test_live_clock_production_provider_uses_app_core_clock_utc_now() -> None:
    """Production ``live_clock`` returns ``app.core.clock.utc_now`` with no new primitive."""
    assert live_clock() is utc_now

    for rel in ("backend/app/api/v1/demo/router.py", "backend/app/services/demo.py"):
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {"now", "utcnow", "time", "monotonic"}, (
                    f"Unexpected direct wall-clock call {node.func.attr} in {rel}"
                )


@pytest.mark.parametrize(
    ("label", "post_lock_offset_seconds"),
    [
        ("exact_expiry", 3600),
        ("past_expiry", 3601),
    ],
)
def test_http_reset_session_valid_at_entry_but_expired_when_lock_acquired_returns_401(
    tmp_path: Path, label: str, post_lock_offset_seconds: int
) -> None:
    """Session valid at request entry that expires during lock acquisition gets uniform 401.

    Uses a real separate SQLite ``BEGIN IMMEDIATE`` lock holder and deterministic
    ``threading.Event`` synchronization with zero timing sleeps.
    """
    db_path = tmp_path / f"expire_during_lock_{label}.db"
    engine, factory = _seed_file_db(db_path, timeout_seconds=5.0)
    try:
        with factory() as session:
            doc_id = _insert_synthetic_p3_rows(session)
            session.commit()

        admin_token, _, admin_session_id = _issue_user_session(
            factory, "demo_admin", now=BASE_NOW, ttl_minutes=60
        )
        with factory() as session:
            before_last_used = session.get(UserSession, admin_session_id).last_used_at  # type: ignore[union-attr]
            before_audit_count = len(session.execute(select(AuditEvent)).scalars().all())

        # Clock is strictly VALID at request entry (1 second before expires_at).
        entry_time = BASE_NOW + timedelta(seconds=3599)
        expired_time = BASE_NOW + timedelta(seconds=post_lock_offset_seconds)
        clock_holder = {"now": entry_time}
        trace: list[str] = []
        clock_calls: list[datetime] = []
        entered_begin = threading.Event()
        release_done = threading.Event()

        def _instrumented_provider() -> Callable[[], datetime]:
            trace.append("request_entry")
            assert clock_holder["now"] < BASE_NOW + timedelta(minutes=60)

            def _sample() -> datetime:
                sampled = clock_holder["now"]
                clock_calls.append(sampled)
                trace.append("clock_sampled")
                return sampled

            return _sample

        @event.listens_for(engine, "before_cursor_execute")
        def _before_sql(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            upper = statement.strip().upper()
            if upper == "BEGIN IMMEDIATE":
                trace.append("before_begin_immediate")
                entered_begin.set()
            elif (
                upper.startswith("SELECT")
                and "FROM SESSION" in upper
                and "before_auth_select" not in trace
            ):
                trace.append("before_auth_select")

        @event.listens_for(engine, "after_cursor_execute")
        def _after_sql(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            if statement.strip().upper() == "BEGIN IMMEDIATE":
                trace.append("after_begin_immediate")

        client = _make_client(
            factory,
            db_path=db_path,
            clock_holder=clock_holder,
            live_clock_provider=_instrumented_provider,
        )

        # Confirm the token is genuinely valid at request entry before locking.
        me_resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {admin_token}"})
        assert me_resp.status_code == 200, me_resp.text
        trace.clear()

        # Hold SQLite writer lock on a sibling connection before issuing reset.
        blocker = sqlite3.connect(db_path, isolation_level=None, timeout=5.0)
        response_box: dict[str, Any] = {}
        try:
            blocker.execute("BEGIN IMMEDIATE")

            def _call_reset() -> None:
                response_box["resp"] = client.post(
                    "/api/v1/demo/reset",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )

            worker = threading.Thread(target=_call_reset, daemon=True)
            worker.start()
            assert entered_begin.wait(timeout=5.0), "Reset never attempted BEGIN IMMEDIATE"

            # Clock MUST NOT have been sampled while the writer lock is still held.
            assert clock_calls == []

            # Advance live clock to expired timestamp while holding the lock, then release.
            clock_holder["now"] = expired_time
            trace.append("lock_holder_advanced_clock_and_released")
            blocker.execute("ROLLBACK")
            release_done.set()

            worker.join(timeout=10.0)
            assert not worker.is_alive()
        finally:
            if not release_done.is_set():
                blocker.execute("ROLLBACK")
            blocker.close()

        resp = response_box["resp"]
        assert resp.status_code == 401, resp.text
        assert resp.headers.get("WWW-Authenticate") == "Bearer"
        body = resp.json()
        assert body["code"] == ErrorCode.UNAUTHENTICATED.value
        assert body["detail"] == UNAUTHENTICATED_DETAIL

        # Exact deterministic ordering proof (sampled strictly AFTER BEGIN IMMEDIATE and
        # BEFORE the first SELECT on session).
        assert clock_calls == [expired_time]
        assert trace == [
            "request_entry",
            "before_begin_immediate",
            "lock_holder_advanced_clock_and_released",
            "after_begin_immediate",
            "clock_sampled",
            "before_auth_select",
        ]

        # Zero reset mutations: synthetic document, session, last_used_at, and audit intact.
        with factory() as observer:
            assert observer.get(Document, doc_id) is not None
            sess = observer.get(UserSession, admin_session_id)
            assert sess is not None
            # Note: the pre-lock /auth/me probe updated last_used_at to entry_time;
            # confirm reset itself did NOT advance it to expired_time or remove the row.
            assert sess.last_used_at != format_utc(expired_time)
            assert before_last_used is not None or sess.last_used_at == format_utc(entry_time)
            assert len(observer.execute(select(User)).scalars().all()) == 6
            assert len(observer.execute(select(Observation)).scalars().all()) == 17
            assert len(observer.execute(select(AuditEvent)).scalars().all()) == before_audit_count
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
                ).first()
                is None
            )
    finally:
        engine.dispose()


def test_http_reset_session_still_valid_after_lock_wait_uses_post_lock_timestamp(
    tmp_path: Path,
) -> None:
    """When session stays valid after lock wait, response, audit & reseed use post-lock time."""
    db_path = tmp_path / "valid_after_lock.db"
    engine, factory = _seed_file_db(db_path, timeout_seconds=5.0)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin", now=BASE_NOW, ttl_minutes=60)
        post_lock_time = BASE_NOW + timedelta(minutes=30)
        clock_holder = {"now": BASE_NOW}
        entered_begin = threading.Event()
        released = threading.Event()
        sampled: list[datetime] = []

        def _provider() -> Callable[[], datetime]:
            def _sample() -> datetime:
                val = clock_holder["now"]
                sampled.append(val)
                return val

            return _sample

        @event.listens_for(engine, "before_cursor_execute")
        def _before_sql(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _params: Any,
            _ctx: Any,
            _many: bool,
        ) -> None:
            if statement.strip().upper() == "BEGIN IMMEDIATE":
                entered_begin.set()

        client = _make_client(
            factory,
            db_path=db_path,
            clock_holder=clock_holder,
            live_clock_provider=_provider,
        )
        blocker = sqlite3.connect(db_path, isolation_level=None, timeout=5.0)
        box: dict[str, Any] = {}
        try:
            blocker.execute("BEGIN IMMEDIATE")
            worker = threading.Thread(
                target=lambda: box.__setitem__(
                    "resp",
                    client.post(
                        "/api/v1/demo/reset",
                        headers={"Authorization": f"Bearer {admin_token}"},
                    ),
                ),
                daemon=True,
            )
            worker.start()
            assert entered_begin.wait(timeout=5.0)
            assert sampled == []
            clock_holder["now"] = post_lock_time
            blocker.execute("ROLLBACK")
            released.set()
            worker.join(timeout=10.0)
        finally:
            if not released.is_set():
                blocker.execute("ROLLBACK")
            blocker.close()

        resp = box["resp"]
        assert resp.status_code == 200, resp.text
        expected_iso = format_utc(post_lock_time)
        assert sampled == [post_lock_time]
        assert resp.json()["reset_at"] == expected_iso

        with factory() as observer:
            audit_row = observer.execute(
                select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
            ).scalar_one()
            assert audit_row.created_at == expected_iso
            reseeded_admin = observer.execute(
                select(User).where(User.username == "demo_admin")
            ).scalar_one()
            assert reseeded_admin.created_at == expected_iso
    finally:
        engine.dispose()


def test_http_reset_clock_not_sampled_on_lock_contention_503(tmp_path: Path) -> None:
    """When ``BEGIN IMMEDIATE`` times out with 503 E_DATABASE_BUSY, live clock is never called."""
    db_path = tmp_path / "busy_no_clock.db"
    engine, factory = _seed_file_db(db_path, timeout_seconds=0.05)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        calls: list[datetime] = []

        def _provider() -> Callable[[], datetime]:
            def _sample() -> datetime:
                calls.append(BASE_NOW)
                return BASE_NOW

            return _sample

        blocker = sqlite3.connect(db_path, isolation_level=None, timeout=0.05)
        try:
            blocker.execute("BEGIN IMMEDIATE")
            client = _make_client(factory, db_path=db_path, live_clock_provider=_provider)
            resp = client.post(
                "/api/v1/demo/reset",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert resp.status_code == 503
            assert resp.headers.get("Retry-After") == DATABASE_BUSY_RETRY_AFTER_SECONDS
            assert resp.json()["code"] == ErrorCode.DATABASE_BUSY.value
            assert calls == []
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()
    finally:
        engine.dispose()


def test_http_reset_revoked_during_lock_wait_fails_closed_401(tmp_path: Path) -> None:
    """Sibling committing session revocation before releasing lock produces uniform 401."""
    db_path = tmp_path / "revoked_during_lock.db"
    engine, factory = _seed_file_db(db_path, timeout_seconds=5.0)
    try:
        admin_token, _, admin_session_id = _issue_user_session(factory, "demo_admin")
        entered_begin = threading.Event()
        done = threading.Event()

        @event.listens_for(engine, "before_cursor_execute")
        def _before(_conn: Any, _c: Any, stmt: str, _p: Any, _ctx: Any, _m: bool) -> None:
            if stmt.strip().upper() == "BEGIN IMMEDIATE":
                entered_begin.set()

        client = _make_client(factory, db_path=db_path)
        blocker = sqlite3.connect(db_path, isolation_level=None, timeout=5.0)
        box: dict[str, Any] = {}
        try:
            blocker.execute("BEGIN IMMEDIATE")
            worker = threading.Thread(
                target=lambda: box.__setitem__(
                    "resp",
                    client.post(
                        "/api/v1/demo/reset",
                        headers={"Authorization": f"Bearer {admin_token}"},
                    ),
                ),
                daemon=True,
            )
            worker.start()
            assert entered_begin.wait(timeout=5.0)
            blocker.execute(
                "UPDATE session SET revoked_at = ? WHERE id = ?",
                (format_utc(BASE_NOW), admin_session_id),
            )
            blocker.execute("COMMIT")
            done.set()
            worker.join(timeout=10.0)
        finally:
            if not done.is_set():
                blocker.execute("ROLLBACK")
            blocker.close()

        resp = box["resp"]
        assert resp.status_code == 401
        assert resp.headers.get("WWW-Authenticate") == "Bearer"
        assert resp.json()["code"] == ErrorCode.UNAUTHENTICATED.value
        assert resp.json()["detail"] == UNAUTHENTICATED_DETAIL
        with factory() as observer:
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
                ).first()
                is None
            )
    finally:
        engine.dispose()


def test_http_reset_downgraded_during_lock_wait_fails_closed_403(tmp_path: Path) -> None:
    """Sibling committing role downgrade to ``doctor`` before releasing lock returns 403."""
    db_path = tmp_path / "downgraded_during_lock.db"
    engine, factory = _seed_file_db(db_path, timeout_seconds=5.0)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        entered_begin = threading.Event()
        done = threading.Event()

        @event.listens_for(engine, "before_cursor_execute")
        def _before(_conn: Any, _c: Any, stmt: str, _p: Any, _ctx: Any, _m: bool) -> None:
            if stmt.strip().upper() == "BEGIN IMMEDIATE":
                entered_begin.set()

        client = _make_client(factory, db_path=db_path)
        blocker = sqlite3.connect(db_path, isolation_level=None, timeout=5.0)
        box: dict[str, Any] = {}
        try:
            blocker.execute("BEGIN IMMEDIATE")
            worker = threading.Thread(
                target=lambda: box.__setitem__(
                    "resp",
                    client.post(
                        "/api/v1/demo/reset",
                        headers={"Authorization": f"Bearer {admin_token}"},
                    ),
                ),
                daemon=True,
            )
            worker.start()
            assert entered_begin.wait(timeout=5.0)
            blocker.execute("UPDATE user SET role = 'doctor' WHERE username = 'demo_admin'")
            blocker.execute("COMMIT")
            done.set()
            worker.join(timeout=10.0)
        finally:
            if not done.is_set():
                blocker.execute("ROLLBACK")
            blocker.close()

        resp = box["resp"]
        assert resp.status_code == 403
        assert resp.json()["code"] == ErrorCode.FORBIDDEN.value
        with factory() as observer:
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
                ).first()
                is None
            )
    finally:
        engine.dispose()


def test_reset_demo_authenticated_rejects_non_callable_clock_without_opening_tx(
    tmp_path: Path,
) -> None:
    """Passing a pre-sampled ``datetime`` instead of a callable fails with 400 E_VALIDATION."""
    db_path = tmp_path / "non_callable_clock.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, _, _ = _issue_user_session(factory, "demo_admin")
        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo_authenticated(
                    session,
                    raw_token=admin_token,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    clock=BASE_NOW,  # type: ignore[arg-type]
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert not session.in_transaction()
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "dropped_table",
    ("workflow_run", "review_evaluation", "verification_issue"),
)
def test_malformed_0008_missing_refusal_table_fails_closed_with_500(
    tmp_path: Path, dropped_table: str
) -> None:
    """A malformed ``0008`` database missing a refusal-inventory table fails closed (500)."""
    db_path = tmp_path / f"malformed_{dropped_table}.db"
    engine, factory = _seed_file_db(db_path)
    try:
        admin_token, admin_principal, admin_session_id = _issue_user_session(factory, "demo_admin")
        raw = sqlite3.connect(db_path)
        try:
            raw.execute("PRAGMA foreign_keys = OFF")
            raw.execute(f'DROP TABLE "{dropped_table}"')
            raw.commit()
        finally:
            raw.close()

        client = _make_client(factory, db_path=db_path)
        resp = client.post(
            "/api/v1/demo/reset",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 500
        assert "Retry-After" not in resp.headers
        payload = resp.json()
        assert payload["code"] == ErrorCode.INTERNAL.value
        assert payload["detail"] == INCOMPLETE_SCHEMA_DETAIL
        assert dropped_table not in payload["detail"]

        with factory() as session:
            with pytest.raises(ApiError) as caught:
                reset_demo(
                    session,
                    principal=admin_principal,
                    demo_mode=True,
                    seed_password=NEXT_SEED_PASSWORD,
                    now=BASE_NOW,
                    request_id=REQUEST_ID,
                )
            assert caught.value.status_code == 500
            assert caught.value.code is ErrorCode.INTERNAL
            assert not session.in_transaction()
            assert session.get(UserSession, admin_session_id) is not None
            assert (
                session.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "demo.reset")
                ).first()
                is None
            )
    finally:
        engine.dispose()
