"""P5-F0: server-owned run identity and auditable selected-source manifest.

The *only* operation here is a local database foundation insert. It never
executes a graph, resolves VI-002, evaluates DR flags or calls an LLM.
All source IDs are untrusted selectors until validated against stored
authenticated doctor/assigned-patient context. NOT FOR CLINICAL USE.

Preventive write fencing (owner authorization
``OWNER-AUTHORIZE-P5-F0-PREVENTIVE-FENCING``, PR #49 comment ``7444191630``)
replaces the earlier "reads first, insert later" shape, which let a sibling
demo reset or a sibling session revocation commit inside the window between
F0's authority reads and F0's first ``INSERT``:

``F0-A`` — **clean transaction entry.** A caller-owned transaction (including
a read-autobegin transaction created merely by loading an expired ORM
attribute), a nested transaction, or any pending insert/update/delete is
refused with neutral ``400 E_VALIDATION`` **before** the session is touched:
nothing is committed, rolled back, flushed or otherwise altered on that path.

``F0-B`` — **writer serialization.** A real SQLite ``BEGIN IMMEDIATE`` is
issued on the session's own connection *before* any persisted authority,
patient, selection, lineage, idempotency or manifest read, so the checks and
the subsequent inserts share one database connection and one write
transaction. SQLAlchemy's logical autobegin is not a writer lock; the DBAPI
connection is verified to hold a real transaction after ``BEGIN IMMEDIATE``.
Stale identity-map instances are expired under the lock.

``F0-C`` — **separate authentication and historical evaluation clocks.**
``auth_clock`` is a zero-argument callable (``app.core.clock.utc_now`` in
production, :data:`PRODUCTION_AUTH_CLOCK`) sampled **exactly once**, strictly
after the writer lock is held and before any authority read. ``as_of_utc``
stays the historical evaluation clock: it is what gets persisted to
``workflow_run.as_of_utc``/``started_at``/``updated_at``, what the audit event
records, and what idempotent replay compares. A historical ``as_of_utc`` can
never authenticate a present-day session.

``F0-D`` — **live authority and source checks under that same lock**: stored
session belongs to the principal and is unrevoked inside
``created_at <= auth_clock < expires_at``, stored user exists/active/is a
doctor, the principal's claimed authority matches the stored authority, the
patient is still assigned to that doctor and still synthetic, and the selected
sources plus recovered lineage remain valid.

``F0-E`` — **atomic persistence and ownership.** The caller still owns commit
and rollback on success: F0 never commits. On any failure F0 rolls back only
the transaction it established after clean entry, leaving no partial run,
manifest, omission, audit event or held writer lock.

``F0-F`` — **lock contention.** Only verified SQLite ``SQLITE_BUSY`` /
``SQLITE_LOCKED`` conditions become ``503 E_DATABASE_BUSY`` with
``Retry-After: 1``; missing-schema, I/O, readonly, corruption and other
``OperationalError`` instances propagate unchanged. No B5 source is modified
and no shared contention helper is introduced.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy import Engine, inspect, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.clock import format_utc, parse_utc, to_utc, utc_now
from app.core.enums import MAPPING_VERSION, AuditOutcome, Role
from app.core.errors import ApiError, ErrorCode
from app.core.policies import Principal, require_assigned_patient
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
    new_uuid,
)
from app.services.audit import append_audit_event
from app.services.p4_recovery_selection_candidate import (
    CandidateDoctorOmission,
    inspect_offline_recovery_selection,
)

WORKFLOW_VERSION = "1.0.0"
STATE_SCHEMA_VERSION = "1.0.0"
POLICY_REFERENCE_VERSION = "demo-policy-1.1.0"
MAX_SELECTED_OBSERVATIONS = 20
MAX_REQUEST_ID_LENGTH = 64
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
OMISSION_REASON = "selected_separate_recovery_source"

#: Typed zero-argument live authentication-clock callable (``F0-C``). It MUST
#: return a timezone-aware ``datetime``, is sampled exactly once after the
#: writer lock is held, and is never a historical evaluation clock.
AuthClockCallable = Callable[[], datetime]

#: Production provider for :data:`AuthClockCallable`. The only permitted
#: wall-clock source is ``app.core.clock.utc_now`` (``AGENTS.md`` §3.2);
#: tests inject a deterministic provider instead.
PRODUCTION_AUTH_CLOCK: AuthClockCallable = utc_now

#: Neutral detail for the explicitly authorized ``F0-A`` clean-session refusal.
CLEAN_SESSION_DETAIL = "A run foundation requires a clean session with no active transaction."

#: Neutral detail for an invalid/naive/missing authentication clock (``F0-C``).
AUTH_CLOCK_DETAIL = "Aware authentication clock required."

#: Neutral detail for ``503 E_DATABASE_BUSY`` (``F0-F``).
DATABASE_BUSY_DETAIL = "The database is temporarily busy; retry shortly."

#: ``Retry-After`` value emitted with ``503 E_DATABASE_BUSY``.
DATABASE_BUSY_RETRY_AFTER_SECONDS = "1"

#: The writer-lock statement (``F0-B``). ``BEGIN IMMEDIATE`` takes SQLite's
#: RESERVED write lock at once, so no sibling writer can commit between F0's
#: authority reads and F0's inserts.
_WRITER_LOCK_STATEMENT = "BEGIN IMMEDIATE"

#: Fallback for the stdlib sentinel ``sqlite3.LEGACY_TRANSACTION_CONTROL``
#: (``-1``), so the driver-mode guard degrades honestly on interpreters that do
#: not expose the symbol instead of asserting a specific Python version.
_LEGACY_TRANSACTION_CONTROL = -1

#: Every mapped class F0 touches **directly or transitively**, reconstructed from
#: the real call graph rather than from F0's own imports. Each one must resolve to
#: the same single supported Engine, so no statement — read, write or flush — can
#: escape to a second connection via per-mapper or table binds.
#:
#: ``create_run_foundation`` -> ``inspect_offline_recovery_selection``
#: -> ``inspect_selected_document_verification`` -> ``_decision_matches``
#: performs mapped queries against ``ExtractedFact`` and ``FactVerification``;
#: ``create_run_foundation`` -> ``append_audit_event`` both SELECTs and flushes
#: ``AuditEvent``. Those three are the transitive tail and used to be omitted,
#: which let a second engine serve source-verification and audit work while F0
#: believed it held one connection.
#:
#: The inventory is guarded by
#: ``test_f0_mapped_class_inventory_covers_the_transitive_access_set``, which
#: re-derives it from the service sources, so a future edit to the chain fails
#: loudly instead of silently narrowing the guarantee again.
_F0_MAPPED_CLASSES: tuple[type[object], ...] = (
    # F0 direct: stored authority, assignment and selection.
    UserSession,
    User,
    Patient,
    Document,
    Observation,
    VerificationIssue,
    # F0 direct: run persistence and the immutable selected-source manifest.
    WorkflowRun,
    RunSelectedDocument,
    RunSelectedObservation,
    RunSourceOmission,
    # Transitive via inspect_offline_recovery_selection ->
    # inspect_selected_document_verification -> _decision_matches.
    ExtractedFact,
    FactVerification,
    # Transitive via append_audit_event (SELECT + add + flush).
    AuditEvent,
)

#: Primary SQLite result codes for lock contention (RFC / sqlite3 C API):
#: 5 = ``SQLITE_BUSY`` (extended 261/517/773), 6 = ``SQLITE_LOCKED`` (262).
_SQLITE_LOCK_PRIMARY_CODES: frozenset[int] = frozenset({5, 6})

#: Closed set of SQLite contention messages, used only when the driver does not
#: expose an integer ``sqlite_errorcode``.
_SQLITE_LOCK_MESSAGE_PREFIXES: tuple[str, ...] = (
    "database is locked",
    "database table is locked",
    "database schema is locked",
)


@dataclass(frozen=True, slots=True)
class RunFoundationReceipt:
    """Receipt only: no real verification gate or run execution is claimed."""

    run_id: str
    thread_id: str
    patient_id: str
    doctor_id: str
    document_ids: tuple[str, ...]
    observation_ids: tuple[str, ...]
    omission_document_ids: tuple[str, ...]
    status: Literal["queued"]
    replayed: bool
    run_gate_status: Literal["unavailable"] = field(default="unavailable", init=False)
    run_gate_completed: bool = field(default=False, init=False)
    runtime_evaluable: bool = field(default=False, init=False)


def _canonical_ids(value: object, max_size: int, label: str) -> tuple[str, ...]:
    if (
        not isinstance(value, tuple)
        or len(value) > max_size
        or any(not isinstance(item, str) or not item.strip() for item in value)
        or len(set(value)) != len(value)
    ):
        raise ApiError(400, ErrorCode.VALIDATION, f"Invalid {label} selection.")
    return tuple(sorted(value))


def _request_key(
    *,
    patient_id: str,
    document_ids: tuple[str, ...],
    observation_ids: tuple[str, ...],
    client_request_id: str,
) -> str:
    """State contract §7: only stable input identifiers enter the start key."""
    parts = (
        patient_id,
        WORKFLOW_VERSION,
        ",".join(document_ids),
        ",".join(observation_ids),
        client_request_id,
    )
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _receipt(
    run: WorkflowRun,
    *,
    document_ids: tuple[str, ...],
    observation_ids: tuple[str, ...],
    omitted_ids: tuple[str, ...],
    replayed: bool,
) -> RunFoundationReceipt:
    # F0 has only queued runs; any later lifecycle needs a separately
    # ratified P5 implementation and may not be called through this starter.
    if run.status != "queued":
        raise ApiError(409, ErrorCode.IDEMPOTENCY_CONFLICT, "Run is no longer in F0 scope.")
    return RunFoundationReceipt(
        run_id=run.id,
        thread_id=run.id,
        patient_id=run.patient_id,
        doctor_id=run.doctor_id,
        document_ids=document_ids,
        observation_ids=observation_ids,
        omission_document_ids=omitted_ids,
        status="queued",
        replayed=replayed,
    )


def _database_busy_error() -> ApiError:
    """Return the typed ``503 E_DATABASE_BUSY`` error with ``Retry-After: 1``."""
    return ApiError(
        503,
        ErrorCode.DATABASE_BUSY,
        DATABASE_BUSY_DETAIL,
        headers={"Retry-After": DATABASE_BUSY_RETRY_AFTER_SECONDS},
    )


def _is_sqlite_lock_contention(error: OperationalError) -> bool:
    """Return ``True`` strictly for verified SQLite lock contention.

    Missing-schema, I/O, readonly, disk-full and corruption
    ``OperationalError`` instances return ``False`` so they propagate instead
    of being masked as ``503 E_DATABASE_BUSY``. Classification follows the
    semantics already accepted for B5-core (primary result code ``5``/``6``
    when the driver exposes ``sqlite_errorcode``, otherwise a closed set of
    message prefixes).
    """
    orig = error.orig
    if orig is None:
        return False

    error_code = getattr(orig, "sqlite_errorcode", None)
    if isinstance(error_code, int) and not isinstance(error_code, bool):
        return (error_code & 0xFF) in _SQLITE_LOCK_PRIMARY_CODES

    message = str(orig).strip().lower()
    return any(message.startswith(prefix) for prefix in _SQLITE_LOCK_MESSAGE_PREFIXES)


def _require_supported_ownership(db: Session) -> None:
    """``F0-A``/``F0-B``: prove F0 can own *all* of ``db``'s connections first.

    This gate runs before ``db.connection()`` and before any statement, because
    reaching for a connection is itself what adopts caller-owned state: a
    ``Session`` built around an externally owned ``Connection`` that already
    holds a transaction reports ``in_transaction() == False``, and the first
    ``db.connection()`` silently *joins* that external transaction. A later
    ``db.rollback()`` on such a session would then roll back the caller's
    transaction (measured: the caller's durable sentinel insert is destroyed),
    which F0 must never do.

    Only ``get_bind()`` is consulted. Unlike ``db.connection()`` it resolves the
    configured bind without adopting anything: on an externally bound session it
    returns the caller's ``Connection`` while the external transaction stays
    untouched. The supported ownership is therefore exactly one plain
    :class:`~sqlalchemy.engine.Engine` that

    - is SQLite (the only supported backend, ``ADR-0003``),
    - routes every persisted reader and writer, including every mapped class
      F0 touches (:data:`_F0_MAPPED_CLASSES`), multi-bind ``Session``-level
      binds and per-mapper bind resolution — so no statement can escape to a
      second connection,
    - does not commit on pool return, because that would make an abandoned
      transaction durable behind both the caller's and F0's back,
    - can express a tracked autobegin transaction the caller can still commit
      or roll back.

    Everything else is refused with the neutral clean-session error instead of
    being accepted as an unfenced or caller-destroying arrangement. The driver's
    transaction control is checked separately on the connection, in
    :func:`_require_supported_driver`.

    **Scope of the supported Session boundary.** This gate makes the *configured
    binding arrangement* of a trusted internal :class:`~sqlalchemy.orm.Session`
    provably single-connection. It deliberately does not, and cannot, defend
    against arbitrary trusted Python code inside the process: a caller that
    monkey-patches ``Session.get_bind``/``Session.connection``, registers engine
    or connection ``event`` hooks that redirect statements, substitutes a custom
    ``Session`` subclass or a custom ``Session``-level connection provider, or
    wraps a dishonest ``Connection`` is outside the supported contract and
    outside F0's threat model. Those are not configurations the repository
    factory can produce, and the repository factory is used unmodified.
    """
    bind = db.get_bind()
    if not isinstance(bind, Engine):
        # Externally owned Connection (or a custom Connection provider): F0
        # cannot prove it created — or may end — that transaction.
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)
    if bind.dialect.name != "sqlite":
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)

    # Single-connection guarantee, at both levels SQLAlchemy resolves a bind
    # from: ``clause`` (the ``Table`` a Core statement names) and ``mapper``
    # (the mapped class an ORM query or a flush persister names). Checking only
    # the mapper would leave a table-level binding able to divert a statement;
    # checking only the clause would leave a mapper-level binding able to divert
    # a flush. ``get_bind`` is still the public resolver in both cases.
    if db.get_bind() is not bind:
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)
    for mapped_class in _F0_MAPPED_CLASSES:
        if db.get_bind(mapper=inspect(mapped_class)) is not bind:
            raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)
        if db.get_bind(clause=mapped_class.__table__) is not bind:
            raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)

    # The pool must not *commit* caller work behind the session's back. The
    # repository default (reset rollback) is safe: a rollback on return can only
    # discard, never silently persist, work F0 left for its caller to commit.
    # ``pool_reset_on_return="commit"`` would turn an abandoned transaction
    # durable, so it is refused.
    #
    # Justification for the one private read here: SQLAlchemy 2.1 renders the
    # reset style only on ``Pool._reset_on_return`` (no public accessor exists),
    # and it is normalised to an enum member whose *name* is stable across the
    # 2.0/2.1 spellings (``False`` and ``None`` both become ``reset_none``).
    # The read is presence-tolerant: if a future release moves the attribute,
    # the check degrades to "no commit-on-return detected" rather than raising
    # ``AttributeError`` inside a request path.
    reset_style = getattr(bind.pool, "_reset_on_return", None)
    if getattr(reset_style, "name", reset_style) == "reset_commit":
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)

    # ``Session(autobegin=False)`` cannot express the tracked single
    # transaction this contract requires.
    if db.autobegin is not True:
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)


def _require_clean_entry(db: Session) -> None:
    """``F0-A``: refuse caller-owned transaction state without altering it.

    Only in-memory session state is inspected, so a refusal cannot commit,
    roll back, flush or otherwise touch the caller's transaction. Read
    transactions are included: under ``pysqlite``'s default deferred mode a
    plain ``SELECT`` autobegins a transaction, and entering F0 inside it would
    put the persisted authority reads back in front of the writer lock.
    """
    if db.new or db.dirty or db.deleted:
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)
    if db.in_nested_transaction() or db.in_transaction():
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)


def _require_supported_driver(connection: Connection) -> None:
    """``F0-B``/``F0-F``: the driver must give us a real, endable transaction.

    Checked on the connection *after* the ownership gate proved it belongs to
    F0's single supported Engine, and before ``BEGIN IMMEDIATE``:

    - the DBAPI connection must not already be in a transaction, otherwise F0
      would be writing inside someone else's, and
    - the driver must still be in SQLAlchemy's legacy transaction control
      (``sqlite3.Connection.autocommit is sqlite3.LEGACY_TRANSACTION_CONTROL``,
      the default). Python 3.12 added explicit ``autocommit`` modes in which the
      driver opens and closes transactions on its own schedule; under those,
      an explicit ``BEGIN IMMEDIATE`` is not a transaction whose lifetime this
      contract controls, so the caller-owned commit / F0-owned rollback
      guarantees cannot be proven. They are refused.

    The guard is deliberately *capability*-based, not version-based: it reads
    the attribute when the interpreter exposes it and otherwise behaves exactly
    as for legacy control. That keeps interpreters before 3.12 (where
    ``Connection.autocommit`` does not exist) working on their measured
    behaviour instead of asserting a Python version.

    ``isolation_level`` is intentionally *not* restricted. Measured on this
    repository's SQLAlchemy/pysqlite: ``isolation_level=None``,
    ``isolation_level="AUTOCOMMIT"`` and ``isolation_level="SERIALIZABLE"`` all
    accept ``BEGIN IMMEDIATE``, report ``in_transaction`` truthfully, and leave
    a transaction that ``Session.commit()`` ends — so they are supported and are
    covered by ``test_f0_supported_driver_modes_keep_caller_commit_and_rollback``.
    """
    dbapi_connection = connection.connection.dbapi_connection
    if dbapi_connection is None or getattr(dbapi_connection, "in_transaction", None) is not False:
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)
    legacy_control = getattr(sqlite3, "LEGACY_TRANSACTION_CONTROL", _LEGACY_TRANSACTION_CONTROL)
    dbapi_autocommit = getattr(dbapi_connection, "autocommit", legacy_control)
    if dbapi_autocommit != legacy_control:
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)


def _acquire_writer_lock(db: Session) -> None:
    """``F0-B``: take SQLite's real write lock before any persisted read.

    Ownership was already proven by :func:`_require_supported_ownership`, so the
    connection opened here belongs to F0's single supported Engine. The
    statement runs on the session's own connection, and every later ORM read and
    write of this call is bound to the same Engine and therefore the same
    connection and transaction.
    """
    connection = db.connection()
    dbapi_connection = connection.connection.dbapi_connection
    connection.exec_driver_sql(_WRITER_LOCK_STATEMENT)
    if getattr(dbapi_connection, "in_transaction", None) is not True:
        # ``BEGIN IMMEDIATE`` did not produce a real driver transaction, so the
        # serialization guarantee cannot be claimed.
        raise ApiError(400, ErrorCode.VALIDATION, CLEAN_SESSION_DETAIL)


def _sample_auth_clock(auth_clock: AuthClockCallable) -> datetime:
    """``F0-C``: sample the live authentication instant exactly once."""
    if not callable(auth_clock):
        raise ApiError(400, ErrorCode.VALIDATION, AUTH_CLOCK_DETAIL)
    try:
        return to_utc(auth_clock())
    except (TypeError, ValueError, AttributeError):
        raise ApiError(400, ErrorCode.VALIDATION, AUTH_CLOCK_DETAIL) from None


def _require_stored_session() -> ApiError:
    """Neutral refusal for a missing, revoked or out-of-window session."""
    return ApiError(403, ErrorCode.FORBIDDEN, "Active stored session required.")


def _authorize_locked(
    db: Session,
    *,
    principal: Principal,
    authentication_clock: datetime,
    patient_id: str,
) -> None:
    """``F0-D``: live stored authority and patient scope, inside the lock.

    Reads use ``populate_existing`` so a stale identity-map instance cannot
    satisfy the check. No ``last_used_at`` write is performed: a refusal
    leaves the database exactly as it was, and no raw token or patient data is
    logged or echoed.
    """
    session = db.execute(
        select(UserSession)
        .where(
            UserSession.id == principal.session_id,
            UserSession.user_id == principal.user_id,
        )
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if session is None or session.revoked_at is not None:
        raise _require_stored_session()
    try:
        created_at = parse_utc(session.created_at)
        expires_at = parse_utc(session.expires_at)
    except (TypeError, ValueError, AttributeError):
        raise _require_stored_session() from None
    if not created_at <= authentication_clock < expires_at:
        raise _require_stored_session()

    user = db.execute(
        select(User).where(User.id == session.user_id).execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if user is None or user.role != Role.DOCTOR.value or user.is_active != 1:
        raise ApiError(403, ErrorCode.FORBIDDEN, "Stored doctor account required.")
    if principal.role is not Role.DOCTOR:
        raise ApiError(
            403,
            ErrorCode.FORBIDDEN,
            "This operation is not available for the current role.",
        )

    patient = db.execute(
        select(Patient).where(Patient.id == patient_id).execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if patient is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Patient unavailable.")
    require_assigned_patient(principal, assigned_doctor_id=patient.assigned_doctor_id)
    if patient.data_source != "synthetic_fixture":
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only synthetic patients supported.")


def _persist_locked(
    db: Session,
    *,
    principal: Principal,
    patient_id: str,
    chosen_docs: tuple[str, ...],
    chosen_obs: tuple[str, ...],
    omissions: tuple[CandidateDoctorOmission, ...],
    client_request_id: str,
    authentication_clock: datetime,
    clock: datetime,
    timestamp: str,
) -> RunFoundationReceipt:
    """``F0-D``/``F0-E``: read, validate and insert inside the held write lock.

    ``authentication_clock`` is the live instant sampled after lock
    acquisition; ``clock``/``timestamp`` remain the historical evaluation
    clock for persistence, audit and idempotency.
    """
    with db.no_autoflush:
        # The P4 R21 inspector authenticates the persisted doctor session with
        # its ``as_of_utc`` argument: that parameter is used *only* for the
        # stored session window (verified against the accepted source), so it
        # receives the sampled live authentication instant, never the
        # historical evaluation clock. Historical F0 semantics are carried by
        # ``clock``/``timestamp`` below.
        inspected = inspect_offline_recovery_selection(
            db,
            principal=principal,
            patient_id=patient_id,
            selected_document_ids=chosen_docs,
            omission_proposals=omissions,
            as_of_utc=authentication_clock,
        )
        if not inspected.offline_selection_shape_valid:
            raise ApiError(409, ErrorCode.VALIDATION, "Selected sources require review.")

        # Nothing from client-provided identifiers may be trusted as evidence.
        documents = {
            row.id: row
            for row in db.execute(
                select(Document).where(
                    Document.patient_id == patient_id,
                    Document.id.in_(chosen_docs),
                )
            ).scalars()
        }
        observations = (
            {
                row.id: row
                for row in db.execute(
                    select(Observation).where(
                        Observation.patient_id == patient_id,
                        Observation.id.in_(chosen_obs),
                    )
                ).scalars()
            }
            if chosen_obs
            else {}
        )
        if len(documents) != len(chosen_docs) or len(observations) != len(chosen_obs):
            raise ApiError(404, ErrorCode.NOT_FOUND, "Selected patient sources unavailable.")

        omitted = tuple(sorted(item.terminal_document_id for item in inspected.omission_proposals))
        history: dict[str, tuple[Document, VerificationIssue]] = {}
        for document_id in omitted:
            parent = db.execute(
                select(Document).where(
                    Document.id == document_id,
                    Document.patient_id == patient_id,
                )
            ).scalar_one_or_none()
            issues = list(
                db.execute(
                    select(VerificationIssue).where(
                        VerificationIssue.document_id == document_id,
                        VerificationIssue.patient_id == patient_id,
                        VerificationIssue.issue_type == "VI-002",
                    )
                ).scalars()
            )
            if (
                parent is None
                or len(issues) != 1
                or issues[0].state != "open"
                or issues[0].blocking != 1
            ):
                raise ApiError(409, ErrorCode.VALIDATION, "Historical omission cannot be audited.")
            history[document_id] = (parent, issues[0])

        key = _request_key(
            patient_id=patient_id,
            document_ids=chosen_docs,
            observation_ids=chosen_obs,
            client_request_id=client_request_id,
        )
        previous = db.execute(
            select(WorkflowRun).where(WorkflowRun.idempotency_key == key)
        ).scalar_one_or_none()
        if previous is not None:
            # A replay can never adopt a different doctor, clock, version,
            # omission decision, or a partially persisted manifest.
            docs_saved = set(
                db.execute(
                    select(RunSelectedDocument.document_id).where(
                        RunSelectedDocument.workflow_run_id == previous.id
                    )
                ).scalars()
            )
            obs_saved = set(
                db.execute(
                    select(RunSelectedObservation.observation_id).where(
                        RunSelectedObservation.workflow_run_id == previous.id
                    )
                ).scalars()
            )
            omissions_saved = set(
                db.execute(
                    select(RunSourceOmission.document_id).where(
                        RunSourceOmission.workflow_run_id == previous.id
                    )
                ).scalars()
            )
            if (
                previous.doctor_id != principal.user_id
                or previous.patient_id != patient_id
                or previous.as_of_utc != timestamp
                or previous.policy_version != POLICY_REFERENCE_VERSION
                or previous.mapping_version != MAPPING_VERSION
                or docs_saved != set(chosen_docs)
                or obs_saved != set(chosen_obs)
                or omissions_saved != set(omitted)
            ):
                raise ApiError(
                    409,
                    ErrorCode.IDEMPOTENCY_CONFLICT,
                    "Run request conflicts with saved selection.",
                )
            return _receipt(
                previous,
                document_ids=chosen_docs,
                observation_ids=chosen_obs,
                omitted_ids=omitted,
                replayed=True,
            )

    run = WorkflowRun(
        id=new_uuid(),
        patient_id=patient_id,
        doctor_id=principal.user_id,
        workflow_version=WORKFLOW_VERSION,
        state_schema_version=STATE_SCHEMA_VERSION,
        policy_version=POLICY_REFERENCE_VERSION,
        as_of_utc=timestamp,
        status="queued",
        idempotency_key=key,
        mapping_version=MAPPING_VERSION,
        started_at=timestamp,
        updated_at=timestamp,
    )
    db.add(run)
    db.flush()

    for doc_id in chosen_docs:
        doc = documents[doc_id]
        db.add(
            RunSelectedDocument(
                workflow_run_id=run.id,
                document_id=doc_id,
                source_sha256=doc.sha256,
                source_status=doc.extraction_status,
                created_at=timestamp,
            )
        )
    for obs_id in chosen_obs:
        obs = observations[obs_id]
        db.add(
            RunSelectedObservation(
                workflow_run_id=run.id,
                observation_id=obs_id,
                observation_created_at=obs.created_at,
                trust_level=obs.trust_level,
                source_fact_id=obs.source_fact_id,
                created_at=timestamp,
            )
        )
    for doc_id in omitted:
        parent, issue = history[doc_id]
        db.add(
            RunSourceOmission(
                workflow_run_id=run.id,
                document_id=doc_id,
                vi002_issue_id=issue.id,
                doctor_id=principal.user_id,
                reason_code=OMISSION_REASON,
                source_sha256=parent.sha256,
                created_at=timestamp,
            )
        )
    db.flush()

    # One atomic app-DB transaction with the authoritative run + manifest.
    # Audit details are enum-like, never document text, OCR snippets or PHI.
    append_audit_event(
        db,
        event_type="workflow.run.started",
        actor_type=principal.actor_type,
        actor_id=principal.user_id,
        outcome=AuditOutcome.OK,
        request_id=client_request_id,
        now=clock,
        patient_id=patient_id,
        workflow_run_id=run.id,
        subject_type="workflow_run",
        subject_id=run.id,
        detail_fragments=("phase=p5-f0", "gate=unavailable"),
    )
    return _receipt(
        run,
        document_ids=chosen_docs,
        observation_ids=chosen_obs,
        omitted_ids=omitted,
        replayed=False,
    )


def create_run_foundation(
    db: Session,
    *,
    principal: Principal,
    patient_id: str,
    document_ids: tuple[str, ...],
    observation_ids: tuple[str, ...],
    omissions: tuple[CandidateDoctorOmission, ...],
    client_request_id: str,
    as_of_utc: datetime,
    auth_clock: AuthClockCallable,
) -> RunFoundationReceipt:
    """Persist the first honest run with doctor-authored source selection.

    Caller owns the transaction (commit or rollback). A clean session is
    mandatory — an active transaction (including a read-autobegin one) or any
    pending ORM change is refused without touching caller-owned state — and
    the SQLite writer lock is taken **before** the persisted authority and
    source reads, so a sibling reset or revocation cannot interleave between
    validation and persistence.

    ``as_of_utc`` is the historical evaluation clock (persisted, audited and
    compared for idempotency). ``auth_clock`` is the separate live
    authentication clock: a zero-argument callable returning a timezone-aware
    ``datetime`` (``app.core.clock.utc_now`` in production), sampled exactly
    once after the writer lock is held and before any authority read.

    The P4 R21 inspector still runs before any F0 write and authenticates the
    persisted doctor session/assignment and full recovery chain. Its result
    remains a shape check, not a run gate.

    Raises:
        ApiError: ``400 E_VALIDATION`` for a caller-owned/pending transaction
            state, an invalid request identifier, an invalid selection, an
            invalid historical or authentication clock, or an ownership
            arrangement that cannot honour the writer lock; ``403``/``404``
            for neutral authority, scope and patient refusals; ``409`` for
            selection/idempotency conflicts; or ``503 E_DATABASE_BUSY`` (with
            ``Retry-After: 1``) strictly on verified SQLite lock contention,
            which never samples ``auth_clock``.
    """
    # --- F0-A: ownership + clean transaction entry (no database access yet) --
    _require_supported_ownership(db)
    _require_clean_entry(db)
    if not isinstance(client_request_id, str) or not _REQUEST_ID.fullmatch(client_request_id):
        raise ApiError(400, ErrorCode.VALIDATION, "Invalid client request identifier.")
    if not isinstance(principal, Principal):
        raise ApiError(403, ErrorCode.FORBIDDEN, "Authenticated doctor required.")
    chosen_docs = _canonical_ids(document_ids, 5, "document")
    chosen_obs = _canonical_ids(observation_ids, MAX_SELECTED_OBSERVATIONS, "observation")
    if not isinstance(patient_id, str) or not patient_id.strip():
        raise ApiError(400, ErrorCode.VALIDATION, "Patient scope required.")
    try:
        clock = to_utc(as_of_utc)
        timestamp = format_utc(clock)
    except (TypeError, ValueError, AttributeError):
        raise ApiError(400, ErrorCode.VALIDATION, "Aware evaluation clock required.") from None
    if not callable(auth_clock):
        raise ApiError(400, ErrorCode.VALIDATION, AUTH_CLOCK_DETAIL)

    # --- F0-B/C/D/E: locked, clocked, live-validated and atomic --------------
    try:
        _require_supported_driver(db.connection())
        _acquire_writer_lock(db)
        # Sampled once, after the lock and before any authority read.
        authentication_clock = _sample_auth_clock(auth_clock)
        # Drop cached identity-map instances so live DB state drives the checks.
        db.expire_all()
        _authorize_locked(
            db,
            principal=principal,
            authentication_clock=authentication_clock,
            patient_id=patient_id,
        )
        receipt = _persist_locked(
            db,
            principal=principal,
            patient_id=patient_id,
            chosen_docs=chosen_docs,
            chosen_obs=chosen_obs,
            omissions=omissions,
            client_request_id=client_request_id,
            authentication_clock=authentication_clock,
            clock=clock,
            timestamp=timestamp,
        )
    except OperationalError as error:
        # Roll back only the transaction F0 established (the entry gate proved
        # the caller had none), then map verified contention only.
        db.rollback()
        if _is_sqlite_lock_contention(error):
            raise _database_busy_error() from error
        raise
    except BaseException:
        db.rollback()
        raise
    return receipt


__all__ = [
    "AUTH_CLOCK_DETAIL",
    "CLEAN_SESSION_DETAIL",
    "DATABASE_BUSY_DETAIL",
    "DATABASE_BUSY_RETRY_AFTER_SECONDS",
    "PRODUCTION_AUTH_CLOCK",
    "AuthClockCallable",
    "RunFoundationReceipt",
    "create_run_foundation",
]
