"""Isolated single-process academic demonstration persistence store.

This store lives in a **separate SQLite file** (default ``data/runtime/demo_workflow.db``),
never in the accepted ``app.db``. It uses its own ``MetaData``/``DeclarativeBase`` so
Alembic and every accepted ``app.db`` schema guard see zero new tables.

Transaction boundaries (single-process sequential demo lifecycle):
* Phase A (decision): ``BEGIN IMMEDIATE`` inserts the immutable doctor decision
  and moves an ``awaiting_decision`` snapshot to ``finalizing`` (approve/edit) or
  ``completed`` (reject) in **one** demo-store transaction.
* Phase B (finalize): ``BEGIN IMMEDIATE`` inserts the derived task + in-app
  notification (``INSERT OR IGNORE`` on immutable decision-derived keys) and
  marks the snapshot ``completed`` with its final summary in **one** transaction.

No cross-database atomicity with ``app.db`` is claimed: every HTTP operation
revalidates the live ``app.db`` session and doctor-patient assignment before
reading or mutating this store. No multi-process lease or authenticated
checkpoint restart recovery is claimed.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import CheckConstraint, Engine, Index, String, Text, create_engine, event, select
from sqlalchemy.engine import url as sa_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.agents.state import SharedGraphState, TaskDraft, derive_task_id
from app.core.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.db.session import ensure_sqlite_directory

#: Deterministic UUIDv5 namespace documented for this isolated demo only.
DEMO_TASK_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL, "https://demo.local/ai-doctor-followup-agent/demo-task-namespace-v1"
)
DEMO_STORE_SCHEMA_VERSION = "demo-store-1.0.0"
DEFAULT_TASK_TITLE = "In-app synthetic follow-up review"
DEFAULT_TASK_NOTE = "Review the approved follow-up summary in the app (synthetic demo only)."

_PROCESS_LOCK = threading.RLock()


class DemoBase(DeclarativeBase):
    """Separate metadata — intentionally isolated from ``app.db.base.Base``."""


class DemoRunSnapshotRow(DemoBase):
    __tablename__ = "demo_run_snapshot"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','needs_verification','awaiting_decision',"
            "'finalizing','completed','failed_retryable','failed_terminal')",
            name="demo_snapshot_status_allowed",
        ),
        CheckConstraint("length(state_sha256) = 64", name="demo_snapshot_sha_len"),
        Index("ix_demo_snapshot_doctor_patient", "doctor_id", "patient_id", "updated_at"),
        Index("ix_demo_snapshot_patient", "patient_id", "updated_at"),
        Index("ix_demo_snapshot_request_key", "request_key", unique=True),
        Index(
            "ix_demo_snapshot_client_request",
            "doctor_id",
            "patient_id",
            "client_request_id",
        ),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False)
    doctor_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    request_key: Mapped[str] = mapped_column(String(64), nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    state_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    draft_extras_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    final_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="auto")
    updated_at: Mapped[str] = mapped_column(String(20), nullable=False)


class DemoApprovalDecisionRow(DemoBase):
    __tablename__ = "demo_approval_decision"
    __table_args__ = (
        CheckConstraint("decision IN ('approve','edit','reject')", name="demo_decision_allowed"),
        CheckConstraint("length(request_fingerprint_sha256) = 64", name="demo_decision_fp_len"),
        Index("ix_demo_decision_patient", "patient_id", "decided_at"),
    )

    decision_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workflow_run_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False)
    doctor_id: Mapped[str] = mapped_column(String(36), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    edited_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    request_fingerprint_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    task_request_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    decided_at: Mapped[str] = mapped_column(String(20), nullable=False)


class DemoFollowUpTaskRow(DemoBase):
    __tablename__ = "demo_follow_up_task"
    __table_args__ = (
        CheckConstraint("status IN ('open','completed')", name="demo_task_status_allowed"),
        CheckConstraint("length(action_key) = 64", name="demo_task_action_len"),
        Index("ux_demo_task_action_key", "action_key", unique=True),
        Index("ix_demo_task_patient_status", "patient_id", "status", "created_at"),
    )

    task_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    action_key: Mapped[str] = mapped_column(String(64), nullable=False)
    workflow_run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    decision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False)
    doctor_id: Mapped[str] = mapped_column(String(36), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notification_text: Mapped[str | None] = mapped_column(String(240), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    created_at: Mapped[str] = mapped_column(String(20), nullable=False)
    completed_at: Mapped[str | None] = mapped_column(String(20), nullable=True)


class DemoInAppNotificationRow(DemoBase):
    __tablename__ = "demo_in_app_notification"
    __table_args__ = (
        CheckConstraint("length(dedupe_key) = 64", name="demo_notification_key_len"),
        Index("ux_demo_notification_key", "dedupe_key", unique=True),
        Index("ix_demo_notification_patient", "patient_id", "created_at"),
    )

    notification_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False)
    text: Mapped[str] = mapped_column(String(240), nullable=False)
    created_at: Mapped[str] = mapped_column(String(20), nullable=False)
    read_at: Mapped[str | None] = mapped_column(String(20), nullable=True)


@dataclass(frozen=True, slots=True)
class DemoDecisionRecord:
    decision_id: str
    workflow_run_id: str
    patient_id: str
    doctor_id: str
    decision: str
    edited_summary: str | None
    reason: str | None
    request_fingerprint_sha256: str
    task_request_json: str
    decided_at: str


@dataclass(frozen=True, slots=True)
class DemoTaskRecord:
    task_id: str
    action_key: str
    workflow_run_id: str
    decision_id: str
    patient_id: str
    doctor_id: str
    title: str
    due_date: str | None
    note: str | None
    notification_text: str | None
    status: str
    created_at: str
    completed_at: str | None


@dataclass(frozen=True, slots=True)
class DemoSnapshot:
    run_id: str
    patient_id: str
    doctor_id: str
    status: str
    request_key: str
    client_request_id: str
    final_summary: str | None
    provider_mode: str
    updated_at: str
    state: SharedGraphState
    banner: str | None
    dropped_claim_count: int
    demo_review: dict[str, Any] | None = None


_UNSET: Any = object()


def _encode_extras(
    existing_raw: str | None,
    *,
    banner: str | None,
    dropped_claim_count: int,
    demo_review: dict[str, Any] | object | None = _UNSET,
) -> str:
    """Merge extras without dropping a stored read-only demo review result."""
    extras: dict[str, Any] = {}
    if existing_raw:
        loaded = json.loads(existing_raw)
        if isinstance(loaded, dict):
            extras = loaded
    extras["banner"] = banner
    extras["dropped_claim_count"] = dropped_claim_count
    if demo_review is not _UNSET:
        extras["demo_review"] = demo_review
    return json.dumps(extras, sort_keys=True, separators=(",", ":"))


def _decision_record(row: DemoApprovalDecisionRow) -> DemoDecisionRecord:
    return DemoDecisionRecord(
        decision_id=row.decision_id,
        workflow_run_id=row.workflow_run_id,
        patient_id=row.patient_id,
        doctor_id=row.doctor_id,
        decision=row.decision,
        edited_summary=row.edited_summary,
        reason=row.reason,
        request_fingerprint_sha256=row.request_fingerprint_sha256,
        task_request_json=row.task_request_json,
        decided_at=row.decided_at,
    )


def _task_record(row: DemoFollowUpTaskRow) -> DemoTaskRecord:
    return DemoTaskRecord(
        task_id=row.task_id,
        action_key=row.action_key,
        workflow_run_id=row.workflow_run_id,
        decision_id=row.decision_id,
        patient_id=row.patient_id,
        doctor_id=row.doctor_id,
        title=row.title,
        due_date=row.due_date,
        note=row.note,
        notification_text=row.notification_text,
        status=row.status,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


def _canonical_sha256(payload: object) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def decision_fingerprint(payload: dict[str, Any]) -> str:
    return _canonical_sha256(payload)


def build_task_identity(
    *, workflow_version: str, patient_id: str, decision_id: str
) -> tuple[str, str]:
    """Immutable decision-derived ``(action_key, uuid5 task_id)`` (``P0-R04``)."""
    action_key = hashlib.sha256(
        f"{workflow_version}|{patient_id}|{decision_id}|followup_task|slot:1".encode()
    ).hexdigest()
    return action_key, derive_task_id(DEMO_TASK_NAMESPACE, action_key)


def build_notification_identity(decision_id: str) -> tuple[str, str]:
    dedupe_key = hashlib.sha256(f"{decision_id}|notification".encode()).hexdigest()
    return dedupe_key, str(uuid.uuid5(DEMO_TASK_NAMESPACE, dedupe_key))


def _sqlite_file_path(url: str) -> str | None:
    parsed = sa_url.make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return None
    database = parsed.database
    if not database or database == ":memory:":
        return None
    from pathlib import Path

    return str(Path(database).expanduser().resolve())


def assert_isolated_from_app_db(settings: Settings) -> None:
    """Fail closed if the demo store was misconfigured onto ``app.db``."""
    demo_path = _sqlite_file_path(settings.demo_workflow_database_url)
    app_path = _sqlite_file_path(settings.database_url)
    if demo_path is not None and app_path is not None and demo_path == app_path:
        raise RuntimeError(
            "DEMO_WORKFLOW_DATABASE_URL must not point at the accepted application database"
        )


def _configure_sqlite(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


class DemoStore:
    """Single-process isolated store for demo snapshots, decisions, tasks, notices."""

    def __init__(self, settings: Settings) -> None:
        if not settings.demo_workflow_active:
            raise RuntimeError("demo workflow store requires an active demo configuration")
        assert_isolated_from_app_db(settings)
        ensure_sqlite_directory(settings.demo_workflow_database_url)
        self.engine: Engine = create_engine(
            settings.demo_workflow_database_url,
            connect_args={"check_same_thread": False},
            future=True,
        )
        event.listen(self.engine, "connect", _configure_sqlite)
        DemoBase.metadata.create_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _lock(session: Session) -> None:
        try:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        except OperationalError as exc:
            session.rollback()
            orig = getattr(exc, "orig", None)
            code = getattr(orig, "sqlite_errorcode", None)
            if isinstance(code, int) and (code & 0xFF) in {5, 6}:
                raise ApiError(
                    503,
                    ErrorCode.DATABASE_BUSY,
                    "The demonstration store is temporarily busy; retry shortly.",
                    headers={"Retry-After": "1"},
                ) from exc
            if isinstance(orig, sqlite3.OperationalError) and "locked" in str(orig).lower():
                raise ApiError(
                    503,
                    ErrorCode.DATABASE_BUSY,
                    "The demonstration store is temporarily busy; retry shortly.",
                    headers={"Retry-After": "1"},
                ) from exc
            raise

    @staticmethod
    def _to_snapshot(row: DemoRunSnapshotRow) -> DemoSnapshot:
        state = SharedGraphState.revalidate(SharedGraphState.model_validate_json(row.state_json))
        if _canonical_sha256(json.loads(row.state_json)) != row.state_sha256:
            raise ApiError(
                409, ErrorCode.VALIDATION, "Stored demonstration snapshot failed integrity check."
            )
        extras = json.loads(row.draft_extras_json or "{}")
        return DemoSnapshot(
            run_id=row.run_id,
            patient_id=row.patient_id,
            doctor_id=row.doctor_id,
            status=row.status,
            request_key=row.request_key,
            client_request_id=row.client_request_id,
            final_summary=row.final_summary,
            provider_mode=row.provider_mode,
            updated_at=row.updated_at,
            state=state,
            banner=extras.get("banner"),
            dropped_claim_count=int(extras.get("dropped_claim_count", 0)),
            demo_review=(
                extras.get("demo_review") if isinstance(extras.get("demo_review"), dict) else None
            ),
        )

    def save_snapshot(
        self,
        state: SharedGraphState,
        *,
        banner: str | None = None,
        dropped_claim_count: int = 0,
        final_summary: str | None = None,
        provider_mode: str = "auto",
        client_request_id: str | None = None,
        demo_review: dict[str, Any] | object | None = _UNSET,
    ) -> None:
        validated = SharedGraphState.revalidate(state)
        state_json = validated.model_dump_json()
        digest = _canonical_sha256(json.loads(state_json))
        with _PROCESS_LOCK, Session(self.engine, expire_on_commit=False) as session:
            self._lock(session)
            try:
                existing = session.get(DemoRunSnapshotRow, validated.run_id)
                if existing is None:
                    session.add(
                        DemoRunSnapshotRow(
                            run_id=validated.run_id,
                            patient_id=validated.patient_id,
                            doctor_id=validated.identity.doctor_id,
                            status=validated.status.value,
                            request_key=validated.identity.idempotency_key,
                            client_request_id=client_request_id or "",
                            state_json=state_json,
                            state_sha256=digest,
                            draft_extras_json=_encode_extras(
                                None,
                                banner=banner,
                                dropped_claim_count=dropped_claim_count,
                                demo_review=demo_review,
                            ),
                            final_summary=final_summary,
                            provider_mode=provider_mode,
                            updated_at=validated.updated_at,
                        )
                    )
                else:
                    existing.status = validated.status.value
                    existing.state_json = state_json
                    existing.state_sha256 = digest
                    existing.draft_extras_json = _encode_extras(
                        existing.draft_extras_json,
                        banner=banner,
                        dropped_claim_count=dropped_claim_count,
                        demo_review=demo_review,
                    )
                    existing.final_summary = final_summary
                    existing.provider_mode = provider_mode
                    if client_request_id is not None:
                        existing.client_request_id = client_request_id
                    existing.updated_at = validated.updated_at
                session.commit()
            except BaseException:
                session.rollback()
                raise

    def get_snapshot(self, run_id: str) -> DemoSnapshot | None:
        with Session(self.engine, expire_on_commit=False) as session:
            row = session.get(DemoRunSnapshotRow, run_id)
            return self._to_snapshot(row) if row is not None else None

    def get_snapshot_by_request_key(self, request_key: str) -> DemoSnapshot | None:
        with Session(self.engine, expire_on_commit=False) as session:
            row = session.execute(
                select(DemoRunSnapshotRow).where(DemoRunSnapshotRow.request_key == request_key)
            ).scalar_one_or_none()
            return self._to_snapshot(row) if row is not None else None

    def get_snapshot_by_client_request(
        self, *, doctor_id: str, patient_id: str, client_request_id: str
    ) -> DemoSnapshot | None:
        with Session(self.engine, expire_on_commit=False) as session:
            row = (
                session.execute(
                    select(DemoRunSnapshotRow)
                    .where(
                        DemoRunSnapshotRow.doctor_id == doctor_id,
                        DemoRunSnapshotRow.patient_id == patient_id,
                        DemoRunSnapshotRow.client_request_id == client_request_id,
                    )
                    .order_by(DemoRunSnapshotRow.updated_at.desc(), DemoRunSnapshotRow.run_id)
                )
                .scalars()
                .first()
            )
            return self._to_snapshot(row) if row is not None else None

    def list_snapshots(
        self,
        *,
        doctor_id: str,
        allowed_patient_ids: list[str],
        patient_id: str | None = None,
        status: str | None = None,
    ) -> list[DemoSnapshot]:
        if not allowed_patient_ids:
            return []
        with Session(self.engine, expire_on_commit=False) as session:
            stmt = select(DemoRunSnapshotRow).where(
                DemoRunSnapshotRow.doctor_id == doctor_id,
                DemoRunSnapshotRow.patient_id.in_(allowed_patient_ids),
            )
            if patient_id is not None:
                stmt = stmt.where(DemoRunSnapshotRow.patient_id == patient_id)
            if status is not None:
                stmt = stmt.where(DemoRunSnapshotRow.status == status)
            rows = session.execute(
                stmt.order_by(DemoRunSnapshotRow.updated_at.desc(), DemoRunSnapshotRow.run_id)
            ).scalars()
            return [self._to_snapshot(row) for row in rows]

    def get_decision(self, run_id: str) -> DemoDecisionRecord | None:
        with Session(self.engine, expire_on_commit=False) as session:
            row = session.execute(
                select(DemoApprovalDecisionRow).where(
                    DemoApprovalDecisionRow.workflow_run_id == run_id
                )
            ).scalar_one_or_none()
            return _decision_record(row) if row is not None else None

    def record_decision_phase_a(
        self,
        *,
        state: SharedGraphState,
        decision_id: str,
        decision: str,
        edited_summary: str | None,
        reason: str | None,
        doctor_id: str,
        decided_at: str,
        request_fingerprint: str,
        task_request: dict[str, Any],
        banner: str | None,
        dropped_claim_count: int,
        final_summary: str | None,
    ) -> tuple[DemoDecisionRecord, bool]:
        """Commit decision + ``finalizing`` (or ``completed`` on reject) atomically."""
        with _PROCESS_LOCK, Session(self.engine, expire_on_commit=False) as session:
            self._lock(session)
            try:
                existing_decision = session.execute(
                    select(DemoApprovalDecisionRow).where(
                        DemoApprovalDecisionRow.workflow_run_id == state.run_id
                    )
                ).scalar_one_or_none()
                if existing_decision is not None:
                    if (
                        existing_decision.request_fingerprint_sha256 == request_fingerprint
                        and existing_decision.doctor_id == doctor_id
                    ):
                        record = _decision_record(existing_decision)
                        session.rollback()
                        return record, True
                    session.rollback()
                    raise ApiError(
                        409,
                        ErrorCode.APPROVAL_CONFLICT,
                        "A different decision has already been recorded for this run.",
                    )

                snapshot = session.get(DemoRunSnapshotRow, state.run_id)
                if snapshot is None:
                    session.rollback()
                    raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
                if snapshot.status != "awaiting_decision":
                    session.rollback()
                    raise ApiError(
                        409,
                        ErrorCode.RUN_NOT_PAUSED,
                        "This run is not awaiting a doctor decision.",
                    )
                if snapshot.doctor_id != doctor_id:
                    session.rollback()
                    raise ApiError(403, ErrorCode.FORBIDDEN, "This run belongs to another doctor.")

                validated = SharedGraphState.revalidate(state)
                state_json = validated.model_dump_json()
                row = DemoApprovalDecisionRow(
                    decision_id=decision_id,
                    workflow_run_id=state.run_id,
                    patient_id=state.patient_id,
                    doctor_id=doctor_id,
                    decision=decision,
                    edited_summary=edited_summary,
                    reason=reason,
                    request_fingerprint_sha256=request_fingerprint,
                    task_request_json=json.dumps(
                        task_request, sort_keys=True, separators=(",", ":")
                    ),
                    decided_at=decided_at,
                )
                session.add(row)
                snapshot.status = validated.status.value
                snapshot.state_json = state_json
                snapshot.state_sha256 = _canonical_sha256(json.loads(state_json))
                snapshot.draft_extras_json = _encode_extras(
                    snapshot.draft_extras_json,
                    banner=banner,
                    dropped_claim_count=dropped_claim_count,
                )
                snapshot.final_summary = final_summary
                snapshot.updated_at = validated.updated_at
                record = _decision_record(row)
                session.commit()
                return record, False
            except BaseException:
                session.rollback()
                raise

    def finalize_phase_b(
        self,
        *,
        state: SharedGraphState,
        decision_row: DemoDecisionRecord,
        task_draft: TaskDraft | None,
        final_summary: str | None,
        created_at: str,
        banner: str | None,
        dropped_claim_count: int,
    ) -> list[DemoTaskRecord]:
        """Commit task + in-app notification + ``completed`` snapshot atomically."""
        with _PROCESS_LOCK, Session(self.engine, expire_on_commit=False) as session:
            self._lock(session)
            try:
                stored_decision = session.execute(
                    select(DemoApprovalDecisionRow).where(
                        DemoApprovalDecisionRow.workflow_run_id == state.run_id
                    )
                ).scalar_one_or_none()
                if (
                    stored_decision is None
                    or stored_decision.decision_id != decision_row.decision_id
                ):
                    session.rollback()
                    raise ApiError(
                        409,
                        ErrorCode.APPROVAL_REQUIRED,
                        "A committed doctor approval decision is required before finalizing.",
                    )
                if stored_decision.decision not in {"approve", "edit"}:
                    if task_draft is not None:
                        session.rollback()
                        raise ApiError(
                            409,
                            ErrorCode.APPROVAL_REQUIRED,
                            "A rejected run cannot create a follow-up task.",
                        )
                elif task_draft is not None:
                    existing_task = session.execute(
                        select(DemoFollowUpTaskRow).where(
                            DemoFollowUpTaskRow.action_key == task_draft.action_key
                        )
                    ).scalar_one_or_none()
                    if existing_task is None:
                        session.add(
                            DemoFollowUpTaskRow(
                                task_id=task_draft.task_id,
                                action_key=task_draft.action_key,
                                workflow_run_id=state.run_id,
                                decision_id=stored_decision.decision_id,
                                patient_id=state.patient_id,
                                doctor_id=stored_decision.doctor_id,
                                title=task_draft.title,
                                due_date=task_draft.due_date,
                                note=task_draft.note,
                                notification_text=task_draft.notification_text,
                                status="open",
                                created_at=created_at,
                                completed_at=None,
                            )
                        )
                        if task_draft.notification_text:
                            dedupe_key, notification_id = build_notification_identity(
                                stored_decision.decision_id
                            )
                            session.add(
                                DemoInAppNotificationRow(
                                    notification_id=notification_id,
                                    dedupe_key=dedupe_key,
                                    task_id=task_draft.task_id,
                                    patient_id=state.patient_id,
                                    text=task_draft.notification_text,
                                    created_at=created_at,
                                )
                            )
                    elif existing_task.decision_id != stored_decision.decision_id:
                        session.rollback()
                        raise ApiError(
                            409,
                            ErrorCode.IDEMPOTENCY_CONFLICT,
                            "Stored follow-up task identity conflicts with this decision.",
                        )

                snapshot = session.get(DemoRunSnapshotRow, state.run_id)
                if snapshot is None:
                    session.rollback()
                    raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
                validated = SharedGraphState.revalidate(state)
                state_json = validated.model_dump_json()
                snapshot.status = validated.status.value
                snapshot.state_json = state_json
                snapshot.state_sha256 = _canonical_sha256(json.loads(state_json))
                snapshot.draft_extras_json = _encode_extras(
                    snapshot.draft_extras_json,
                    banner=banner,
                    dropped_claim_count=dropped_claim_count,
                )
                snapshot.final_summary = final_summary
                snapshot.updated_at = validated.updated_at
                session.commit()
                tasks = list(
                    session.execute(
                        select(DemoFollowUpTaskRow)
                        .where(DemoFollowUpTaskRow.workflow_run_id == state.run_id)
                        .order_by(DemoFollowUpTaskRow.created_at, DemoFollowUpTaskRow.task_id)
                    ).scalars()
                )
                return [_task_record(task) for task in tasks]
            except BaseException:
                session.rollback()
                raise

    def list_tasks(
        self, *, allowed_patient_ids: list[str], status: str | None = None
    ) -> list[DemoTaskRecord]:
        if not allowed_patient_ids:
            return []
        with Session(self.engine, expire_on_commit=False) as session:
            stmt = select(DemoFollowUpTaskRow).where(
                DemoFollowUpTaskRow.patient_id.in_(allowed_patient_ids)
            )
            if status is not None:
                stmt = stmt.where(DemoFollowUpTaskRow.status == status)
            rows = session.execute(
                stmt.order_by(DemoFollowUpTaskRow.created_at.desc(), DemoFollowUpTaskRow.task_id)
            ).scalars()
            return [_task_record(row) for row in rows]

    def get_task(self, task_id: str) -> DemoTaskRecord | None:
        with Session(self.engine, expire_on_commit=False) as session:
            row = session.get(DemoFollowUpTaskRow, task_id)
            return _task_record(row) if row is not None else None

    def complete_task(self, task_id: str, *, completed_at: str) -> DemoTaskRecord | None:
        with _PROCESS_LOCK, Session(self.engine, expire_on_commit=False) as session:
            self._lock(session)
            try:
                row = session.get(DemoFollowUpTaskRow, task_id)
                if row is None:
                    session.rollback()
                    return None
                if row.status != "completed":
                    row.status = "completed"
                    row.completed_at = completed_at
                    session.flush()
                record = _task_record(row)
                session.commit()
                return record
            except BaseException:
                session.rollback()
                raise


__all__ = [
    "DEFAULT_TASK_NOTE",
    "DEFAULT_TASK_TITLE",
    "DEMO_STORE_SCHEMA_VERSION",
    "DEMO_TASK_NAMESPACE",
    "DemoApprovalDecisionRow",
    "DemoBase",
    "DemoDecisionRecord",
    "DemoFollowUpTaskRow",
    "DemoInAppNotificationRow",
    "DemoRunSnapshotRow",
    "DemoSnapshot",
    "DemoStore",
    "DemoTaskRecord",
    "assert_isolated_from_app_db",
    "build_notification_identity",
    "build_task_identity",
    "decision_fingerprint",
]
