"""P5-F0 owner-ratified CH-01 foundation, with no workflow execution.

Every test uses migrated disposable SQLite and synthetic rows. These tests
exercise app-DB identity, immutable selections, doctor scope and audit;
they do NOT claim a real VI gate, LLM, DR rule or clinical validity.
"""

from __future__ import annotations

import ast
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, func, inspect, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DatabaseError, IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import format_utc
from app.core.enums import Role
from app.core.errors import ApiError, ErrorCode
from app.core.paths import REPO_ROOT
from app.core.policies import Principal
from app.db.models import (
    AuditEvent,
    Document,
    ExtractedFact,
    FactVerification,
    Observation,
    Patient,
    RunSelectedDocument,
    RunSelectedObservation,
    RunSourceOmission,
    User,
    UserSession,
    VerificationIssue,
    WorkflowRun,
)
from app.db.session import create_db_engine
from app.services.p4_recovery_selection_candidate import CandidateDoctorOmission
from app.services.p5_run_foundation import (
    _F0_MAPPED_CLASSES,
    CLEAN_SESSION_DETAIL,
    _is_sqlite_lock_contention,
    create_run_foundation,
)
from app.services.seed import seed_demo_data

CLOCK = datetime(2026, 11, 14, 12, tzinfo=UTC)
AUTH_CLOCK = CLOCK + timedelta(minutes=10)
AT = "2026-11-04T08:00:00Z"
SEED_PASSWORD = "synthetic-p5-f0-only-seed"
REASON = "selected_separate_recovery_source"


@pytest.fixture()
def db(engine):
    with Session(engine) as session:
        seed_demo_data(session, password=SEED_PASSWORD, now=CLOCK, iterations=1000)
        session.commit()
        yield session


def _patient(db: Session, reference: str = "DEMO-A-001") -> Patient:
    return db.execute(select(Patient).where(Patient.external_ref == reference)).scalar_one()


def _doctor(db: Session, username: str = "demo_doctor", suffix: int = 1) -> Principal:
    user = db.execute(select(User).where(User.username == username)).scalar_one()
    session_id = f"dddddddd-dddd-4ddd-8ddd-{suffix:012d}"
    if db.get(UserSession, session_id) is None:
        db.add(
            UserSession(
                id=session_id,
                user_id=user.id,
                token_sha256=sha256(f"p5-f0-synthetic-{suffix}".encode()).hexdigest(),
                created_at="2026-11-01T00:00:00Z",
                expires_at="2026-12-01T00:00:00Z",
            )
        )
        db.commit()
    return Principal(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=Role(user.role),
        patient_id=user.patient_id,
        session_id=session_id,
    )


def _document(
    db: Session,
    owner: Patient,
    label: str,
    *,
    parent: Document | None = None,
    terminal: bool = False,
) -> Document:
    doc = Document(
        patient_id=owner.id,
        uploaded_by_user_id=owner.assigned_doctor_id,
        original_filename=f"{label}-synthetic.pdf",
        stored_path=f"{label}-dummy.pdf",
        mime_type="application/pdf",
        sha256=sha256(label.encode()).hexdigest(),
        size_bytes=1,
        extraction_status="failed" if terminal else "verified",
        failure_code="measurement_rejected" if terminal else None,
        document_patient_ref=owner.external_ref,
        uploaded_at=AT,
        recovered_from_document_id=parent.id if parent is not None else None,
    )
    db.add(doc)
    db.flush()
    fact = ExtractedFact(
        document_id=doc.id,
        patient_id=owner.id,
        field_name="value",
        raw_text="105",
        normalized_value="105",
        unit="mg/dL",
        page_index=0,
        char_start=0,
        char_end=3,
        verification_status="rejected" if terminal else "verified",
        created_at=AT,
    )
    db.add(fact)
    db.flush()
    db.add(
        FactVerification(
            fact_id=fact.id,
            decision="rejected" if terminal else "verified",
            verified_by_user_id=owner.assigned_doctor_id,
            decided_at=AT,
        )
    )
    if terminal:
        db.add(
            VerificationIssue(
                patient_id=owner.id,
                document_id=doc.id,
                issue_type="VI-002",
                reason_code="fact_unverified",
                fact_ids=f'["{fact.id}"]',
                blocking=1,
                message="Synthetic source rejected.",
                state="open",
                created_at=AT,
            )
        )
    db.commit()
    return doc


def _clean_boundary(db: Session) -> None:
    """Deliberately end a setup read transaction before calling F0.

    The F0 contract (``F0-A``) requires a session with no active transaction so
    the writer lock can be acquired by F0 itself. Loading an expired ORM
    attribute during fixture setup autobegins a read transaction, so the tests
    end it explicitly here instead of leaving a stale read snapshot in front of
    the lock. Nothing is committed and no pending ORM change is discarded: a
    leftover staged write fails loudly rather than being flushed by accident.
    """
    assert not (db.new or db.dirty or db.deleted), "setup left pending ORM changes"
    if db.in_transaction():
        db.rollback()


def _start(
    db: Session,
    patient: Patient,
    doctor: Principal,
    document_ids: tuple[str, ...],
    observation_ids: tuple[str, ...] = (),
    omissions: tuple[CandidateDoctorOmission, ...] = (),
    request_id: str = "f0-start-001",
):
    patient_id = patient.id
    _clean_boundary(db)
    return create_run_foundation(
        db,
        principal=doctor,
        patient_id=patient_id,
        document_ids=document_ids,
        observation_ids=observation_ids,
        omissions=omissions,
        client_request_id=request_id,
        as_of_utc=CLOCK,
        auth_clock=lambda: AUTH_CLOCK,
    )


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model))


def test_run_foundation_stores_real_identity_scoped_manifest_and_audit(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "standalone")
    observation = (
        db.execute(select(Observation).where(Observation.patient_id == owner.id)).scalars().first()
    )
    assert observation is not None

    result = _start(db, owner, doctor, (doc.id,), (observation.id,))
    db.commit()
    assert result.thread_id == result.run_id
    assert result.status == "queued"
    assert result.run_gate_status == "unavailable"
    assert result.run_gate_completed is False
    assert result.runtime_evaluable is False
    assert not result.replayed
    with pytest.raises(FrozenInstanceError):
        result.run_gate_completed = True
    run = db.get(WorkflowRun, result.run_id)
    assert run is not None
    assert run.patient_id == owner.id
    assert run.doctor_id == doctor.user_id
    assert run.mapping_version == "map-1.0.0"
    assert run.policy_version == "demo-policy-1.1.0"
    assert run.as_of_utc == "2026-11-14T12:00:00Z"
    selected_doc = db.execute(select(RunSelectedDocument)).scalar_one()
    selected_obs = db.execute(select(RunSelectedObservation)).scalar_one()
    assert selected_doc.source_sha256 == doc.sha256
    assert selected_obs.observation_id == observation.id
    assert selected_obs.trust_level == observation.trust_level
    assert _count(db, AuditEvent) >= 1
    assert any(
        event.event_type == "workflow.run.started" and event.workflow_run_id == result.run_id
        for event in db.execute(select(AuditEvent)).scalars()
    )


def test_identical_request_replays_same_run_without_duplicate_rows(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "replay")
    first = _start(db, owner, doctor, (doc.id,))
    db.commit()
    second = _start(db, owner, doctor, (doc.id,))
    db.commit()
    assert second.run_id == first.run_id and second.replayed is True
    assert _count(db, WorkflowRun) == 1
    assert _count(db, RunSelectedDocument) == 1
    assert (
        sum(
            event.event_type == "workflow.run.started"
            for event in db.execute(select(AuditEvent)).scalars()
        )
        == 1
    )


def test_recovered_selection_is_durable_but_does_not_resolve_old_vi(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    original = _document(db, owner, "failed-original", terminal=True)
    recovered = _document(db, owner, "separate-recovery", parent=original)
    omission = CandidateDoctorOmission(terminal_document_id=original.id, reason_code=REASON)
    result = _start(db, owner, doctor, (recovered.id,), omissions=(omission,))
    db.commit()
    stored = db.execute(select(RunSourceOmission)).scalar_one()
    assert stored.document_id == original.id
    assert stored.doctor_id == doctor.user_id
    assert stored.workflow_run_id == result.run_id
    assert db.get(VerificationIssue, stored.vi002_issue_id).state == "open"
    assert db.get(Document, original.id).extraction_status == "failed"
    assert result.run_gate_completed is False
    assert result.omission_document_ids == (original.id,)


@pytest.mark.parametrize("selection", ["original", "both", "no_omission"])
def test_terminal_original_and_unapproved_omissions_never_start_run(db: Session, selection: str):
    owner, doctor = _patient(db), _doctor(db)
    original = _document(db, owner, "blocked-original", terminal=True)
    recovered = _document(db, owner, "blocked-recovery", parent=original)
    docs = (
        (original.id,)
        if selection == "original"
        else (original.id, recovered.id)
        if selection == "both"
        else (recovered.id,)
    )
    with pytest.raises(ApiError):
        _start(db, owner, doctor, docs)
    assert _count(db, WorkflowRun) == 0


@pytest.mark.parametrize("username", ["demo_patient_a", "demo_doctor_unassigned", "demo_admin"])
def test_wrong_role_or_assignment_denied_without_writes(db: Session, username: str):
    owner = _patient(db)
    doc = _document(db, owner, f"scope-{username}")
    principal = _doctor(db, username, suffix=2)
    with pytest.raises(ApiError):
        _start(db, owner, principal, (doc.id,))
    assert _count(db, WorkflowRun) == 0


def test_cross_patient_document_denied(db: Session):
    doctor = _doctor(db)
    first, second = _patient(db), _patient(db, "DEMO-B-001")
    foreign = _document(db, second, "foreign")
    with pytest.raises(ApiError):
        _start(db, first, doctor, (foreign.id,))
    assert _count(db, WorkflowRun) == 0


def test_cross_patient_observation_denied(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "obs-scope")
    foreign_obs = (
        db.execute(select(Observation).where(Observation.patient_id != owner.id)).scalars().first()
    )
    assert foreign_obs is not None
    with pytest.raises(ApiError):
        _start(db, owner, doctor, (doc.id,), (foreign_obs.id,))
    assert _count(db, WorkflowRun) == 0


@pytest.mark.parametrize("identifiers", ["duplicate", "oversize", "invalid_request_id"])
def test_invalid_selection_or_request_id_rejected(db: Session, identifiers: str):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, f"invalid-{identifiers}")
    with pytest.raises(ApiError):
        if identifiers == "duplicate":
            _start(db, owner, doctor, (doc.id, doc.id))
        elif identifiers == "oversize":
            _start(db, owner, doctor, (doc.id,), ("x",) * 21)
        else:
            _start(db, owner, doctor, (doc.id,), request_id="bad request id")
    assert _count(db, WorkflowRun) == 0


def test_dirty_session_fails_before_any_database_write(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "dirty")
    # Commit in the helper expires ORM attributes; pin IDs before mutation
    # so the test helper cannot autoflush on attribute access.
    patient_id, document_id = owner.id, doc.id
    # A pending update must be refused by name, not by an incidental
    # read-autobegin refusal, so the setup read transaction is ended first.
    _clean_boundary(db)
    owner.display_name = "Unsaved synthetic value"
    with pytest.raises(ApiError) as caught:
        create_run_foundation(
            db,
            principal=doctor,
            patient_id=patient_id,
            document_ids=(document_id,),
            observation_ids=(),
            omissions=(),
            client_request_id="dirty-f0-case",
            as_of_utc=CLOCK,
            auth_clock=lambda: AUTH_CLOCK,
        )
    # ``F0-A``: neutral 400 E_VALIDATION for the authorized clean-session refusal.
    assert caught.value.status_code == 400
    assert caught.value.code is ErrorCode.VALIDATION
    # ...and the caller's staged change is untouched: no commit, no rollback,
    # no flush, no DB write.
    assert owner in db.dirty
    assert owner.display_name == "Unsaved synthetic value"
    assert "authenticated_clock" not in owner.__dict__
    assert _count(db, WorkflowRun) == 0
    db.rollback()


def test_selected_source_manifest_is_database_immutable(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "immutable")
    _start(db, owner, doctor, (doc.id,))
    db.commit()
    with pytest.raises(DatabaseError):
        db.execute(text("UPDATE run_selected_document SET source_status='failed'"))
    db.rollback()
    with pytest.raises(DatabaseError):
        db.execute(text("DELETE FROM run_selected_document"))
    db.rollback()
    assert _count(db, RunSelectedDocument) == 1


def test_real_foreign_keys_enforced_for_manifest(db: Session):
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "fk")
    _start(db, owner, doctor, (doc.id,))
    db.commit()
    with pytest.raises(IntegrityError):
        db.add(
            RunSelectedDocument(
                workflow_run_id="00000000-0000-4000-8000-000000000000",
                document_id=doc.id,
                source_sha256=doc.sha256,
                source_status="verified",
                created_at=AT,
            )
        )
        db.flush()
    db.rollback()


def test_p5_migration_is_additive_and_reversible_on_empty_schema(alembic_config, sqlite_url):
    command.upgrade(alembic_config, "head")
    from app.db.session import create_db_engine

    engine = create_db_engine(sqlite_url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {
            "workflow_run",
            "run_selected_document",
            "run_selected_observation",
            "run_source_omission",
        } <= tables
        assert any(
            fk["referred_table"] == "workflow_run"
            for fk in inspect(engine).get_foreign_keys("audit_event")
        )
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    finally:
        engine.dispose()

    command.downgrade(alembic_config, "0005_p3_ocr_provenance")
    engine = create_db_engine(sqlite_url)
    try:
        assert "workflow_run" not in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    finally:
        engine.dispose()
    command.upgrade(alembic_config, "head")


# =============================================================================
# P5-F0 preventive fencing — transaction entry, writer lock, clocks, authority
#
# Every case uses the real migrated ``0008`` SQLite fixture from ``conftest``
# (``engine``/``migrated_db``) or an independent file-backed migrated database,
# plus synthetic seed rows only. Concurrency witnesses use deterministic
# synchronization events (``threading.Event``) and instrumented causal
# boundaries, never sleep-based scheduling.
# =============================================================================

#: Earlier than the synthetic session's ``created_at`` (``2026-11-01T00:00:00Z``).
F0_AUTH_CLOCK_EARLY = datetime(2026, 10, 31, 23, 0, 0, tzinfo=UTC)
F0_AUTH_CLOCK_AFTER_EXPIRY = datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
MIGRATED_HEAD = "head"


def _engine_for_url(url: str) -> Engine:
    return create_db_engine(url)


def _seed_file_database(tmp_path: Path, name: str) -> tuple[str, Engine, sessionmaker[Session]]:
    """Create an independent migrated ``0008`` SQLite file with synthetic rows."""
    url = f"sqlite:///{(tmp_path / name).as_posix()}"
    config = Config(str(REPO_ROOT / "backend" / "migrations" / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, MIGRATED_HEAD)
    engine = create_db_engine(url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        seed_demo_data(session, password=SEED_PASSWORD, now=CLOCK, iterations=1000)
        session.commit()
    return url, engine, factory


def _clock_probe(moment: datetime) -> tuple[Callable[[], datetime], list[int]]:
    """Deterministic authentication-clock provider plus its sample counter."""
    samples: list[int] = []

    def _provider() -> datetime:
        samples.append(1)
        return moment

    return _provider, samples


def _api_call(
    db: Session,
    doctor: Principal,
    patient_id: str,
    document_ids: tuple[str, ...],
    *,
    request_id: str,
    auth_clock: Callable[[], datetime] | None = None,
    observation_ids: tuple[str, ...] = (),
    omissions: tuple[CandidateDoctorOmission, ...] = (),
    as_of_utc: datetime = CLOCK,
):
    return create_run_foundation(
        db,
        principal=doctor,
        patient_id=patient_id,
        document_ids=document_ids,
        observation_ids=observation_ids,
        omissions=omissions,
        client_request_id=request_id,
        as_of_utc=as_of_utc,
        auth_clock=auth_clock or (lambda: AUTH_CLOCK),
    )


def _f0_state(db: Session) -> tuple[int, int, int, int, int]:
    return (
        _count(db, WorkflowRun),
        _count(db, RunSelectedDocument),
        _count(db, RunSelectedObservation),
        _count(db, RunSourceOmission),
        db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == "workflow.run.started")
        ),
    )


def test_f0_refuses_preexisting_read_transaction_without_touching_it(db: Session):
    """F0-A / witness 11: a read-autobegin transaction is refused untouched."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "read-tx")
    patient_id, document_id = owner.id, doc.id
    # A plain SELECT autobegins a SQLAlchemy transaction (the historical shape:
    # ORM reads completed, no DBAPI transaction open, no writer lock).
    db.execute(select(Document.id).limit(1)).scalar_one()
    assert db.in_transaction()
    before = _f0_state(db)
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id="f0-read-tx")
    assert caught.value.status_code == 400
    assert caught.value.code is ErrorCode.VALIDATION
    assert caught.value.detail == CLEAN_SESSION_DETAIL
    # The caller-owned transaction is still open and unmodified: F0 refused
    # without committing, rolling back or flushing anything.
    assert db.in_transaction()
    assert not (db.new or db.dirty or db.deleted)
    assert _f0_state(db) == before
    db.rollback()


def test_f0_refuses_pending_writes_and_keeps_caller_state_intact(db: Session):
    """F0-A / witness 12: pending insert, update and delete are refused as-is."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "pending")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)

    # pending UPDATE
    owner.display_name = "Unsaved synthetic pending update"
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id="f0-pending-update")
    assert caught.value.status_code == 400 and caught.value.code is ErrorCode.VALIDATION
    assert owner in db.dirty and owner.display_name == "Unsaved synthetic pending update"
    db.rollback()

    # pending INSERT
    _clean_boundary(db)
    extra = _document(db, owner, "pending-insert")  # commits its own rows
    ghost = Document(
        patient_id=owner.id,
        uploaded_by_user_id=owner.assigned_doctor_id,
        original_filename="ghost-synthetic.pdf",
        stored_path="ghost-dummy.pdf",
        mime_type="application/pdf",
        sha256=sha256(b"ghost-synthetic").hexdigest(),
        size_bytes=1,
        extraction_status="verified",
        document_patient_ref=owner.external_ref,
        uploaded_at=AT,
    )
    # Pin every primitive *before* staging the pending row: this fixture session
    # autoflushes, so loading an expired attribute afterwards would flush the
    # staged insert and destroy the very state under test.
    extra_id = extra.id
    ghost_label = ghost.original_filename
    db.add(ghost)
    assert ghost in db.new
    with pytest.raises(ApiError) as caught_insert:
        _api_call(db, doctor, patient_id, (extra_id,), request_id="f0-pending-insert")
    assert caught_insert.value.status_code == 400
    # No flush happened: the staged row is still pending (never sent to SQLite).
    assert ghost in db.new
    db.rollback()
    persisted = {row.original_filename for row in db.execute(select(Document)).scalars()}
    assert ghost_label not in persisted

    # pending DELETE
    _clean_boundary(db)
    doomed = db.get(Document, extra.id)
    assert doomed is not None
    db.delete(doomed)
    assert doomed in db.deleted
    with pytest.raises(ApiError) as caught_delete:
        _api_call(db, doctor, patient_id, (extra.id,), request_id="f0-pending-delete")
    assert caught_delete.value.status_code == 400
    assert doomed in db.deleted
    db.rollback()
    assert _f0_state(db)[0] == 0


def test_f0_samples_auth_clock_once_after_writer_lock_and_before_authority(
    db: Session, engine: Engine
):
    """F0-B / F0-C / witness 9: clock sampled once, strictly after ``BEGIN IMMEDIATE``."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "clock-order")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    order: list[str] = []

    provider, samples = _clock_probe(AUTH_CLOCK)

    def _provider() -> datetime:
        order.append("clock")
        return provider()

    @event.listens_for(engine, "after_cursor_execute")
    def _watch(conn, _cursor, statement, _params, _ctx, _many) -> None:
        if statement.lstrip().upper().startswith("BEGIN IMMEDIATE"):
            # A real writer lock exists at this point: the DBAPI transaction is
            # open even though the pysqlite driver is in implicit mode.
            assert conn.connection.dbapi_connection.in_transaction is True
            order.append("lock")

    try:
        receipt = _api_call(
            db, doctor, patient_id, (document_id,), request_id="f0-clock", auth_clock=_provider
        )
    finally:
        event.remove(engine, "after_cursor_execute", _watch)
    db.commit()

    assert len(samples) == 1, "the authentication clock must be sampled exactly once"
    assert order[0] == "lock", f"writer lock must precede the clock sample: {order}"
    assert order[1] == "clock"
    assert receipt.run_id
    # The historical evaluation clock is what was persisted, not the auth clock.
    run = db.get(WorkflowRun, receipt.run_id)
    assert run is not None and run.as_of_utc == "2026-11-14T12:00:00Z"


def _supported_engine(url: str) -> Engine:
    """Independent engine in the narrow supported F0 ownership configuration.

    Mirrors ``app.db.session.create_db_engine`` (``check_same_thread=False``,
    SQLite foreign keys enabled) but additionally disables pool ``reset on
    return``. That keeps the driver transaction open past ``Session.close()``,
    so a test can prove *nobody* — F0, the Session, or the pool — ended a
    caller-owned transaction. Production keeps the repository default; only the
    proof of non-interference needs this setting.
    """
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        pool_reset_on_return=False,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    return engine


def _supported_factory(tmp_path: Path, name: str) -> tuple[Engine, sessionmaker[Session]]:
    """Migrated ``0008`` file database on a :func:`_supported_engine`."""
    url = f"sqlite:///{(tmp_path / name).as_posix()}"
    config = Config(str(REPO_ROOT / "backend" / "migrations" / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, MIGRATED_HEAD)
    engine = _supported_engine(url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        seed_demo_data(session, password=SEED_PASSWORD, now=CLOCK, iterations=1000)
        session.commit()
    return engine, factory


def _migrated_factory(tmp_path: Path, name: str) -> tuple[Engine, sessionmaker[Session]]:
    """Independent migrated ``0008`` SQLite file seeded with synthetic rows."""
    url = f"sqlite:///{(tmp_path / name).as_posix()}"
    config = Config(str(REPO_ROOT / "backend" / "migrations" / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, MIGRATED_HEAD)
    engine = create_db_engine(url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        seed_demo_data(session, password=SEED_PASSWORD, now=CLOCK, iterations=1000)
        session.commit()
    return engine, factory


def _doctor_in(session: Session, username: str = "demo_doctor") -> Principal:
    return _doctor(session, username)


def _selection_in(session: Session, label: str) -> tuple[str, str, tuple[str, ...]]:
    """Create one verified synthetic document and return ids for F0."""
    owner = session.execute(
        select(Patient).where(Patient.external_ref == "DEMO-A-001")
    ).scalar_one()
    document = _document(session, owner, label)
    observations = tuple(
        session.execute(select(Observation.id).where(Observation.patient_id == owner.id))
        .scalars()
        .all()
    )
    return owner.id, document.id, observations


def test_f0_lock_contention_returns_503_without_sampling_the_clock(tmp_path: Path):
    """F0-F / witness 10: verified contention only, and the clock is never sampled."""
    engine, factory = _migrated_factory(tmp_path, "f0_busy.db")
    holder = create_db_engine(f"sqlite:///{(tmp_path / 'f0_busy.db').as_posix()}")
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "busy")
        provider, samples = _clock_probe(AUTH_CLOCK)
        with holder.connect() as lock_connection:
            lock_connection.exec_driver_sql("BEGIN IMMEDIATE")
            with factory() as session, pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id="f0-busy",
                    observation_ids=observations,
                    auth_clock=provider,
                )
        assert caught.value.status_code == 503
        assert caught.value.code is ErrorCode.DATABASE_BUSY
        assert caught.value.headers == {"Retry-After": "1"}
        assert samples == [], "lock acquisition failure must not sample the clock"
        # The refused call left no partial state and no held lock.
        with factory() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        holder.dispose()
        engine.dispose()


def test_f0_non_contention_operational_errors_are_not_masked(tmp_path: Path):
    """F0-F / witness 17: schema/readonly failures propagate, only BUSY is 503."""
    engine, factory = _migrated_factory(tmp_path, "f0_schema.db")
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "schema")
        with factory() as session:
            session.execute(text("DROP TABLE run_selected_observation"))
            session.commit()
        with factory() as session, pytest.raises(OperationalError) as caught:
            _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="f0-schema",
                observation_ids=observations,
            )
        # A missing table is never reported as database contention.
        assert _is_sqlite_lock_contention(caught.value) is False
        assert not isinstance(caught.value, ApiError)
    finally:
        engine.dispose()


def test_f0_clean_entry_rejects_unsupported_connection_ownership(db: Session):
    """F0-A: an arrangement that cannot hold the writer lock is refused neutrally."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "ownership")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    with db.connection().begin_nested(), pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id="f0-nested")
    assert caught.value.status_code == 400
    assert caught.value.code is ErrorCode.VALIDATION
    db.rollback()
    assert _f0_state(db)[0] == 0


@pytest.mark.parametrize(
    "auth_clock",
    [
        pytest.param(lambda: "2026-11-14T12:10:00Z", id="not-a-datetime"),
        pytest.param(lambda: datetime(2026, 11, 14, 12, 10), id="naive"),
        pytest.param(lambda: None, id="none"),
    ],
)
def test_f0_rejects_invalid_auth_clock_without_partial_persistence(
    db: Session, auth_clock: Callable[[], object]
):
    """F0-C: invalid/naive clock values never persist anything."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "bad-clock")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(
            db, doctor, patient_id, (document_id,), request_id="f0-bad-clock", auth_clock=auth_clock
        )
    assert caught.value.status_code == 400
    assert caught.value.code is ErrorCode.VALIDATION
    assert _f0_state(db) == (0, 0, 0, 0, 0)


def test_f0_rejects_non_callable_auth_clock(db: Session):
    """F0-C: a non-callable provider is a neutral validation error."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "non-callable")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(
            db,
            doctor,
            patient_id,
            (document_id,),
            request_id="f0-non-callable",
            auth_clock=AUTH_CLOCK,
        )
    assert caught.value.status_code == 400
    assert caught.value.code is ErrorCode.VALIDATION


@pytest.mark.parametrize("mode", ["session_revoked", "user_disabled", "role_downgraded"])
def test_f0_live_authority_refusals_write_nothing(db: Session, mode: str):
    """F0-D / witness 6: revocation, deactivation and downgrade are refused live."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "authority")
    patient_id, document_id = owner.id, doc.id
    stored_user = db.get(User, doctor.user_id)
    stored_session = db.get(UserSession, doctor.session_id)
    assert stored_user is not None and stored_session is not None
    before = _f0_state(db)
    if mode == "session_revoked":
        db.execute(
            text("UPDATE session SET revoked_at = :ts WHERE id = :sid"),
            {"ts": "2026-11-14T11:00:00Z", "sid": doctor.session_id},
        )
        db.commit()
    elif mode == "user_disabled":
        stored_user.is_active = 0
        db.commit()
    else:
        # A doctor row cannot hold a patient scope, so the downgrade stays
        # CHECK-satisfiable by moving to ``demo_admin`` instead of ``patient``.
        db.execute(
            text("UPDATE user SET role = :role WHERE id = :uid"),
            {"role": Role.DEMO_ADMIN.value, "uid": doctor.user_id},
        )
        db.commit()
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id=f"f0-{mode}")
    expected = 403
    assert caught.value.status_code == expected
    assert _f0_state(db) == before


def test_f0_patient_reassignment_and_invalid_source_are_refused(db: Session):
    """F0-D / witness 7: reassignment and invalid source selection are refused."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "reassign")
    patient_id, document_id = owner.id, doc.id
    other_doctor = db.execute(
        select(User)
        .where(User.username == "demo_doctor_unassigned")
        .execution_options(populate_existing=True)
    ).scalar_one()
    assert other_doctor.id != patient_id
    db.execute(
        text("UPDATE patient SET assigned_doctor_id = :did WHERE id = :pid"),
        {"did": other_doctor.id, "pid": patient_id},
    )
    db.commit()
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id="f0-reassigned")
    assert caught.value.status_code in {403, 404}
    assert _f0_state(db)[0] == 0


def test_f0_rejects_non_synthetic_patient(db: Session):
    """F0-D: a non-synthetic patient is refused under the lock."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "non-synthetic")
    patient_id, document_id = owner.id, doc.id
    db.connection().exec_driver_sql("PRAGMA ignore_check_constraints = ON")
    db.execute(
        text("UPDATE patient SET data_source = 'clinical_export' WHERE id = :pid"),
        {"pid": patient_id},
    )
    db.commit()
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id="f0-non-synthetic")
    assert caught.value.status_code == 403
    assert _f0_state(db)[0] == 0


@pytest.mark.parametrize(
    ("auth_clock_value", "expected_status"),
    [
        pytest.param(F0_AUTH_CLOCK_EARLY, 403, id="before-session-created"),
        pytest.param(F0_AUTH_CLOCK_AFTER_EXPIRY, 403, id="at-session-expiry"),
    ],
)
def test_f0_authentication_clock_bounds_the_session_window(
    db: Session, auth_clock_value: datetime, expected_status: int
):
    """F0-D / witness 5+8: only the live authentication clock gates the session."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "window")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(
            db,
            doctor,
            patient_id,
            (document_id,),
            request_id="f0-window",
            auth_clock=lambda: auth_clock_value,
        )
    assert caught.value.status_code == expected_status
    assert _f0_state(db) == (0, 0, 0, 0, 0)


def test_f0_historical_clock_cannot_extend_session_validity(db: Session):
    """F0-D / witness 8: a valid-looking historical ``as_of_utc`` authenticates nothing."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "historical")
    patient_id, document_id = owner.id, doc.id
    stored_session = db.get(UserSession, doctor.session_id)
    assert stored_session is not None
    stored_session.expires_at = "2026-11-14T11:00:00Z"
    db.commit()
    _clean_boundary(db)
    assert not db.in_transaction()
    # as_of_utc is *inside* the window; the sampled auth clock is not.
    with pytest.raises(ApiError) as caught:
        _api_call(
            db, doctor, patient_id, (document_id,), request_id="f0-historical", as_of_utc=CLOCK
        )
    assert caught.value.status_code == 403
    assert _f0_state(db) == (0, 0, 0, 0, 0)


def test_f0_stale_identity_map_authority_is_not_accepted(db: Session):
    """F0-D / witness 16: a cached ORM instance cannot satisfy live authority."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "stale-identity")
    patient_id, document_id = owner.id, doc.id
    # Warm the identity map with a live session, then revoke it out-of-band.
    assert db.get(UserSession, doctor.session_id) is not None
    db.execute(
        text("UPDATE session SET revoked_at = :ts WHERE id = :sid"),
        {"ts": "2026-11-14T11:00:00Z", "sid": doctor.session_id},
    )
    db.commit()
    # Re-loading the row must reflect the revocation, not the cached instance
    # (the atomic object that was already in the identity map).
    assert db.get(UserSession, doctor.session_id).revoked_at is not None
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (document_id,), request_id="f0-stale")
    assert caught.value.status_code == 403
    assert _f0_state(db)[0] == 0


def test_f0_replay_conflict_and_invalid_input_keep_existing_semantics(db: Session):
    """F0-E / witness 13: replay, conflict and invalid-input behaviour is unchanged."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "replay-conflict")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    first = _api_call(db, doctor, patient_id, (document_id,), request_id="f0-replay")
    db.commit()
    _clean_boundary(db)
    second = _api_call(db, doctor, patient_id, (document_id,), request_id="f0-replay")
    db.commit()
    assert second.run_id == first.run_id and second.replayed is True
    assert _f0_state(db)[0] == 1

    # Same request key, different historical evaluation clock -> 409 conflict.
    _clean_boundary(db)
    with pytest.raises(ApiError) as conflict:
        _api_call(
            db,
            doctor,
            patient_id,
            (document_id,),
            request_id="f0-replay",
            as_of_utc=CLOCK + timedelta(days=1),
        )
    assert conflict.value.status_code == 409
    assert conflict.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
    assert _f0_state(db)[0] == 1

    # Invalid input is rejected before any lock or write.
    _clean_boundary(db)
    with pytest.raises(ApiError) as invalid:
        _api_call(db, doctor, patient_id, (document_id, document_id), request_id="f0-invalid")
    assert invalid.value.status_code == 400
    assert invalid.value.code is ErrorCode.VALIDATION


def test_f0_successful_return_leaves_commit_and_rollback_to_the_caller(db: Session):
    """F0-E / witness 14: success is uncommitted; caller commit and rollback both work."""
    owner, doctor = _patient(db), _doctor(db)
    doc = _document(db, owner, "ownership-boundary")
    patient_id, document_id = owner.id, doc.id
    _clean_boundary(db)
    receipt = _api_call(db, doctor, patient_id, (document_id,), request_id="f0-caller-rollback")
    # F0 never commits: the run exists only inside the caller's transaction.
    assert db.in_transaction()
    assert db.get(WorkflowRun, receipt.run_id) is not None
    db.rollback()
    assert _f0_state(db) == (0, 0, 0, 0, 0)

    _clean_boundary(db)
    kept = _api_call(db, doctor, patient_id, (document_id,), request_id="f0-caller-commit")
    db.commit()
    _clean_boundary(db)
    assert db.get(WorkflowRun, kept.run_id) is not None
    assert _f0_state(db)[0] == 1


def test_f0_hold_writer_lock_blocks_competing_writer_until_caller_commits(tmp_path: Path):
    """F0-B / witness 2: the held writer lock is a real cross-connection fence."""
    engine, factory = _migrated_factory(tmp_path, "f0_hold.db")
    competitor = create_engine(
        f"sqlite:///{(tmp_path / 'f0_hold.db').as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 0.05},
        future=True,
    )
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "hold")
        with factory() as f0_session:
            receipt = _api_call(
                f0_session,
                doctor,
                patient_id,
                (document_id,),
                request_id="f0-hold",
                observation_ids=observations,
            )
            assert receipt.run_id
            # While F0's caller still owns the transaction, a competing writer
            # on an independent connection cannot acquire the lock.
            with competitor.connect() as other, pytest.raises(OperationalError) as caught:
                other.exec_driver_sql(
                    "INSERT INTO audit_event (id, event_type, actor_type, actor_id, "
                    "outcome, created_at) VALUES ('x', 'y', 'user', NULL, 'OK', 't')"
                )
            assert _is_sqlite_lock_contention(caught.value) is True
            f0_session.commit()
        with factory() as observer:
            assert len(observer.execute(select(WorkflowRun)).scalars().all()) == 1
    finally:
        competitor.dispose()
        engine.dispose()


def test_f0_mid_persistence_failure_leaves_no_partial_state(db: Session, engine: Engine):
    """F0-E / witness 15: an unexpected mid-persist failure rolls back F0 only."""
    owner, doctor = _patient(db), _doctor(db)
    original = _document(db, owner, "partial-original", terminal=True)
    recovered = _document(db, owner, "partial-recovered", parent=original)
    patient_id, document_id = owner.id, recovered.id
    omission = CandidateDoctorOmission(terminal_document_id=original.id, reason_code=REASON)
    _clean_boundary(db)

    def _explode(_conn, _cursor, statement, _params, _ctx, _many) -> None:
        if statement.lstrip().upper().startswith("INSERT INTO RUN_SOURCE_OMISSION"):
            raise RuntimeError("injected mid-persistence failure")

    event.listen(engine, "before_cursor_execute", _explode)
    try:
        with pytest.raises(RuntimeError):
            _api_call(
                db,
                doctor,
                patient_id,
                (document_id,),
                request_id="f0-partial",
                omissions=(omission,),
            )
    finally:
        event.remove(engine, "before_cursor_execute", _explode)

    # F0 rolled back its own transaction: no run, manifest, omission or audit.
    assert _f0_state(db) == (0, 0, 0, 0, 0)
    db.rollback()
    stored = db.execute(
        select(VerificationIssue).where(VerificationIssue.document_id == original.id)
    ).scalar_one()
    assert stored.state == "open"


def test_f0_session_expiry_during_writer_lock_acquisition_fails_closed(tmp_path: Path):
    """Witness 5: a session expiring while F0 waits at the lock boundary is refused.

    F0 is paused at the causal boundary *in front of* ``BEGIN IMMEDIATE`` — the
    instant where the historical implementation would have already accepted the
    stale session. An independent connection shortens the stored session window
    past the sampled authentication instant, so F0 must fail closed with no run.
    """
    db_path = tmp_path / "f0_expiry_lock.db"
    engine, factory = _migrated_factory(tmp_path, "f0_expiry_lock.db")
    at_lock = threading.Event()
    expiry_committed = threading.Event()
    state: dict[str, Any] = {"paused": False}

    @event.listens_for(engine, "before_cursor_execute")
    def _pause_before_lock(_conn, _cursor, statement, _params, _ctx, _many) -> None:
        if statement.lstrip().upper().startswith("BEGIN IMMEDIATE") and not state["paused"]:
            state["paused"] = True
            at_lock.set()
            assert expiry_committed.wait(timeout=10.0), "expiry update timed out"

    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "expiry-lock")
        result: dict[str, Any] = {}

        def _worker() -> None:
            try:
                with factory() as session:
                    receipt = _api_call(
                        session,
                        doctor,
                        patient_id,
                        (document_id,),
                        request_id="f0-expiry-lock",
                        observation_ids=observations,
                    )
                    session.commit()
                    result["run_id"] = receipt.run_id
            except BaseException as exc:  # pragma: no cover - thread error capture
                result["error"] = exc
                at_lock.set()

        worker = threading.Thread(target=_worker, daemon=True)
        worker.start()
        assert at_lock.wait(timeout=10.0), "F0 never reached the writer lock"
        # The session window is shortened past the sampled authentication
        # instant while F0 is still waiting: the stored row, not a cached
        # instance, must decide the outcome.
        raw = sqlite3.connect(db_path)
        try:
            raw.execute(
                "UPDATE session SET expires_at = ? WHERE id = ?",
                (format_utc(CLOCK), doctor.session_id),
            )
            raw.commit()
        finally:
            raw.close()
        expiry_committed.set()
        worker.join(timeout=10.0)
        assert not worker.is_alive()
        assert isinstance(result.get("error"), ApiError), result
        assert result["error"].status_code == 403
        assert "run_id" not in result
        with factory() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.event_type == "workflow.run.started")
                )
                .scalars()
                .all()
                == []
            )
    finally:
        engine.dispose()


def test_f0_unselected_or_foreign_source_is_refused_without_writes(db: Session):
    """Witness 7 (source half): a source outside the patient's scope is refused."""
    owner, doctor = _patient(db), _doctor(db)
    other = _patient(db, "DEMO-B-001")
    foreign = _document(db, other, "foreign-source")
    patient_id, foreign_id = owner.id, foreign.id
    _clean_boundary(db)
    with pytest.raises(ApiError) as caught:
        _api_call(db, doctor, patient_id, (foreign_id,), request_id="f0-foreign-source")
    assert caught.value.status_code in {403, 404, 409}
    assert _f0_state(db) == (0, 0, 0, 0, 0)


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
def test_f0_fencing_and_clean_entry_hold_in_each_journal_mode(tmp_path: Path, journal_mode: str):
    """Witness 2 + 17 in both rollback-journal and WAL modes where supported."""
    db_path = tmp_path / f"f0_{journal_mode.lower()}.db"
    engine, factory = _migrated_factory(tmp_path, db_path.name)
    try:
        raw = sqlite3.connect(db_path)
        try:
            active = raw.execute(f"PRAGMA journal_mode = {journal_mode}").fetchone()[0]
            assert active.upper() == journal_mode
        finally:
            raw.close()

        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, journal_mode.lower())

        with factory() as session:
            # A read transaction is still refused in this journal mode.
            session.execute(select(WorkflowRun.id).limit(1)).scalar_one_or_none()
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id=f"f0-{journal_mode}-clean",
                    observation_ids=observations,
                )
            assert caught.value.status_code == 400
            session.rollback()

        with factory() as session:
            receipt = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id=f"f0-{journal_mode}-run",
                observation_ids=observations,
            )
            assert receipt.run_id
            # The writer lock taken by F0 is a real cross-connection fence.
            competitor = create_engine(
                f"sqlite:///{db_path.as_posix()}",
                connect_args={"check_same_thread": False, "timeout": 0.05},
                future=True,
            )
            try:
                with competitor.connect() as other, pytest.raises(OperationalError) as busy:
                    other.exec_driver_sql(
                        "INSERT INTO audit_event (id, event_type, actor_type, actor_id, "
                        "outcome, created_at) VALUES ('x', 'y', 'user', NULL, 'OK', 't')"
                    )
                assert _is_sqlite_lock_contention(busy.value) is True
            finally:
                competitor.dispose()
            session.commit()
        with factory() as observer:
            assert len(observer.execute(select(WorkflowRun)).scalars().all()) == 1
    finally:
        engine.dispose()


# =============================================================================
# P5-F0 R1 — F01 external transaction ownership and F02 supported configuration
#
# The arrangement under test: a *caller-owned* ``Connection`` that already holds
# an open SQLite transaction with an uncommitted sentinel write, wrapped in a
# fresh ``Session``. Such a Session reports ``in_transaction() == False`` even
# though the connection is mid-transaction, and the first ``db.connection()``
# used to join it — after which F0's failure ``db.rollback()`` destroyed the
# caller's work. Every case below asserts the caller's transaction, sentinel,
# write lock and clock are untouched by the refusal.
# =============================================================================

#: SQLAlchemy's documented external-connection join policies. ``None`` keeps the
#: default (``conditional_savepoint``).
JOIN_MODES: tuple[str | None, ...] = (None, "rollback_only", "control_fully", "create_savepoint")


def _external_transaction_case(
    tmp_path: Path, name: str, join_mode: str | None
) -> tuple[Engine, Connection, Session, Principal, str, str, list[int]]:
    """Caller-owned connection + live transaction + sentinel + fresh Session.

    Every id is resolved through a throwaway session *before* the caller opens
    its transaction, so the test's own observation reads can never contend with
    the caller's write lock.
    """
    engine, factory = _supported_factory(tmp_path, name)
    with factory() as setup:
        doctor = _doctor_in(setup)
        patient_id, document_id, _observations = _selection_in(setup, f"sentinel-{name}")
    external = engine.connect()
    # A real driver transaction holding an uncommitted caller write.
    external.exec_driver_sql("BEGIN IMMEDIATE")
    external.exec_driver_sql(
        "INSERT INTO audit_event (id, event_type, actor_type, outcome, idempotency_key, "
        "created_at) VALUES ('caller-sentinel-0001', 'caller.sentinel', 'user', 'ok', "
        "'caller-sentinel-key-0001', '2026-11-14T12:00:00Z')"
    )
    samples: list[int] = []

    def _provider() -> datetime:
        samples.append(1)
        return AUTH_CLOCK

    kwargs = {} if join_mode is None else {"join_transaction_mode": join_mode}
    session = Session(bind=external, autoflush=False, expire_on_commit=False, **kwargs)
    return engine, external, session, doctor, patient_id, document_id, samples


def _sentinel_count(target: Connection | Session) -> int:
    """Count the caller's sentinel row on ``target`` (Connection or Session)."""
    sql = "SELECT COUNT(*) FROM audit_event WHERE id = 'caller-sentinel-0001'"
    if isinstance(target, Session):
        return target.execute(text(sql)).scalar_one()
    return target.exec_driver_sql(sql).scalar_one()


@pytest.mark.parametrize("join_mode", JOIN_MODES, ids=[str(m) for m in JOIN_MODES])
def test_f0_rejects_external_connection_ownership_without_touching_caller(
    tmp_path: Path, join_mode: str | None
):
    """F01: an externally owned transaction is refused, never joined or rolled back.

    Before the R1 ownership gate this exact arrangement let F0 adopt the
    external transaction and roll it back on refusal: the caller's uncommitted
    sentinel row was destroyed and the caller's write lock released.
    """
    db_file = tmp_path / f"f01_{join_mode or 'default'}.db"
    engine, external, session, doctor, patient_id, document_id, samples = (
        _external_transaction_case(tmp_path, db_file.name, join_mode)
    )
    try:
        with factory_observer(engine) as observer:
            # The caller's transaction is genuinely open: nobody else sees it.
            assert _sentinel_count(observer) == 0

        with pytest.raises(ApiError) as caught:
            _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id=f"f01-{join_mode or 'default'}",
                auth_clock=_pad_samples(samples),
            )
        assert caught.value.status_code == 400
        assert caught.value.code is ErrorCode.VALIDATION
        assert caught.value.detail == CLEAN_SESSION_DETAIL

        # 1. Not joined: the Session still owns no transaction of its own.
        assert session.in_transaction() is False
        # 2. Not committed, 3. not rolled back, 4. lock not released.
        assert external.connection.dbapi_connection.in_transaction is True
        assert _sentinel_count(external) == 1
        # 5. No flush of caller state, 6. no change to the sentinel.
        assert not (session.new or session.dirty or session.deleted)
        # 7. The authentication clock was never sampled.
        assert samples == []
        # The caller's write lock is still held: a competing writer must fail.
        competitor = create_engine(
            f"sqlite:///{db_file.as_posix()}",
            connect_args={"check_same_thread": False, "timeout": 0.05},
            future=True,
        )
        try:
            with competitor.connect() as other, pytest.raises(OperationalError) as busy:
                other.exec_driver_sql(
                    "INSERT INTO audit_event (id, event_type, actor_type, outcome, "
                    "idempotency_key, created_at) VALUES ('competitor', 'x', 'user', 'OK', "
                    "'competitor-key', 't')"
                )
            assert _is_sqlite_lock_contention(busy.value) is True
        finally:
            competitor.dispose()

        # The caller may still do exactly what it wanted with its own work.
        external.commit()
        with factory_observer(engine) as observer:
            assert _sentinel_count(observer) == 1
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        session.close()
        external.close()
        engine.dispose()


def _pad_samples(samples: list[int]) -> Callable[[], datetime]:
    def _provider() -> datetime:
        samples.append(1)
        return AUTH_CLOCK

    return _provider


def factory_observer(engine: Engine) -> Session:
    """Plain observer session on ``engine`` (never used to call F0)."""
    return Session(engine, autoflush=False, expire_on_commit=False)


def test_f0_supported_engine_keeps_caller_commit_rollback_and_f0_failure_rollback(
    tmp_path: Path,
):
    """F02: the narrow supported configuration still delivers all four guarantees."""
    engine, factory = _supported_factory(tmp_path, "f02_supported.db")
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "f02")

        # (a) caller-owned commit
        with factory() as session:
            receipt = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="f02-commit",
                observation_ids=observations,
            )
            assert session.in_transaction()
            session.commit()
        with factory() as observer:
            assert observer.get(WorkflowRun, receipt.run_id) is not None

        # (b) caller-owned rollback of F0's uncommitted work
        with factory() as session:
            rolled = _api_call(
                session, doctor, patient_id, (document_id,), request_id="f02-rollback"
            )
            assert rolled.run_id
            session.rollback()
        with factory() as observer:
            assert observer.get(WorkflowRun, rolled.run_id) is None

        # (c) exact idempotent replay of the committed run
        with factory() as session:
            _clean_boundary(session)
            replay = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="f02-commit",
                observation_ids=observations,
            )
            session.commit()
        assert replay.run_id == receipt.run_id and replay.replayed is True

        # (d) F0-owned rollback on a pre-lock rejection: nothing is written and
        # the earlier committed run is untouched.
        with factory() as session:
            _clean_boundary(session)
            with pytest.raises(ApiError):
                _caller_with_invalid_request(session, doctor, patient_id, document_id)
            assert session.get(WorkflowRun, rolled.run_id) is None
    finally:
        engine.dispose()


def _caller_with_invalid_request(
    session: Session, doctor: Principal, patient_id: str, document_id: str
) -> None:
    """Fail during **pre-lock** request validation (duplicate client ids).

    R2 correction: R1's docstring claimed this failing "after the writer lock is
    held". That was wrong. ``_canonical_ids`` rejects duplicate ids before
    ``BEGIN IMMEDIATE``, so this helper proves only that a *pre-lock* refusal
    leaves the supported configuration intact and writes nothing. Coverage of a
    genuine post-lock refusal and a genuine post-manifest failure lives in
    ``test_f0_post_lock_refusal_rolls_back_only_its_own_transaction`` and
    ``test_f0_mid_persistence_failure_after_lock_leaves_no_partial_state``.
    """
    _api_call(session, doctor, patient_id, (document_id, document_id), request_id="f02-bad")


def _migrated_url(tmp_path: Path, name: str) -> str:
    """A migrated ``0008`` database seeded with the demo fixtures at ``url``."""
    url = f"sqlite:///{(tmp_path / name).as_posix()}"
    config = Config(str(REPO_ROOT / "backend" / "migrations" / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, MIGRATED_HEAD)
    seed_engine = _supported_engine(url)
    try:
        with sessionmaker(bind=seed_engine, autoflush=False, expire_on_commit=False)() as seed:
            seed_demo_data(seed, password=SEED_PASSWORD, now=CLOCK, iterations=1000)
            doctor = _doctor_in(seed)
            patient_id, document_id, observations = _selection_in(seed, "f02")
            seed.commit()
            return (
                url,
                doctor,
                str(patient_id),
                str(document_id),
                tuple(observations),
            )
    finally:
        seed_engine.dispose()


DRIVER_MODES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("isolation-level-none", {"isolation_level": None}),
    ("isolation-autocommit", {"isolation_level": "AUTOCOMMIT"}),
    ("isolation-serializable", {"isolation_level": "SERIALIZABLE"}),
)


@pytest.mark.parametrize(("label", "kwargs"), DRIVER_MODES, ids=[m[0] for m in DRIVER_MODES])
def test_f0_supported_driver_modes_keep_caller_commit_and_rollback(
    tmp_path: Path, label: str, kwargs: dict[str, Any]
):
    """F02: every *measured* supported driver mode keeps caller + F0 ownership.

    The review asked for the whole F0 path to be proven on one connection under
    the driver configurations in use, rather than assuming the initial DBAPI
    check generalises. Each mode therefore runs the full contract: the caller
    commits F0's run, the caller can instead roll it back, the replay is exactly
    idempotent, and a failing F0 call leaves nothing behind.
    """
    url, doctor, patient_id, document_id, observations = _migrated_url(tmp_path, f"f02_{label}.db")
    engine = create_engine(url, connect_args={"check_same_thread": False}, future=True, **kwargs)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with factory() as session:
            receipt = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id=f"f02-commit-{label}",
                observation_ids=observations,
            )
            assert session.in_transaction()
            session.commit()
        with factory() as observer:
            assert observer.get(WorkflowRun, receipt.run_id) is not None

        with factory() as session:
            rolled = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id=f"f02-rollback-{label}",
                observation_ids=observations,
            )
            session.rollback()
        with factory() as observer:
            assert observer.get(WorkflowRun, rolled.run_id) is None

        with factory() as session:
            _clean_boundary(session)
            replay = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id=f"f02-commit-{label}",
                observation_ids=observations,
            )
            session.commit()
        assert (replay.run_id, replay.replayed) == (receipt.run_id, True)

        # A pre-lock rejection (duplicate ids) is refused on the same connection
        # and only F0's own state unwinds: the committed run is untouched. The
        # *post-lock* rollback witness is a separate R2 case.
        with factory() as session:
            _clean_boundary(session)
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id, document_id),
                    request_id=f"f02-bad-{label}",
                    observation_ids=observations,
                )
            assert caught.value.status_code == 400
        with factory() as observer:
            assert observer.get(WorkflowRun, receipt.run_id) is not None
            assert observer.get(WorkflowRun, rolled.run_id) is None
    finally:
        engine.dispose()


def test_f0_rejects_pool_configured_to_commit_on_return(tmp_path: Path):
    """F02: ``pool_reset_on_return='commit'`` would persist work F0 must not.

    The pool discharges an abandoned connection by committing it, which converts
    an uncommitted F0 or caller transaction into a durable one behind both
    parties' backs. ``rollback`` (the repository default) and ``None`` are safe
    and stay supported.
    """
    url, doctor, patient_id, document_id, observations = _migrated_url(
        tmp_path, "f02_pool_commit.db"
    )
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        future=True,
        pool_reset_on_return="commit",
    )
    provider, samples = _clock_probe(AUTH_CLOCK)
    try:
        with (
            Session(engine, autoflush=False, expire_on_commit=False) as session,
            pytest.raises(ApiError) as caught,
        ):
            _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="f02-pool-commit",
                observation_ids=observations,
                auth_clock=provider,
            )
        assert caught.value.status_code == 400
        assert caught.value.code is ErrorCode.VALIDATION
        assert caught.value.detail == CLEAN_SESSION_DETAIL
        assert samples == [], "an unsupported configuration must not sample the clock"
        with Session(engine) as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        engine.dispose()


def test_f0_rejects_non_session_connection_provider(tmp_path: Path):
    """F02: a Session-level ``Connection`` provider cannot prove single ownership."""
    url, doctor, patient_id, document_id, observations = _migrated_url(tmp_path, "f02_provider.db")
    engine = _supported_engine(url)
    try:
        with engine.connect() as caller_connection:
            _clean_boundary_for_connection(caller_connection)
            session = Session(bind=caller_connection, autoflush=False, expire_on_commit=False)
            try:
                provider, samples = _clock_probe(AUTH_CLOCK)
                with pytest.raises(ApiError) as caught:
                    _api_call(
                        session,
                        doctor,
                        patient_id,
                        (document_id,),
                        request_id="f02-provider",
                        observation_ids=observations,
                        auth_clock=provider,
                    )
                assert caught.value.status_code == 400
                assert caught.value.code is ErrorCode.VALIDATION
                assert samples == []
                assert caller_connection.connection.dbapi_connection.in_transaction is False
            finally:
                session.close()
        with Session(engine) as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        engine.dispose()


def _clean_boundary_for_connection(connection: Connection) -> None:
    """Leave an externally opened connection at a transaction-free boundary."""
    if connection.connection.dbapi_connection.in_transaction:
        connection.rollback()


def test_f0_rejects_multi_bind_and_per_mapper_routing(tmp_path: Path):
    """F02: a second engine binding cannot silently route part of F0 elsewhere."""
    engine, factory = _supported_factory(tmp_path, "f02_multibind.db")
    other_url = f"sqlite:///{(tmp_path / 'f02_other.db').as_posix()}"
    other = _supported_engine(other_url)
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "multibind")
        # ``Patient`` is the multi-bound class, so its id must be read while the
        # session still owns a transaction: a post-commit read would autobegin
        # and mask the routing refusal behind the clean-entry one.
        patient_id = str(patient_id)
        document_id = str(document_id)
        observations = tuple(observations)
        # Session-level bind for one mapped class -> that class resolves elsewhere.
        bound_factory = sessionmaker(
            bind=engine, binds={Patient: other}, autoflush=False, expire_on_commit=False
        )
        with bound_factory() as session, pytest.raises(ApiError) as caught:
            _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="f02-multibind",
                observation_ids=observations,
            )
        assert caught.value.status_code == 400
        assert caught.value.code is ErrorCode.VALIDATION
        with factory() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []

        # A per-mapper routed bind is refused the same way. ``Patient`` carries
        # the Session-level bind, so a Session created with ``binds`` for the
        # *mapped class itself* reproduces per-mapper resolution.
        routed_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with routed_factory() as session:
            _clean_boundary(session)
            anchor = session.get_bind()

            def _diverting(mapper: Any = None, clause: Any = None, **_: Any) -> Any:
                if mapper is not None and inspect(mapper).class_ is WorkflowRun:
                    return other
                return anchor

            session.get_bind = _diverting  # type: ignore[method-assign]
            with pytest.raises(ApiError) as caught_override:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id="f02-permapper",
                    observation_ids=observations,
                )
        assert caught_override.value.status_code == 400
        assert caught_override.value.code is ErrorCode.VALIDATION
        assert caught_override.value.detail == CLEAN_SESSION_DETAIL
        with factory() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        other.dispose()
        engine.dispose()


def test_f0_rejects_session_with_autobegin_disabled(tmp_path: Path):
    """F02: ``Session(autobegin=False)`` cannot express the tracked transaction."""
    engine, factory = _supported_factory(tmp_path, "f02_noautobegin.db")
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "noautobegin")
        provider, samples = _clock_probe(AUTH_CLOCK)
        session = Session(bind=engine, autobegin=False, autoflush=False, expire_on_commit=False)
        try:
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id="f02-noautobegin",
                    observation_ids=observations,
                    auth_clock=provider,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert samples == []
        finally:
            session.close()
        with factory() as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
    finally:
        engine.dispose()


# =============================================================================
# P5-F0 R2 — F01 transitive mapped-class inventory and pre-adoption routing
#
# The R1 inventory listed only F0's *directly imported* models. The real call
# graph also reaches ExtractedFact and FactVerification (through
# inspect_offline_recovery_selection -> inspect_selected_document_verification ->
# _decision_matches) and AuditEvent (through append_audit_event, which SELECTs
# and flushes it). R2 covers all three, at both the mapper and the table level,
# and proves refusal happens before any adoption.
# =============================================================================

#: The three models that the R1 inventory missed, with the call-graph reason.
TRANSITIVE_MODELS = (ExtractedFact, FactVerification, AuditEvent)


def _transitive_model_case(
    tmp_path: Path, name: str
) -> tuple[str, Engine, Engine, Principal, str, str, tuple[str, ...]]:
    """Migrated ``0008`` DB plus a second, independent Engine for redirection."""
    url, engine, factory = _seed_file_database(tmp_path, name)
    other_url = f"sqlite:///{(tmp_path / f'other_{name}').as_posix()}"
    other_config = Config(str(REPO_ROOT / "backend" / "migrations" / "alembic.ini"))
    other_config.set_main_option("sqlalchemy.url", other_url)
    command.upgrade(other_config, MIGRATED_HEAD)
    other = create_db_engine(other_url)
    with factory() as setup:
        doctor = _doctor_in(setup)
        patient_id, document_id, observations = _selection_in(setup, name)
        # Pin every value the worker needs before the session is closed;
        # a post-close read would autobegin and mask the routing refusal.
        return (
            url,
            engine,
            other,
            doctor,
            str(patient_id),
            str(document_id),
            tuple(observations),
        )


def test_f0_mapped_class_inventory_covers_the_transitive_access_set():
    """R2-F01: the inventory is derived from the real call graph, not imports.

    Re-derives the reachable ``app.db.models`` imports transitively from
    ``create_run_foundation``'s service dependencies and asserts the declared
    ownership inventory is a superset. This is the guard that stops the
    guarantee from silently narrowing again if the chain grows.
    """
    services = REPO_ROOT / "backend" / "app" / "services"
    reached: set[str] = set()
    frontier = ["p5_run_foundation.py"]
    seen: set[str] = set()
    while frontier:
        module = frontier.pop()
        if module in seen:
            continue
        seen.add(module)
        path = services / module
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            if node.module == "app.db.models":
                reached |= {alias.name for alias in node.names}
            elif node.module.startswith("app.services."):
                frontier.append(node.module.rsplit(".", 1)[-1] + ".py")

    declared = {model.__name__ for model in _F0_MAPPED_CLASSES}
    reachable_models = {name for name in reached if name != "new_uuid"}
    missing = reachable_models - declared
    assert not missing, (
        f"ownership inventory misses transitively accessed models: {sorted(missing)}"
    )
    # The three models R1 omitted must be present explicitly.
    for model in TRANSITIVE_MODELS:
        assert model.__name__ in declared, f"{model.__name__} must be in the inventory"


@pytest.mark.parametrize("model", TRANSITIVE_MODELS, ids=[m.__name__ for m in TRANSITIVE_MODELS])
def test_f0_rejects_alternate_engine_binding_for_transitive_model(tmp_path: Path, model: type):
    """R2-F01: a second engine may not serve a transitive model's statements.

    Before R2 this arrangement was **accepted**: the entry gate only consulted
    the ten directly imported classes, so the omitted model resolved to a
    foreign engine while F0 believed it held one connection. Now the gate
    refuses before any adoption, read, write or clock sample.
    """
    (
        _url,
        engine,
        other,
        doctor,
        patient_id,
        document_id,
        observations,
    ) = _transitive_model_case(tmp_path, f"route_{model.__name__.lower()}.db")
    provider, samples = _clock_probe(AUTH_CLOCK)
    try:
        bound_factory = sessionmaker(
            bind=engine, binds={model: other}, autoflush=False, expire_on_commit=False
        )
        with bound_factory() as session:
            # The routing really is diverted, at both resolution levels.
            assert session.get_bind(mapper=inspect(model)) is other
            assert session.get_bind(clause=model.__table__) is other
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id=f"r2-route-{model.__name__.lower()}",
                    observation_ids=observations,
                    auth_clock=provider,
                )
            # Refused before adopting anything.
            assert session.in_transaction() is False
        assert caught.value.status_code == 400
        assert caught.value.code is ErrorCode.VALIDATION
        assert caught.value.detail == CLEAN_SESSION_DETAIL
        assert samples == [], "routing refusal must not sample the auth clock"
        with Session(engine) as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
            assert _f0_audit_rows(observer) == 0
        # The foreign engine received nothing at all.
        with Session(other) as foreign:
            assert foreign.execute(select(WorkflowRun)).scalars().all() == []
            assert _f0_audit_rows(foreign) == 0
    finally:
        other.dispose()
        engine.dispose()


def _sentinel_row_count(target: Connection | Session, sentinel_id: str) -> int:
    """Count one named caller sentinel row on a Connection or a Session."""
    sql = "SELECT COUNT(*) FROM audit_event WHERE id = :sid"
    if isinstance(target, Session):
        return target.execute(text(sql), {"sid": sentinel_id}).scalar_one()
    return target.exec_driver_sql(sql, {"sid": sentinel_id}).scalar_one()


def _f0_audit_rows(session: Session) -> int:
    return session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(AuditEvent.event_type == "workflow.run.started")
    )


@pytest.mark.parametrize("model", TRANSITIVE_MODELS, ids=[m.__name__ for m in TRANSITIVE_MODELS])
def test_f0_rejects_external_connection_for_transitive_model(tmp_path: Path, model: type):
    """R2-F01: an externally owned Connection holding a transaction is refused.

    The caller's live write transaction, its uncommitted sentinel row and its
    write lock must all survive F0's refusal untouched, and the caller must
    still be able to commit and to roll back as it intended.
    """
    (
        url,
        engine,
        _other,
        doctor,
        patient_id,
        document_id,
        observations,
    ) = _transitive_model_case(tmp_path, f"ext_{model.__name__.lower()}.db")
    external = engine.connect()
    try:
        external.exec_driver_sql("BEGIN IMMEDIATE")
        sentinel_id = f"r2-caller-sentinel-{model.__name__.lower()}"
        external.exec_driver_sql(
            "INSERT INTO audit_event (id, event_type, actor_type, outcome, idempotency_key, "
            f"created_at) VALUES ('{sentinel_id}', 'caller.sentinel', 'user', 'ok', "
            f"'{sentinel_id}-key', '2026-11-14T12:00:00Z')"
        )
        provider, samples = _clock_probe(AUTH_CLOCK)
        session = Session(bind=external, autoflush=False, expire_on_commit=False)
        try:
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id=f"r2-ext-{model.__name__.lower()}",
                    observation_ids=observations,
                    auth_clock=provider,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert session.in_transaction() is False
            # Caller's transaction, sentinel and lock all survive.
            assert external.connection.dbapi_connection.in_transaction is True
            assert _sentinel_row_count(external, sentinel_id) == 1
            assert samples == []
            competitor = create_engine(
                url,
                connect_args={"check_same_thread": False, "timeout": 0.05},
                future=True,
            )
            try:
                with competitor.connect() as rival, pytest.raises(OperationalError) as busy:
                    rival.exec_driver_sql(
                        "INSERT INTO audit_event (id, event_type, actor_type, outcome, "
                        "idempotency_key, created_at) VALUES ('r2-rival', 'x', 'user', "
                        "'ok', 'r2-rival-key', 't')"
                    )
                assert _is_sqlite_lock_contention(busy.value) is True
            finally:
                competitor.dispose()
        finally:
            session.close()
        # The caller still owns both outcomes.
        external.commit()
        with Session(engine) as observer:
            assert _sentinel_row_count(observer, sentinel_id) == 1
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
        # And a caller-side rollback is equally honoured.
        external.exec_driver_sql("BEGIN IMMEDIATE")
        external.exec_driver_sql(
            "INSERT INTO audit_event (id, event_type, actor_type, outcome, idempotency_key, "
            "created_at) VALUES ('r2-caller-rollback', 'caller.sentinel', 'user', 'ok', "
            "'r2-caller-rb-key', '2026-11-14T12:00:00Z')"
        )
        external.rollback()
        with Session(engine) as observer:
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.id == "r2-caller-rollback")
                ).scalar_one_or_none()
                is None
            )
    finally:
        external.close()
        engine.dispose()


def test_f0_supported_session_persists_run_manifest_and_audit_on_one_connection(
    tmp_path: Path,
):
    """R2-F01: the standard repository Session still persists everything atomically.

    Every persisted statement of a successful F0 call — including the
    transitive ExtractedFact/FactVerification reads and the AuditEvent
    SELECT + INSERT — must execute on one physical DBAPI connection inside one
    transaction, which is what makes the single-engine guarantee meaningful.
    """
    _url, engine, factory = _seed_file_database(tmp_path, "r2_oneconn.db")
    statements: list[tuple[int, str]] = []
    ddl_prefixes = ("CREATE", "PRAGMA", "SELECT 1")

    @event.listens_for(engine, "after_cursor_execute")
    def _record(_conn, cursor, statement, _params, _ctx, _many) -> None:
        head = statement.lstrip().upper()
        if not head.startswith(ddl_prefixes):
            statements.append((id(cursor.connection), head.split()[0]))

    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "oneconn")
            patient_id, document_id = str(patient_id), str(document_id)
            observations = tuple(observations)
        statements.clear()

        with factory() as session:
            receipt = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="r2-oneconn",
                observation_ids=observations,
            )
            assert session.in_transaction()
            session.commit()

        connections = {cid for cid, _ in statements}
        assert len(connections) == 1, f"F0 used {len(connections)} connections: {connections}"
        kinds = {verb for _, verb in statements}
        # The transitive work really happened on that one connection.
        assert "INSERT" in kinds and "SELECT" in kinds
    finally:
        engine.dispose()

    with factory() as observer:
        run = observer.get(WorkflowRun, receipt.run_id)
        assert run is not None
        assert (
            observer.execute(
                select(RunSelectedDocument).where(
                    RunSelectedDocument.workflow_run_id == receipt.run_id
                )
            )
            .scalars()
            .all()
        )
        assert _f0_audit_rows(observer) == 1


# =============================================================================
# P5-F0 R2 — F02 genuine *post-lock* rollback evidence
#
# The R1 helper passed duplicate document ids, which ``_canonical_ids`` rejects
# *before* ``BEGIN IMMEDIATE``. That is real coverage of pre-lock validation, but
# it is not evidence that F0 rolls back a transaction it acquired. These cases
# close that gap: they assert the lock was actually taken, the authentication
# clock was sampled at its post-lock boundary, the failure happened after it, and
# F0's own transaction — nothing else — was unwound.
# =============================================================================


class _LockTrace:
    """Records the causal boundaries an F0 call actually crossed."""

    def __init__(self, engine: Engine) -> None:
        self.lock_taken = False
        self.clock_samples = 0
        self.statements: list[str] = []
        self._engine = engine

    def install(self) -> None:
        @event.listens_for(self._engine, "after_cursor_execute")
        def _record(_conn, _cursor, statement, _params, _ctx, _many) -> None:
            head = statement.lstrip().upper()
            self.statements.append(head.split()[0] if head else "")
            if head.startswith("BEGIN IMMEDIATE"):
                self.lock_taken = True

    def provider(self) -> Callable[[], datetime]:
        def _provide() -> datetime:
            # The lock must already be held when the clock is sampled.
            assert self.lock_taken, "auth clock sampled before BEGIN IMMEDIATE"
            self.clock_samples += 1
            return AUTH_CLOCK

        return _provide


@pytest.mark.parametrize(
    ("label", "kwargs"),
    DRIVER_MODES,
    ids=[m[0] for m in DRIVER_MODES],
)
def test_f0_post_lock_refusal_rolls_back_only_its_own_transaction(
    tmp_path: Path, label: str, kwargs: dict[str, Any]
):
    """R2-F02: a genuine post-lock refusal unwinds F0's transaction and releases the lock.

    The refusal used here is produced *under the lock*: an independent
    connection flips the stored session to revoked while F0 is paused at the
    ``BEGIN IMMEDIATE`` boundary, so the authority read that follows the lock
    fails. Assertions cover every boundary the review asked for, for each
    supported driver configuration.
    """
    db_path = tmp_path / f"r2_postlock_{label}.db"
    url = f"sqlite:///{db_path.as_posix()}"
    config = Config(str(REPO_ROOT / "backend" / "migrations" / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, MIGRATED_HEAD)
    seed_engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
    try:
        with sessionmaker(bind=seed_engine, autoflush=False, expire_on_commit=False)() as seed:
            seed_demo_data(seed, password=SEED_PASSWORD, now=CLOCK, iterations=1000)
            doctor = _doctor_in(seed)
            patient_id, document_id, observations = _selection_in(seed, label)
            seed.commit()
            patient_id, document_id = str(patient_id), str(document_id)
            observations = tuple(observations)
            # One committed run that must survive the failure untouched.
            survivor = _api_call(
                seed,
                doctor,
                patient_id,
                (document_id,),
                request_id=f"r2-survivor-{label}",
                observation_ids=observations,
            )
            seed.commit()
            survivor_id = survivor.run_id
    finally:
        seed_engine.dispose()

    engine = create_engine(url, connect_args={"check_same_thread": False}, future=True, **kwargs)
    trace = _LockTrace(engine)
    trace.install()
    at_lock = threading.Event()
    revoke_done = threading.Event()
    fired = {"once": False}

    @event.listens_for(engine, "before_cursor_execute")
    def _pause_at_lock(_conn, _cursor, statement, _params, _ctx, _many) -> None:
        if statement.lstrip().upper().startswith("BEGIN IMMEDIATE") and not fired["once"]:
            fired["once"] = True
            at_lock.set()
            assert revoke_done.wait(timeout=15.0), "revocation timed out"

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        result: dict[str, Any] = {}

        def _worker() -> None:
            try:
                with factory() as session:
                    _api_call(
                        session,
                        doctor,
                        patient_id,
                        (document_id,),
                        request_id=f"r2-postlock-{label}",
                        observation_ids=observations,
                        auth_clock=trace.provider(),
                    )
                    session.commit()
            except BaseException as exc:  # pragma: no cover - thread error capture
                result["error"] = exc
                at_lock.set()

        worker = threading.Thread(target=_worker, daemon=True)
        worker.start()
        assert at_lock.wait(timeout=15.0), "F0 never reached the writer lock"

        # Genuine post-lock change, made by the *other* connection.
        raw = sqlite3.connect(db_path)
        try:
            raw.execute(
                "UPDATE session SET revoked_at = ? WHERE id = ?",
                (format_utc(CLOCK), doctor.session_id),
            )
            raw.commit()
        finally:
            raw.close()
        revoke_done.set()
        worker.join(timeout=20.0)
        assert not worker.is_alive()

        # 1. BEGIN IMMEDIATE really succeeded.
        assert trace.lock_taken is True
        # 2. The authentication clock was sampled exactly once, after the lock.
        assert trace.clock_samples == 1
        # 3. The intended failure occurred *after* the lock.
        error = result.get("error")
        assert isinstance(error, ApiError), result
        assert error.status_code == 403
        assert "run_id" not in result
    finally:
        event.remove(engine, "before_cursor_execute", _pause_at_lock)
        engine.dispose()

    # 4-8. Nothing partial survived, the lock is gone and a rival can write.
    check_engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
    try:
        with Session(check_engine) as observer:
            runs = observer.execute(select(WorkflowRun)).scalars().all()
            assert [r.id for r in runs] == [survivor_id], "only the committed run may remain"
            assert (
                observer.execute(
                    select(RunSelectedDocument).where(
                        RunSelectedDocument.workflow_run_id != survivor_id
                    )
                )
                .scalars()
                .all()
                == []
            )
            assert _f0_audit_rows(observer) == 1
        # The connection no longer holds the writer lock: a independent writer
        # with a very short busy timeout proceeds immediately.
        rival = create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 0.05}, future=True
        )
        try:
            with rival.connect() as other_conn:
                other_conn.exec_driver_sql(
                    "INSERT INTO audit_event (id, event_type, actor_type, outcome, "
                    "idempotency_key, created_at) VALUES ('r2-postwrite', 'probe', 'user', "
                    "'ok', 'r2-postwrite-key', '2026-11-14T12:00:00Z')"
                )
                other_conn.commit()
        finally:
            rival.dispose()
        with Session(check_engine) as observer:
            assert (
                observer.execute(
                    select(AuditEvent).where(AuditEvent.id == "r2-postwrite")
                ).scalar_one_or_none()
                is not None
            )
    finally:
        check_engine.dispose()


def test_f0_mid_persistence_failure_after_lock_leaves_no_partial_state(tmp_path: Path):
    """R2-F02: a failure *after* the manifest flush unwinds the whole F0 transaction.

    The injected error fires on the ``AuditEvent`` SELECT inside
    ``append_audit_event`` — i.e. after the run, its selected documents, its
    observations and its omissions have already been flushed under the writer
    lock. That is the strongest honest form of "F0's own transaction is atomic":
    real rows are pending when it fails, and none of them may survive.
    """
    url, engine, factory = _seed_file_database(tmp_path, "r2_midpersist.db")
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, "midpersist")
            patient_id, document_id = str(patient_id), str(document_id)
            observations = tuple(observations)
            setup.commit()

        trace = _LockTrace(engine)
        trace.install()
        provider = trace.provider()
        state: dict[str, Any] = {"after_lock_manifests": None}

        @event.listens_for(engine, "before_cursor_execute")
        def _explode(_conn, _cursor, statement, _params, _ctx, _many) -> None:
            head = statement.lstrip().upper()
            if head.startswith("SELECT") and "AUDIT_EVENT" in head:
                # Record that the manifest work already happened under the lock.
                state["after_lock_manifests"] = list(trace.statements)
                raise RuntimeError("injected post-manifest failure")

        try:
            with factory() as session:
                with pytest.raises(RuntimeError):
                    _api_call(
                        session,
                        doctor,
                        patient_id,
                        (document_id,),
                        request_id="r2-midpersist",
                        observation_ids=observations,
                        auth_clock=provider,
                    )
                # F0 rolled back its own transaction, so the session is reusable
                # and holds nothing pending.
                assert not (session.new or session.dirty or session.deleted)
        finally:
            event.remove(engine, "before_cursor_execute", _explode)

        # The lock was taken and the clock sampled once, after it.
        assert trace.lock_taken is True
        assert trace.clock_samples == 1
        # The failure happened after the run and manifest inserts were issued.
        executed = state["after_lock_manifests"] or []
        assert any(verb == "INSERT" for verb in executed), executed
        assert len(executed) >= 4, f"expected the flushed manifest work, saw {executed}"
    finally:
        engine.dispose()

    # 5-8: no partial run, manifest, omission or audit row; lock released.
    check_engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
    try:
        with Session(check_engine) as observer:
            assert _f0_state(observer) == (0, 0, 0, 0, 0)
        rival = create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 0.05}, future=True
        )
        try:
            with rival.connect() as other_conn:
                other_conn.exec_driver_sql(
                    "INSERT INTO audit_event (id, event_type, actor_type, outcome, "
                    "idempotency_key, created_at) VALUES ('r2-midwrite', 'probe', 'user', "
                    "'ok', 'r2-midwrite-key', '2026-11-14T12:00:00Z')"
                )
                other_conn.commit()
        finally:
            rival.dispose()
    finally:
        check_engine.dispose()


# =============================================================================
# P5-F0 R2 — F03 capability-based sqlite3 explicit-autocommit evidence
#
# Python 3.12 added ``sqlite3.Connection.autocommit`` with three modes. The
# legacy mode is the only one in which the transaction F0 opens is one this
# contract controls end to end. These cases are capability-gated rather than
# version-gated: on an interpreter without the attribute they skip with the
# reason recorded, and the pre-3.12 behaviour stays covered by the
# ``isolation_level`` cases above. ``sqlite3.Connection.autocommit`` is a
# different knob from SQLAlchemy's ``isolation_level="AUTOCOMMIT"``, which is a
# supported SQLAlchemy-level setting and is NOT tested here.
# =============================================================================

_AUTOCOMMIT_CAPABILITY = pytest.mark.skipif(
    not hasattr(sqlite3.Connection, "autocommit"),
    reason=(
        "sqlite3.Connection.autocommit is a Python 3.12+ capability; this "
        "interpreter has no explicit-autocommit modes to exercise. The "
        "pre-3.12 driver behaviour is covered by the isolation_level cases."
    ),
)


def _engine_with_dbapi_autocommit(
    url: str, mode: bool | int, *, enforce_foreign_keys: bool = False
) -> Engine:
    """Engine whose every DBAPI connection uses the requested autocommit mode.

    ``mode`` must be one of the three values the native CPython 3.12 setter
    accepts: the ``True``/``False`` singletons, or the
    ``sqlite3.LEGACY_TRANSACTION_CONTROL`` constant. Integers ``0``, ``1`` and
    ``-1`` are *not* interchangeable with them: assigning ``0`` or ``1`` raises
    ``ValueError: autocommit must be True, False, or
    sqlite3.LEGACY_TRANSACTION_CONTROL`` on a real 3.12 interpreter. R2 passed
    ``int(mode)`` here, which a permissive test shim silently accepted and a
    native interpreter rejected; that defect is corrected by passing the
    sentinels themselves.

    ``enforce_foreign_keys`` is opt-in and deliberately **off** for the explicit
    autocommit modes. In PEP 249 mode (``autocommit=False``) the driver opens
    transactions on its own schedule, so a ``PRAGMA foreign_keys=ON`` issued at
    connect time is not guaranteed to take effect, and asserting otherwise would
    be guesswork. The explicit-mode cases write nothing at all (F0 refuses
    before any statement), so they do not need foreign-key enforcement; only the
    supported legacy case, which really persists rows, opts in and asserts the
    pragma actually applied.
    """
    engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)

    @event.listens_for(engine, "connect")
    def _set_autocommit(dbapi_conn: Any, _record: Any) -> None:
        # Set the native property to the real sentinel object, then (only when
        # asked) enable foreign keys and verify the pragma took effect.
        dbapi_conn.autocommit = mode
        cursor = dbapi_conn.cursor()
        try:
            if enforce_foreign_keys:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA foreign_keys")
                applied = cursor.fetchone()[0]
                assert applied == 1, f"PRAGMA foreign_keys did not apply (got {applied})"
        finally:
            cursor.close()

    return engine


def _autocommit_case(tmp_path: Path, name: str) -> tuple[str, Principal, str, str, tuple[str, ...]]:
    url, engine, factory = _seed_file_database(tmp_path, name)
    try:
        with factory() as setup:
            doctor = _doctor_in(setup)
            patient_id, document_id, observations = _selection_in(setup, name)
            patient_id, document_id = str(patient_id), str(document_id)
            observations = tuple(observations)
            setup.commit()
    finally:
        engine.dispose()
    return url, doctor, patient_id, document_id, observations


def test_f0_legacy_autocommit_mode_is_supported(tmp_path: Path):
    """F03: ``LEGACY_TRANSACTION_CONTROL`` is the supported driver configuration.

    On 3.12+ this is asserted against the real capability; on older
    interpreters the default driver behaviour *is* legacy control, so the same
    assertion holds without the constant existing.
    """
    legacy = getattr(sqlite3, "LEGACY_TRANSACTION_CONTROL", None)
    if not hasattr(sqlite3.Connection, "autocommit") or legacy is None:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, future=True)
        try:
            with engine.connect() as conn:
                dbapi = conn.connection.dbapi_connection
                assert getattr(dbapi, "autocommit", legacy) == legacy
        finally:
            engine.dispose()
        pytest.skip(
            "sqlite3.Connection.autocommit is a Python 3.12+ capability; on this "
            "interpreter every driver connection is legacy control by definition."
        )

    url, doctor, patient_id, document_id, observations = _autocommit_case(
        tmp_path, "r2_autocommit_legacy.db"
    )
    engine = _engine_with_dbapi_autocommit(url, legacy, enforce_foreign_keys=True)
    try:
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with factory() as session:
            with engine.connect() as probe:
                # The native property really is the legacy sentinel, and the
                # foreign-key pragma really applied, before F0 persists anything.
                assert probe.connection.dbapi_connection.autocommit is legacy
                assert probe.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            receipt = _api_call(
                session,
                doctor,
                patient_id,
                (document_id,),
                request_id="r2-autocommit-legacy",
                observation_ids=observations,
            )
            assert session.in_transaction()
            session.commit()
        with factory() as observer:
            assert observer.get(WorkflowRun, receipt.run_id) is not None
            assert _f0_audit_rows(observer) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("mode_name", ["autocommit-true", "autocommit-false"])
@_AUTOCOMMIT_CAPABILITY
def test_f0_refuses_explicit_sqlite3_autocommit_modes(tmp_path: Path, mode_name: str):
    """F03: ``autocommit=True`` / ``autocommit=False`` are refused before adoption.

    Both are unsupported because neither gives this contract a transaction whose
    lifetime F0's caller controls: ``True`` leaves statements in autocommit and
    ``False`` opens transactions on the driver's own schedule. The refusal must
    happen before any authority read, write or authentication-clock sample, and
    must not adopt a caller-owned transaction.
    """
    # A real boolean object, one of the two sentinels the native setter accepts.
    mode = mode_name == "autocommit-true"
    url, doctor, patient_id, document_id, observations = _autocommit_case(
        tmp_path, f"r2_{mode_name.replace('-', '_')}.db"
    )
    engine = _engine_with_dbapi_autocommit(url, mode)
    provider, samples = _clock_probe(AUTH_CLOCK)
    try:
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            with engine.connect() as probe:
                # Identity, not truthiness: the stored value is the singleton.
                assert probe.connection.dbapi_connection.autocommit is mode
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id=f"r2-{mode_name}",
                    observation_ids=observations,
                    auth_clock=provider,
                )
            assert session.in_transaction() is False
        assert caught.value.status_code == 400
        assert caught.value.code is ErrorCode.VALIDATION
        assert caught.value.detail == CLEAN_SESSION_DETAIL
        assert samples == [], "an unsupported driver mode must not sample the clock"
        with Session(engine) as observer:
            assert observer.execute(select(WorkflowRun)).scalars().all() == []
            assert _f0_audit_rows(observer) == 0
    finally:
        engine.dispose()


@pytest.mark.skipif(
    not hasattr(sqlite3.Connection, "autocommit"),
    reason="explicit autocommit modes need Python 3.12+",
)
def test_f0_refused_autocommit_mode_does_not_adopt_a_caller_transaction(tmp_path: Path):
    """F03: a caller-owned transaction survives refusal under a 3.12 autocommit mode."""
    url, doctor, patient_id, document_id, observations = _autocommit_case(
        tmp_path, "r2_autocommit_caller.db"
    )
    engine = _engine_with_dbapi_autocommit(url, False)
    external = engine.connect()
    try:
        # The caller's own durable-but-uncommitted work, on its own connection.
        external.exec_driver_sql(
            "INSERT INTO audit_event (id, event_type, actor_type, outcome, idempotency_key, "
            "created_at) VALUES ('r2-ac-sentinel', 'caller.sentinel', 'user', 'ok', "
            "'r2-ac-key', '2026-11-14T12:00:00Z')"
        )
        provider, samples = _clock_probe(AUTH_CLOCK)
        session = Session(bind=external, autoflush=False, expire_on_commit=False)
        try:
            with pytest.raises(ApiError) as caught:
                _api_call(
                    session,
                    doctor,
                    patient_id,
                    (document_id,),
                    request_id="r2-autocommit-caller",
                    observation_ids=observations,
                    auth_clock=provider,
                )
            assert caught.value.status_code == 400
            assert caught.value.code is ErrorCode.VALIDATION
            assert caught.value.detail == CLEAN_SESSION_DETAIL
            # Not adopted: the Session owns no transaction of its own ...
            assert session.in_transaction() is False
            # ... the clock was never sampled ...
            assert samples == []
            # ... and the caller's sentinel is untouched and still uncommitted.
            assert _sentinel_row_count(external, "r2-ac-sentinel") == 1
            with Session(engine) as outsider:
                assert _sentinel_row_count(outsider, "r2-ac-sentinel") == 0
        finally:
            session.close()
        # Explicit caller ownership: F0 neither committed nor ended the
        # caller's work, so the caller can still discard it itself.
        external.rollback()
        with Session(engine) as outsider:
            assert _sentinel_row_count(outsider, "r2-ac-sentinel") == 0
        # And the caller can equally commit a fresh sentinel of its own.
        external.exec_driver_sql(
            "INSERT INTO audit_event (id, event_type, actor_type, outcome, idempotency_key, "
            "created_at) VALUES ('r2-ac-commit', 'caller.sentinel', 'user', 'ok', "
            "'r2-ac-commit-key', '2026-11-14T12:00:00Z')"
        )
        external.commit()
        with Session(engine) as outsider:
            assert _sentinel_row_count(outsider, "r2-ac-commit") == 1
            assert outsider.execute(select(WorkflowRun)).scalars().all() == []
            assert _f0_audit_rows(outsider) == 0
    finally:
        external.close()
        engine.dispose()
