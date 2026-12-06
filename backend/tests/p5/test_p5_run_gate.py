"""P5-F1 synthetic evidence-gate integration tests; never clinical verification."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.core.enums import Role
from app.core.errors import ApiError, ErrorCode
from app.core.paths import REPO_ROOT
from app.core.policies import Principal
from app.db.models import (
    Document,
    ExtractedFact,
    FactVerification,
    Observation,
    Patient,
    RunGateBlocker,
    RunGateEvaluation,
    User,
    UserSession,
    VerificationIssue,
    WorkflowRun,
)
from app.services.p4_rb3_review_persistence import persist_run_review_items
from app.services.p4_recovery_selection_candidate import CandidateDoctorOmission
from app.services.p4_run_bound_preview import build_p4_run_bound_review_input_preview
from app.services.p5_evidence_bridge import build_run_evaluable_review_evidence
from app.services.p5_run_foundation import create_run_foundation
from app.services.p5_run_gate import (
    RunGateOverflowRefusal,
    RunGateReceipt,
    evaluate_run_verification_gate,
    inspect_current_run_gate_locked,
)
from app.services.seed import seed_demo_data

CLOCK = datetime(2026, 11, 14, 12, tzinfo=UTC)
#: Live authentication clock injected into F0 (``F0-C``), distinct from the
#: historical evaluation clock ``CLOCK``.
AUTH_CLOCK = CLOCK + timedelta(minutes=10)


def _clean_boundary(db: Session) -> None:
    """Deliberately end a fixture read transaction before calling F0 (``F0-A``).

    F0 acquires SQLite's writer lock itself, so it refuses a session that
    already holds a transaction (including a read-autobegin transaction from a
    fixture ``SELECT``). Pending fixture writes are asserted absent, never
    flushed; only a read transaction is ended here.
    """
    assert not (db.new or db.dirty or db.deleted), "setup left pending ORM changes"
    if db.in_transaction():
        db.rollback()


AT = "2026-06-14T08:00:00Z"
REASON = "selected_separate_recovery_source"


@pytest.fixture()
def scoped(engine):
    with Session(engine) as db:
        seed_phrase = "-".join(("synthetic", "f1", "fixture", "only"))
        seed_demo_data(db, password=seed_phrase, now=CLOCK, iterations=1000)
        db.commit()
        patient = db.execute(
            select(Patient).where(Patient.external_ref == "DEMO-A-001")
        ).scalar_one()
        user = db.execute(select(User).where(User.username == "demo_doctor")).scalar_one()
        session = UserSession(
            id="a1111111-1111-4111-8111-111111111111",
            user_id=user.id,
            token_sha256=hashlib.sha256(b"f1-synthetic-session").hexdigest(),
            created_at="2026-11-01T00:00:00Z",
            expires_at="2026-12-01T00:00:00Z",
        )
        db.add(session)
        db.commit()
        doctor = Principal(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            role=Role(user.role),
            patient_id=user.patient_id,
            session_id=session.id,
        )
        yield db, patient.id, doctor


def _doc(
    db: Session,
    patient_id: str,
    root: Path,
    label: str,
    *,
    parent: Document | None = None,
    rejected: bool = False,
) -> Document:
    patient = db.get(Patient, patient_id)
    assert patient is not None
    raw = f"F1 synthetic PDF fixture {label}".encode()
    name = f"synthetic-{label}.pdf"
    (root / name).write_bytes(raw)
    doc = Document(
        patient_id=patient_id,
        uploaded_by_user_id=patient.assigned_doctor_id,
        original_filename=name,
        stored_path=name,
        mime_type="application/pdf",
        sha256=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
        extraction_status="failed" if rejected else "verified",
        failure_code="measurement_rejected" if rejected else None,
        document_patient_ref=patient.external_ref,
        document_patient_refs=f'["{patient.external_ref}"]',
        uploaded_at=AT,
        recovered_from_document_id=parent.id if parent else None,
    )
    db.add(doc)
    db.flush()
    fields = (
        ("report_date", "2026-06-14", None),
        ("test_name", "glucose", None),
        ("value", "105", "mg/dL"),
        ("unit", "mg/dL", None),
    )
    for field, value, unit in fields:
        fact = ExtractedFact(
            document_id=doc.id,
            patient_id=patient_id,
            field_name=field,
            raw_text=value,
            normalized_value=value,
            unit=unit,
            page_index=0,
            char_start=0,
            char_end=len(value),
            verification_status="rejected" if rejected else "verified",
            created_at=AT,
        )
        db.add(fact)
        db.flush()
        db.add(
            FactVerification(
                fact_id=fact.id,
                decision="rejected" if rejected else "verified",
                verified_by_user_id=patient.assigned_doctor_id,
                decided_at=AT,
            )
        )
    if rejected:
        db.add(
            VerificationIssue(
                patient_id=patient_id,
                document_id=doc.id,
                issue_type="VI-002",
                reason_code="fact_unverified",
                fact_ids="[]",
                blocking=1,
                message="Synthetic source rejected.",
                state="open",
                created_at=AT,
            )
        )
    db.commit()
    return doc


def _start(
    db: Session,
    patient_id: str,
    doctor: Principal,
    document_id: str,
    *,
    omissions: tuple[CandidateDoctorOmission, ...] = (),
    observation_ids: tuple[str, ...] = (),
) -> str:
    _clean_boundary(db)
    started = create_run_foundation(
        db,
        principal=doctor,
        patient_id=patient_id,
        document_ids=(document_id,),
        observation_ids=observation_ids,
        omissions=omissions,
        client_request_id="f1-start-synthetic",
        as_of_utc=CLOCK,
        auth_clock=lambda: AUTH_CLOCK,
    )
    db.commit()
    return started.run_id


def _gate(engine, doctor: Principal, run_id: str, root: Path):
    with Session(engine) as db:
        return evaluate_run_verification_gate(
            db,
            principal=doctor,
            run_id=run_id,
            validation_clock=CLOCK,
            upload_root=str(root),
        )


def test_run_gate_proceed_is_durable_but_not_runtime_evaluable(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "clear")
    run_id = _start(db, patient_id, doctor, doc.id)
    first = _gate(engine, doctor, run_id, tmp_path)
    assert first.decision == "proceed"
    assert first.issues == ()
    assert first.runtime_evaluable is False
    assert first.gate_evaluated is True
    assert first.replayed is False
    second = _gate(engine, doctor, run_id, tmp_path)
    assert second.decision == "proceed" and second.replayed
    assert second.input_fingerprint_sha256 == first.input_fingerprint_sha256
    db.expire_all()
    assert db.get(WorkflowRun, run_id).status == "queued"
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 1
    assert db.scalar(select(func.count()).select_from(RunGateBlocker)) == 0


def test_missing_actual_source_is_never_a_pass(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "missing")
    run_id = _start(db, patient_id, doctor, doc.id)
    (tmp_path / doc.stored_path).unlink()
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "unavailable"
    assert result.unavailable_reason == "source_bytes_unavailable"
    assert result.runtime_evaluable is False


def test_selected_unverified_fact_blocks_even_if_original_run_queued(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "pending")
    run_id = _start(db, patient_id, doctor, doc.id)
    fact = db.execute(
        select(ExtractedFact).where(
            ExtractedFact.document_id == doc.id, ExtractedFact.field_name == "value"
        )
    ).scalar_one()
    fact.verification_status = "pending"
    db.commit()
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "halt"
    assert any(issue.issue_type == "VI-002" for issue in result.issues)
    assert db.get(WorkflowRun, run_id).status == "queued"


def test_source_byte_drift_invalidates_old_proceed_receipt(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "source-drift")
    run_id = _start(db, patient_id, doctor, doc.id)
    assert _gate(engine, doctor, run_id, tmp_path).decision == "proceed"
    (tmp_path / doc.stored_path).write_bytes(b"tampered")
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "unavailable"
    assert result.input_fingerprint_sha256 != ""
    assert not result.replayed


def test_historical_vi002_stays_open_with_audited_recovery(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    original = _doc(db, patient_id, tmp_path, "terminal", rejected=True)
    recovered = _doc(db, patient_id, tmp_path, "recovered", parent=original)
    omission = CandidateDoctorOmission(terminal_document_id=original.id, reason_code=REASON)
    run_id = _start(db, patient_id, doctor, recovered.id, omissions=(omission,))
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "proceed"
    historical = db.execute(
        select(VerificationIssue).where(VerificationIssue.document_id == original.id)
    ).scalar_one()
    assert historical.state == "open"
    assert result.historical_excluded_vi002_ids == (historical.id,)


def test_selected_self_reported_observation_keeps_its_label(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "checkin")
    obs = (
        db.execute(select(Observation).where(Observation.patient_id == patient_id))
        .scalars()
        .first()
    )
    assert obs is not None
    run_id = _start(db, patient_id, doctor, doc.id, observation_ids=(obs.id,))
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision in {"proceed", "halt"}
    assert result.unavailable_reason is None
    db.expire_all()
    assert db.get(Observation, obs.id).trust_level == obs.trust_level


def test_revoked_stored_doctor_session_denies_without_gate_rows(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "revocation")
    run_id = _start(db, patient_id, doctor, doc.id)
    session = db.get(UserSession, doctor.session_id)
    session.revoked_at = "2026-11-14T12:00:00Z"
    db.commit()
    with pytest.raises(ApiError):
        _gate(engine, doctor, run_id, tmp_path)
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 0


def test_gate_tables_and_triggers_are_enforced_by_sqlite(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "immutable-gate")
    run_id = _start(db, patient_id, doctor, doc.id)
    _gate(engine, doctor, run_id, tmp_path)
    with pytest.raises(DatabaseError):
        db.execute(text("DELETE FROM run_gate_evaluation"))
    db.rollback()
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 1


def test_p5_f1_schema_empty_downgrade_and_reupgrade(alembic_config, sqlite_url):
    from app.db.session import create_db_engine

    command.upgrade(alembic_config, "head")
    eng = create_db_engine(sqlite_url)
    try:
        tables = set(inspect(eng).get_table_names())
        assert {"run_gate_evaluation", "run_gate_blocker"} <= tables
        assert any(
            fk["referred_table"] == "workflow_run"
            for fk in inspect(eng).get_foreign_keys("run_gate_evaluation")
        )
    finally:
        eng.dispose()
    command.downgrade(alembic_config, "0006_p5_run_foundation")
    eng = create_db_engine(sqlite_url)
    try:
        assert "run_gate_evaluation" not in inspect(eng).get_table_names()
    finally:
        eng.dispose()
    command.upgrade(alembic_config, "head")


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ("missing_unit", "VI-001"),
        ("missing_date", "VI-003"),
        ("wrong_patient_reference", "VI-004"),
        ("low_confidence", "VI-005"),
    ],
)
def test_vi_001_003_004_005_recomputed_from_selected_source(
    scoped, tmp_path, engine, changed: str, expected: str
):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, f"vi-{changed}")
    run_id = _start(db, patient_id, doctor, doc.id)
    if changed == "wrong_patient_reference":
        doc.document_patient_ref = "DEMO-B-001"
    else:
        field = "report_date" if changed == "missing_date" else "value"
        fact = db.execute(
            select(ExtractedFact).where(
                ExtractedFact.document_id == doc.id, ExtractedFact.field_name == field
            )
        ).scalar_one()
        if changed == "missing_unit":
            fact.unit = None
        elif changed == "missing_date":
            fact.normalized_value = None
        else:
            fact.quality_flags = '["low_confidence"]'
    db.commit()
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "halt"
    assert expected in {issue.issue_type for issue in result.issues}
    assert not result.runtime_evaluable


def _conflicting_checkin(db: Session, patient_id: str):
    db.add(
        Observation(
            patient_id=patient_id,
            measure_type="glucose",
            value=106,
            unit="mg/dL",
            measured_at="2026-06-14T00:00:00Z",
            source="seed_fixture",
            validation="ok",
            trust_level="self_reported_validated",
            created_at=AT,
        )
    )
    db.commit()


def test_vi006_conflict_recomputed_against_current_stored_history(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "vi-conflict")
    run_id = _start(db, patient_id, doctor, doc.id)
    _conflicting_checkin(db, patient_id)
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "halt"
    assert any(issue.issue_type == "VI-006" for issue in result.issues)


def test_new_history_conflict_invalidates_prior_matching_proceed(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "new-history-conflict")
    run_id = _start(db, patient_id, doctor, doc.id)
    prior = _gate(engine, doctor, run_id, tmp_path)
    assert prior.decision == "proceed"
    _conflicting_checkin(db, patient_id)
    later = _gate(engine, doctor, run_id, tmp_path)
    assert later.decision == "halt"
    assert not later.replayed
    assert later.input_fingerprint_sha256 != prior.input_fingerprint_sha256


def test_verified_multimeasurement_document_is_not_promoted(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "multimeasurement")
    run_id = _start(db, patient_id, doctor, doc.id)
    fact = ExtractedFact(
        document_id=doc.id,
        patient_id=patient_id,
        field_name="value",
        raw_text="110",
        normalized_value="110",
        unit="mg/dL",
        page_index=0,
        char_start=0,
        char_end=3,
        verification_status="verified",
        created_at=AT,
    )
    db.add(fact)
    db.flush()
    db.add(
        FactVerification(
            fact_id=fact.id,
            decision="verified",
            verified_by_user_id=doctor.user_id,
            decided_at=AT,
        )
    )
    db.commit()
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "halt"
    assert any(
        issue.issue_type == "VI-002" and issue.reason_code == "multi_measurement_document"
        for issue in result.issues
    )


def test_mutated_selected_observation_is_not_silently_dropped(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "rejected-observation")
    obs = (
        db.execute(select(Observation).where(Observation.patient_id == patient_id))
        .scalars()
        .first()
    )
    assert obs is not None
    run_id = _start(db, patient_id, doctor, doc.id, observation_ids=(obs.id,))
    obs.validation = "rejected"
    db.commit()
    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "unavailable"
    assert result.unavailable_reason == "selected_observation_inadmissible"


def test_reassigned_patient_denied_before_any_gate_evidence(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "reassignment")
    run_id = _start(db, patient_id, doctor, doc.id)
    patient = db.get(Patient, patient_id)
    other = db.execute(select(User).where(User.username == "demo_doctor_unassigned")).scalar_one()
    patient.assigned_doctor_id = other.id
    db.commit()
    with pytest.raises(ApiError):
        _gate(engine, doctor, run_id, tmp_path)
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 0


def test_gate_evidence_update_is_rejected_at_database_layer(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "gate-update")
    run_id = _start(db, patient_id, doctor, doc.id)
    _gate(engine, doctor, run_id, tmp_path)
    with pytest.raises(DatabaseError):
        db.execute(text("UPDATE run_gate_evaluation SET decision='halt'"))
    db.rollback()
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 1


def test_alembic_smoke_retains_all_historical_states(alembic_config, sqlite_url: str):
    """The exact 0007 smoke, 0006 F0 and P3/P2/P1 states are all enforced."""
    smoke = REPO_ROOT / "scripts" / "python" / "check_alembic_smoke.py"
    database = sqlite_url.removeprefix("sqlite:///")
    revisions = [
        ("head", "head"),
        ("0006_p5_run_foundation", "p5_f0"),
        ("0005_p3_ocr_provenance", "p3_stage1"),
        ("0004_p3_rejection_recovery", "p3_recovery"),
        ("0003_p3_documents", "p3"),
        ("0002_p2_patient_domain", "p2"),
        ("0001_p1_baseline", "p1"),
        ("base", "base"),
    ]
    command.upgrade(alembic_config, "head")
    for revision, state in revisions:
        if revision != "head":
            command.downgrade(alembic_config, revision)
        completed = subprocess.run(
            [sys.executable, str(smoke), database, "--state", state],
            capture_output=True,
            text=True,
            check=False,
            cwd=REPO_ROOT,
        )
        assert completed.returncode == 0, (
            state,
            completed.stdout[-1500:],
            completed.stderr[-1500:],
        )


def test_provenance_raw_text_change_invalidates_previous_gate_fingerprint(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "raw-source-change")
    run_id = _start(db, patient_id, doctor, doc.id)
    earlier = _gate(engine, doctor, run_id, tmp_path)
    assert earlier.decision == "proceed"

    fact = db.execute(
        select(ExtractedFact).where(
            ExtractedFact.document_id == doc.id,
            ExtractedFact.field_name == "value",
        )
    ).scalar_one()
    fact.raw_text = "106"
    db.commit()

    later = _gate(engine, doctor, run_id, tmp_path)
    assert later.input_fingerprint_sha256 != earlier.input_fingerprint_sha256
    assert not later.replayed
    assert not later.runtime_evaluable


def test_unknown_quality_flag_fails_closed(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "invalid-quality-flag")
    run_id = _start(db, patient_id, doctor, doc.id)
    fact = db.execute(
        select(ExtractedFact).where(
            ExtractedFact.document_id == doc.id,
            ExtractedFact.field_name == "value",
        )
    ).scalar_one()
    fact.quality_flags = '["unsupported_future_quality_flag"]'
    db.commit()

    result = _gate(engine, doctor, run_id, tmp_path)
    assert result.decision == "unavailable"
    assert result.unavailable_reason == "invalid_quality_flags"
    assert not result.runtime_evaluable


def test_replay_rejects_forged_additional_gate_blocker(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "forged-gate-blocker")
    run_id = _start(db, patient_id, doctor, doc.id)
    earlier = _gate(engine, doctor, run_id, tmp_path)
    assert earlier.decision == "proceed"

    evaluation = db.execute(
        select(RunGateEvaluation).where(RunGateEvaluation.workflow_run_id == run_id)
    ).scalar_one()
    db.add(
        RunGateBlocker(
            gate_evaluation_id=evaluation.id,
            issue_type="VI-002",
            reason_code="fact_unverified",
            document_id=doc.id,
            fact_ids="[]",
        )
    )
    db.commit()

    with pytest.raises(ApiError):
        _gate(engine, doctor, run_id, tmp_path)
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 1


def test_concurrent_gate_attempts_create_one_durable_evaluation(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "concurrent-gate")
    run_id = _start(db, patient_id, doctor, doc.id)
    barrier = Barrier(2, timeout=10)

    def evaluate_once():
        barrier.wait()
        return _gate(engine, doctor, run_id, tmp_path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(evaluate_once)
        second_future = pool.submit(evaluate_once)
        first, second = first_future.result(), second_future.result()

    assert [first.decision, second.decision] == ["proceed", "proceed"]
    assert sorted([first.replayed, second.replayed]) == [False, True]
    assert first.input_fingerprint_sha256 == second.input_fingerprint_sha256
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 1


# P5-S2-B1-A-prime: real migrated F0 manifests, then synthetic source drift.
# No evaluator/count/limit mock: the second conflict pass adds a fact from a
# document skipped by the first pass's existing total-selected-fact bound.
def _b1_blocking_snapshot(scoped, root: Path, *, count: int, prior_gate: bool = False):
    db, patient_id, doctor = scoped
    documents = sorted(
        (_doc(db, patient_id, root, label) for label in ("b1-a", "b1-b")),
        key=lambda doc: doc.id,
    )
    document_ids = tuple(doc.id for doc in documents)
    _clean_boundary(db)
    started = create_run_foundation(
        db,
        principal=doctor,
        patient_id=patient_id,
        document_ids=document_ids,
        observation_ids=(),
        omissions=(),
        client_request_id="b1-synthetic-start",
        as_of_utc=CLOCK,
        auth_clock=lambda: AUTH_CLOCK,
    )
    db.commit()
    if prior_gate:
        prior = _gate(db.get_bind(), doctor, started.run_id, root)
        assert isinstance(prior, RunGateReceipt) and prior.decision == "proceed"
    first, second = documents
    facts = list(db.scalars(select(ExtractedFact).where(ExtractedFact.document_id == first.id)))
    for fact in facts:
        fact.verification_status = "pending"
    for _ in range(count - 1 - len(facts)):
        fact = ExtractedFact(
            document_id=first.id,
            patient_id=patient_id,
            field_name="unit",
            raw_text="mg/dL",
            normalized_value="mg/dL",
            page_index=0,
            char_start=0,
            char_end=5,
            verification_status="pending",
            created_at=AT,
        )
        db.add(fact)
        facts.append(fact)
    # Multiple issue identities intentionally share the same fact identity.
    facts[0].quality_flags = '["ambiguous_date", "low_confidence"]'
    if count == 37:
        # A legitimate unavailable snapshot within the persisted count range.
        facts[1].quality_flags = '["unsupported_future_quality_flag"]'
    _conflicting_checkin(db, patient_id)
    db.commit()
    conflict_fact = db.scalar(
        select(ExtractedFact.id).where(
            ExtractedFact.document_id == second.id, ExtractedFact.field_name == "value"
        )
    )
    return started.run_id, frozenset([fact.id for fact in facts] + [conflict_fact])


def _b1_counts(engine) -> dict[str, int]:
    """All durable tables, including gate/blocker/audit and downstream rows."""
    with engine.connect() as connection:
        return {
            name: connection.exec_driver_sql(f'SELECT count(*) FROM "{name}"').scalar_one()
            for name in sorted(inspect(connection).get_table_names())
        }


@pytest.mark.parametrize("count", [37, 40])
def test_b1_legal_historical_unavailable_replay(scoped, tmp_path, engine, count):
    """B1 history: also executed against exact accepted pre-change service."""
    run_id, expected_facts = _b1_blocking_snapshot(scoped, tmp_path, count=count)
    doctor = scoped[2]
    first = _gate(engine, doctor, run_id, tmp_path)
    assert first.decision == "unavailable"
    assert first.unavailable_reason == (
        "invalid_quality_flags" if count == 37 else "too_many_selected_facts"
    )
    assert first.blocking_fact_count == count
    assert {fact for issue in first.issues for fact in issue.fact_ids} == expected_facts
    assert first.issues == tuple(sorted(first.issues))
    assert len([fact for issue in first.issues for fact in issue.fact_ids]) > count
    before = _b1_counts(engine)
    replay = _gate(engine, doctor, run_id, tmp_path)
    assert replay.replayed is True
    assert replay == replace(first, replayed=True)
    assert _b1_counts(engine) == before
    with Session(engine) as db:
        persisted = db.scalar(select(RunGateEvaluation))
        assert persisted.blocking_fact_count == count
        assert persisted.unavailable_reason == first.unavailable_reason
        assert persisted.gate_version == first.gate_version == "1.0.0"


def test_b1_exact_40_persists_without_clamping_or_blocker_truncation(scoped, tmp_path, engine):
    run_id, expected_facts = _b1_blocking_snapshot(scoped, tmp_path, count=40)
    receipt = _gate(engine, scoped[2], run_id, tmp_path)
    assert receipt.blocking_fact_count == 40
    assert receipt.unavailable_reason == "too_many_selected_facts"
    assert {fact for issue in receipt.issues for fact in issue.fact_ids} == expected_facts
    with Session(engine) as db:
        blockers = list(db.scalars(select(RunGateBlocker)))
        assert len(blockers) == len(receipt.issues)
        assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 1


def test_b1_document_only_blocker_does_not_count_as_a_fact(scoped, tmp_path, engine):
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "b1-document-only")
    run_id = _start(db, patient_id, doctor, doc.id)
    doc.document_patient_ref = "DEMO-B-001"
    db.commit()
    receipt = _gate(engine, doctor, run_id, tmp_path)
    assert receipt.blocking_fact_count == 0
    assert receipt.issues
    assert all(issue.fact_ids == () for issue in receipt.issues)
    assert any(issue.issue_type == "VI-004" for issue in receipt.issues)


def test_b1_fresh_41_refuses_repeatably_and_f1_rolls_back(scoped, tmp_path, engine):
    run_id, expected_facts = _b1_blocking_snapshot(scoped, tmp_path, count=41)
    before = _b1_counts(engine)
    statements = []

    def record_sql(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement.lstrip().split()[0].upper())

    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        with Session(engine) as db:
            first = evaluate_run_verification_gate(
                db,
                principal=scoped[2],
                run_id=run_id,
                validation_clock=CLOCK,
                upload_root=str(tmp_path),
            )
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert not {"INSERT", "UPDATE", "DELETE", "REPLACE"}.intersection(statements)
    assert _b1_counts(engine) == before
    with Session(engine) as db:
        boundaries = []
        event.listen(db, "after_rollback", lambda session: boundaries.append("rollback"))
        event.listen(db, "after_commit", lambda session: boundaries.append("commit"))
        first = evaluate_run_verification_gate(
            db,
            principal=scoped[2],
            run_id=run_id,
            validation_clock=CLOCK,
            upload_root=str(tmp_path),
        )
        assert not db.in_transaction()
        assert not db.new and not db.dirty and not db.deleted
        assert boundaries == ["rollback"]
    assert isinstance(first, RunGateOverflowRefusal)
    assert not isinstance(first, RunGateReceipt)
    assert first.blocking_fact_count == len(expected_facts) == 41
    assert first.run_id == run_id and first.gate_version == "1.0.0"
    assert first.reason_code == "too_many_blocking_facts"
    assert first.max_blocking_facts == 40 and first.persistable is False
    assert len(first.input_fingerprint_sha256) == 64
    assert set(asdict(first)) == {
        "run_id",
        "gate_version",
        "input_fingerprint_sha256",
        "blocking_fact_count",
        "reason_code",
        "max_blocking_facts",
        "persistable",
    }
    for forbidden in (
        "decision",
        "replayed",
        "gate_evaluation_id",
        "gate_evaluated",
        "runtime_evaluable",
        "issues",
        "patient_id",
        "doctor_id",
        "unavailable_reason",
    ):
        assert not hasattr(first, forbidden)
    with pytest.raises(FrozenInstanceError):
        first.blocking_fact_count = 40
    assert _b1_counts(engine) == before
    assert _gate(engine, scoped[2], run_id, tmp_path) == first
    assert _b1_counts(engine) == before


def test_b1_concurrent_41_refusals_leave_no_persistence(scoped, tmp_path, engine):
    run_id, expected_facts = _b1_blocking_snapshot(scoped, tmp_path, count=41)
    before = _b1_counts(engine)
    barrier = Barrier(2, timeout=10)

    def attempt():
        barrier.wait()
        return _gate(engine, scoped[2], run_id, tmp_path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt) for _ in range(2)]
        first, second = [future.result(timeout=20) for future in futures]
    assert isinstance(first, RunGateOverflowRefusal)
    assert first == second and first.blocking_fact_count == len(expected_facts) == 41
    assert _b1_counts(engine) == before


@pytest.mark.parametrize("overflow", [False, True])
def test_b1_require_existing_rejects_without_refusal_or_caller_rollback(
    scoped, tmp_path, engine, overflow
):
    if overflow:
        run_id, _ = _b1_blocking_snapshot(scoped, tmp_path, count=41)
    else:
        db, patient_id, doctor = scoped
        doc = _doc(db, patient_id, tmp_path, "b1-missing-receipt")
        run_id = _start(db, patient_id, doctor, doc.id)
    before = _b1_counts(engine)
    with Session(engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        # Real caller-owned DML must survive the locked inspection's rejection.
        patient = db.get(Patient, scoped[1])
        original = patient.display_name
        patient.display_name = "Synthetic B1 transaction sentinel"
        db.flush()
        changes = db.connection().exec_driver_sql("SELECT total_changes()").scalar_one()
        boundaries = []
        event.listen(db, "after_rollback", lambda session: boundaries.append("rollback"))
        event.listen(db, "after_commit", lambda session: boundaries.append("commit"))
        with pytest.raises(ApiError) as error:
            inspect_current_run_gate_locked(
                db, principal=scoped[2], run_id=run_id, at=CLOCK, upload_root=str(tmp_path)
            )
        assert error.value.status_code == 409
        assert error.value.code == ErrorCode.VALIDATION
        assert error.value.detail == "No current persisted F1 gate evidence is available."
        assert db.in_transaction() and boundaries == []
        assert db.connection().exec_driver_sql("SELECT total_changes()").scalar_one() == changes
        assert db.get(Patient, scoped[1]).display_name == "Synthetic B1 transaction sentinel"
        db.rollback()
        assert db.get(Patient, scoped[1]).display_name == original
    assert _b1_counts(engine) == before


@pytest.mark.parametrize("scenario", ["missing", "overflow", "stale-proceed-overflow"])
@pytest.mark.parametrize(
    "entrypoint",
    [
        build_run_evaluable_review_evidence,
        build_p4_run_bound_review_input_preview,
        persist_run_review_items,
    ],
    ids=["F2", "RB1-preview", "RB3"],
)
def test_b1_downstream_cannot_proceed_or_write_without_receipt(
    scoped, tmp_path, engine, scenario, entrypoint
):
    if scenario != "missing":
        run_id, _ = _b1_blocking_snapshot(
            scoped, tmp_path, count=41, prior_gate=scenario == "stale-proceed-overflow"
        )
    else:
        db, patient_id, doctor = scoped
        doc = _doc(db, patient_id, tmp_path, "b1-downstream-missing")
        run_id = _start(db, patient_id, doctor, doc.id)
    before = _b1_counts(engine)
    if scenario != "missing":
        assert isinstance(_gate(engine, scoped[2], run_id, tmp_path), RunGateOverflowRefusal)
        assert _b1_counts(engine) == before
    with Session(engine) as db:
        with pytest.raises(ApiError) as error:
            entrypoint(
                db,
                principal=scoped[2],
                run_id=run_id,
                validation_clock=CLOCK,
                upload_root=str(tmp_path),
            )
        assert error.value.status_code == 409
        assert error.value.code == ErrorCode.VALIDATION
        assert error.value.detail == "No current persisted F1 gate evidence is available."
        assert not db.in_transaction()
    assert _b1_counts(engine) == before


@pytest.mark.parametrize("overflow", [False, True])
def test_b1_semantic_collision_has_priority_over_fresh_refusal(scoped, tmp_path, engine, overflow):
    count = 41 if overflow else 40
    run_id, _ = _b1_blocking_snapshot(scoped, tmp_path, count=count)
    first = _gate(engine, scoped[2], run_id, tmp_path)
    if overflow:
        # An inconsistent but schema-legal historical row at this exact stable
        # key: never disable the count CHECK or invent a legal persisted 41.
        stable = hashlib.sha256(
            json.dumps(
                [run_id, first.input_fingerprint_sha256, "1.0.0"], separators=(",", ":")
            ).encode()
        ).hexdigest()
        with Session(engine) as db:
            db.add(
                RunGateEvaluation(
                    workflow_run_id=run_id,
                    gate_version="1.0.0",
                    input_fingerprint_sha256=first.input_fingerprint_sha256,
                    idempotency_key=stable,
                    decision="unavailable",
                    unavailable_reason="too_many_blocking_facts",
                    blocking_fact_count=40,
                    historical_excluded_vi002_ids="[]",
                    as_of_utc=CLOCK.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    evaluated_at=CLOCK.strftime("%Y-%m-%dT%H:%M:%SZ"),
                )
            )
            db.commit()
    else:
        with Session(engine) as db:
            parent = db.scalar(select(RunGateEvaluation))
            db.add(
                RunGateBlocker(
                    gate_evaluation_id=parent.id,
                    issue_type="VI-004",
                    reason_code="wrong_patient_document",
                    fact_ids="[]",
                )
            )
            db.commit()
    before = _b1_counts(engine)
    with pytest.raises(ApiError) as error:
        _gate(engine, scoped[2], run_id, tmp_path)
    assert error.value.status_code == 409
    assert error.value.code == ErrorCode.IDEMPOTENCY_CONFLICT
    assert error.value.detail == "Gate replay evidence changed."
    assert _b1_counts(engine) == before
    with Session(engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        with pytest.raises(ApiError) as locked_error:
            inspect_current_run_gate_locked(
                db, principal=scoped[2], run_id=run_id, at=CLOCK, upload_root=str(tmp_path)
            )
        assert locked_error.value.code == ErrorCode.IDEMPOTENCY_CONFLICT
        assert locked_error.value.detail == "Gate replay evidence changed."
        assert db.in_transaction()
        db.rollback()
    assert _b1_counts(engine) == before


def test_b1_selected_fact_overflow_without_blocking_overflow_keeps_receipt(
    scoped, tmp_path, engine
):
    """B1 preserves unavailable precedence; input size is not blocker count."""
    db, patient_id, doctor = scoped
    doc = _doc(db, patient_id, tmp_path, "b1-selected-limit")
    run_id = _start(db, patient_id, doctor, doc.id)
    for _ in range(37):
        db.add(
            ExtractedFact(
                document_id=doc.id,
                patient_id=patient_id,
                field_name="unit",
                raw_text="mg/dL",
                normalized_value="mg/dL",
                page_index=0,
                char_start=0,
                char_end=5,
                verification_status="pending",
                created_at=AT,
            )
        )
    # Earlier unavailable reason must still lose to the existing selected bound.
    doc.document_patient_ref = "DEMO-B-001"
    db.commit()
    receipt = _gate(engine, doctor, run_id, tmp_path)
    assert isinstance(receipt, RunGateReceipt)
    assert receipt.decision == "unavailable"
    assert receipt.unavailable_reason == "too_many_selected_facts"
    assert receipt.blocking_fact_count == 0
    assert receipt.issues and all(not issue.fact_ids for issue in receipt.issues)
    assert _gate(engine, doctor, run_id, tmp_path) == replace(receipt, replayed=True)


@pytest.mark.parametrize("omission_count", [0, 9, 19, 20, 21, 28, 29])
def test_omission_capacity_api_produced_recovery_chains(
    engine, tmp_path, monkeypatch, omission_count: int
) -> None:
    """Real synthetic P3 → P4 → F0/F1/F2; no graph or clinical execution."""
    import importlib

    from fastapi.testclient import TestClient

    import app.agents.state as state
    import app.services.p5_run_gate as gate_module
    from app.api.v1.auth.dependencies import current_time
    from app.core.config import Settings, get_settings
    from app.db.models import AuditEvent, RunSelectedDocument, RunSourceOmission
    from app.db.session import get_db_session
    from app.main import create_app
    from app.services.accounts import issue_session
    from app.services.p4_recovery_selection_candidate import inspect_offline_recovery_selection

    monkeypatch.syspath_prepend(str(REPO_ROOT / "scripts" / "python"))
    fixtures = importlib.import_module("generate_p3_fixtures")
    settings = Settings(
        app_env="test",
        database_url=str(engine.url),
        upload_dir=str(tmp_path / "uploads"),
        tesseract_cmd="",
        demo_mode=False,
    )
    with Session(engine, autoflush=False, expire_on_commit=False) as api_db:
        seed_demo_data(
            api_db, password="-".join(("synthetic", "api", "fixture")), now=CLOCK, iterations=1000
        )
        api_db.commit()
        patient = api_db.execute(
            select(Patient).where(Patient.external_ref == "DEMO-A-001")
        ).scalar_one()
        user = api_db.execute(select(User).where(User.username == "demo_doctor")).scalar_one()
        patient_user = api_db.execute(
            select(User).where(User.username == "demo_patient_a")
        ).scalar_one()
        patient_token, _ = issue_session(api_db, user=patient_user, now=CLOCK, ttl_minutes=60)
        doctor_token, doctor_session = issue_session(api_db, user=user, now=CLOCK, ttl_minutes=60)
        api_db.commit()
        principal = Principal(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            role=Role(user.role),
            patient_id=user.patient_id,
            session_id=doctor_session.id,
        )
        patient_id = patient.id
        app = create_app(settings)
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[current_time] = lambda: CLOCK

        def db_override():
            try:
                yield api_db
                api_db.commit()
            except Exception:
                api_db.rollback()
                raise

        app.dependency_overrides[get_db_session] = db_override
        ph = {"Authorization": f"Bearer {patient_token}"}
        dh = {"Authorization": f"Bearer {doctor_token}"}
        selected = []
        omitted = []
        counts = (
            [9]
            if omission_count == 9
            else [8, 7, 7, 7]
            if omission_count == 29
            else [7, 7, 7, 7]
            if omission_count == 28
            else [min(8, omission_count - i) for i in range(0, omission_count, 8)] or [0]
        )
        with TestClient(app) as client:
            for chain, length in enumerate(counts):
                parent = None
                for index in range(length + 1):
                    payload = fixtures.build_pdf(
                        [
                            [
                                "SYNTHETIC DEMO DATA - NOT A REAL MEDICAL RECORD",
                                f"Demo Patient A            Ref: DEMO-A-001            Report date: 2026-10-{10 + chain:02d}",
                                f"Test: Fasting glucose     Value: {200 + omission_count * 10 + chain * 20 + index} mg/dL",
                                "Reference range: 70 - 99 mg/dL",
                            ]
                        ]
                    )
                    response = client.post(
                        "/api/v1/documents/upload",
                        headers=ph,
                        files={
                            "file": (f"synthetic-{chain}-{index}.pdf", payload, "application/pdf")
                        },
                        data={"recovery_of": parent} if parent else None,
                    )
                    assert response.status_code == 202, response.text
                    doc_id = response.json()["document_id"]
                    response = client.get(f"/api/v1/documents/{doc_id}/extraction", headers=dh)
                    assert response.status_code == 200, response.text
                    facts = response.json()["facts"]
                    if index < length:
                        value = next(f for f in facts if f["field_name"] == "value")
                        response = client.post(
                            f"/api/v1/documents/{doc_id}/verify",
                            headers=dh,
                            json={
                                "fact_id": value["fact_id"],
                                "decision": "rejected",
                                "reason": "synthetic fixture rejection",
                            },
                        )
                        assert response.status_code == 200, response.text
                        omitted.append(doc_id)
                        parent = doc_id
                    else:
                        for fact in facts:
                            response = client.post(
                                f"/api/v1/documents/{doc_id}/verify",
                                headers=dh,
                                json={"fact_id": fact["fact_id"], "decision": "verified"},
                            )
                            assert response.status_code == 200, response.text
                        selected.append(doc_id)
        issues = (
            api_db.execute(
                select(VerificationIssue).where(
                    VerificationIssue.document_id.in_(omitted),
                    VerificationIssue.issue_type == "VI-002",
                    VerificationIssue.state == "open",
                )
            )
            .scalars()
            .all()
        )
        issue_by_doc = {i.document_id: i.id for i in issues}
        assert len(issue_by_doc) == omission_count
        api_db.rollback()
        proposals = tuple(CandidateDoctorOmission(doc_id, REASON) for doc_id in omitted)
        with Session(engine) as db:
            if omission_count in (9, 29):
                if omission_count == 29:
                    with pytest.raises(ApiError, match="Recovery lineage too large"):
                        inspect_offline_recovery_selection(
                            db,
                            principal=principal,
                            patient_id=patient_id,
                            selected_document_ids=tuple(selected),
                            omission_proposals=proposals,
                            as_of_utc=CLOCK,
                        )
                else:
                    inspection = inspect_offline_recovery_selection(
                        db,
                        principal=principal,
                        patient_id=patient_id,
                        selected_document_ids=tuple(selected),
                        omission_proposals=proposals,
                        as_of_utc=CLOCK,
                    )
                    assert "recovery_chain_too_deep" in {b.reason_code for b in inspection.blockers}
                db.rollback()
                with pytest.raises(ApiError) as refusal:
                    create_run_foundation(
                        db,
                        principal=principal,
                        patient_id=patient_id,
                        document_ids=tuple(selected),
                        observation_ids=(),
                        omissions=proposals,
                        client_request_id=f"refused-omissions-{omission_count}",
                        as_of_utc=CLOCK,
                        auth_clock=lambda: AUTH_CLOCK,
                    )
                assert refusal.value.status_code == (400 if omission_count == 29 else 409)
                assert not db.in_transaction()
                assert db.scalar(select(func.count()).select_from(WorkflowRun)) == 0
                assert db.scalar(select(func.count()).select_from(RunSourceOmission)) == 0
                assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == 0
                db.rollback()
                return
            inspected = inspect_offline_recovery_selection(
                db,
                principal=principal,
                patient_id=patient_id,
                selected_document_ids=tuple(selected),
                omission_proposals=proposals,
                as_of_utc=CLOCK,
            )
            assert inspected.offline_selection_shape_valid, inspected.blockers
            db.rollback()
            receipt = create_run_foundation(
                db,
                principal=principal,
                patient_id=patient_id,
                document_ids=tuple(selected),
                observation_ids=(),
                omissions=proposals,
                client_request_id=f"omission-capacity-{omission_count}",
                as_of_utc=CLOCK,
                auth_clock=lambda: AUTH_CLOCK,
            )
            assert db.in_transaction()
            db.commit()
            saved = (
                db.execute(
                    select(RunSourceOmission)
                    .where(RunSourceOmission.workflow_run_id == receipt.run_id)
                    .order_by(RunSourceOmission.document_id)
                )
                .scalars()
                .all()
            )
            docs = (
                db.execute(
                    select(RunSelectedDocument)
                    .where(RunSelectedDocument.workflow_run_id == receipt.run_id)
                    .order_by(RunSelectedDocument.document_id)
                )
                .scalars()
                .all()
            )
            assert (
                tuple(row.document_id for row in saved)
                == tuple(sorted(omitted))
                == receipt.omission_document_ids
            )
            for row in saved:
                original = db.get(Document, row.document_id)
                assert row.vi002_issue_id == issue_by_doc[row.document_id]
                assert row.doctor_id == principal.user_id
                assert row.source_sha256 == original.sha256
                assert row.reason_code == REASON
            manifest = state.SelectedSourceManifest.build(
                document_ids=[d.document_id for d in docs],
                documents=[
                    {
                        "document_id": d.document_id,
                        "source_sha256": d.source_sha256,
                        "source_status": d.source_status,
                    }
                    for d in docs
                ],
                omission_document_ids=[r.document_id for r in saved],
                omissions=[
                    {
                        "document_id": r.document_id,
                        "vi002_issue_id": r.vi002_issue_id,
                        "doctor_id": r.doctor_id,
                        "source_sha256": r.source_sha256,
                        "reason_code": r.reason_code,
                    }
                    for r in saved
                ],
            )
            assert (
                state.SelectedSourceManifest.model_validate_json(manifest.model_dump_json())
                == manifest
            )
            assert manifest.selection_fingerprint == manifest.compute_fingerprint()
            db.rollback()

            # Snapshot the committed F0 selection and P3 ledger before either F1 path.
            def persisted_sources():
                run_row = db.execute(
                    select(
                        WorkflowRun.id,
                        WorkflowRun.patient_id,
                        WorkflowRun.doctor_id,
                        WorkflowRun.status,
                        WorkflowRun.idempotency_key,
                    ).where(WorkflowRun.id == receipt.run_id)
                ).one()
                omission_rows = db.execute(
                    select(
                        RunSourceOmission.id,
                        RunSourceOmission.document_id,
                        RunSourceOmission.vi002_issue_id,
                        RunSourceOmission.doctor_id,
                        RunSourceOmission.source_sha256,
                        RunSourceOmission.reason_code,
                        RunSourceOmission.created_at,
                    )
                    .where(RunSourceOmission.workflow_run_id == receipt.run_id)
                    .order_by(RunSourceOmission.document_id)
                ).all()
                return run_row, omission_rows

            def issue_ledger():
                return db.execute(
                    select(
                        VerificationIssue.id,
                        VerificationIssue.document_id,
                        VerificationIssue.issue_type,
                        VerificationIssue.reason_code,
                        VerificationIssue.fact_ids,
                        VerificationIssue.blocking,
                        VerificationIssue.message,
                        VerificationIssue.state,
                        VerificationIssue.created_at,
                    )
                    .where(VerificationIssue.id.in_(issue_by_doc.values()))
                    .order_by(VerificationIssue.id)
                ).all()

            def gate_counts():
                return (
                    db.scalar(
                        select(func.count())
                        .select_from(RunGateEvaluation)
                        .where(RunGateEvaluation.workflow_run_id == receipt.run_id)
                    ),
                    db.scalar(select(func.count()).select_from(RunGateBlocker)),
                    db.scalar(
                        select(func.count())
                        .select_from(AuditEvent)
                        .where(
                            AuditEvent.workflow_run_id == receipt.run_id,
                            AuditEvent.event_type == "workflow.gate.evaluated",
                        )
                    ),
                )

            sources_before = persisted_sources()
            issues_before = issue_ledger()
            assert len(issues_before) == omission_count
            assert gate_counts() == (0, 0, 0)
            db.rollback()
            # Only the historical predicate is patched; the corrected path below
            # must exercise the actual production constant after context exit.
            assert gate_module.MAX_GATE_OMISSIONS == 28
            with monkeypatch.context() as old_limit:
                old_limit.setattr(gate_module, "MAX_GATE_OMISSIONS", 20)
                if omission_count > 20:
                    with pytest.raises(ApiError, match="Run manifest is invalid") as err:
                        evaluate_run_verification_gate(
                            db,
                            principal=principal,
                            run_id=receipt.run_id,
                            validation_clock=CLOCK,
                            upload_root=str(tmp_path / "uploads"),
                        )
                    assert err.value.status_code == 409
                    assert err.value.code == ErrorCode.VALIDATION
                    assert not db.in_transaction()
                    assert gate_counts() == (0, 0, 0)
                    assert persisted_sources() == sources_before
                    assert issue_ledger() == issues_before
                    db.rollback()
                else:
                    before = evaluate_run_verification_gate(
                        db,
                        principal=principal,
                        run_id=receipt.run_id,
                        validation_clock=CLOCK,
                        upload_root=str(tmp_path / "uploads"),
                    )
                    assert isinstance(before, RunGateReceipt) and before.decision == "proceed"
            assert gate_module.MAX_GATE_OMISSIONS == 28
            gate = evaluate_run_verification_gate(
                db,
                principal=principal,
                run_id=receipt.run_id,
                validation_clock=CLOCK,
                upload_root=str(tmp_path / "uploads"),
            )
            assert isinstance(gate, RunGateReceipt) and gate.decision == "proceed"
            assert gate.historical_excluded_vi002_ids == tuple(sorted(issue_by_doc.values()))
            assert gate_counts() == (1, 0, 1)
            persisted_gate = db.execute(
                select(RunGateEvaluation).where(RunGateEvaluation.workflow_run_id == receipt.run_id)
            ).scalar_one()
            assert persisted_gate.decision == gate.decision
            assert persisted_gate.gate_version == gate.gate_version
            assert persisted_gate.input_fingerprint_sha256 == gate.input_fingerprint_sha256
            assert tuple(json.loads(persisted_gate.historical_excluded_vi002_ids)) == (
                gate.historical_excluded_vi002_ids
            )
            persisted_gate_id = persisted_gate.id
            assert persisted_sources() == sources_before
            assert issue_ledger() == issues_before
            db.rollback()
            if omission_count <= 20:
                assert (
                    gate.replayed
                    and gate.input_fingerprint_sha256 == before.input_fingerprint_sha256
                )
                assert replace(gate, replayed=False) == before
            else:
                assert not gate.replayed
            replay = evaluate_run_verification_gate(
                db,
                principal=principal,
                run_id=receipt.run_id,
                validation_clock=CLOCK,
                upload_root=str(tmp_path / "uploads"),
            )
            assert replay.replayed and replace(replay, replayed=gate.replayed) == gate
            assert gate_counts() == (1, 0, 1)
            assert issue_ledger() == issues_before
            db.rollback()
            evidence = build_run_evaluable_review_evidence(
                db,
                principal=principal,
                run_id=receipt.run_id,
                validation_clock=CLOCK,
                upload_root=str(tmp_path / "uploads"),
            )
            assert evidence.historical_excluded_vi002_ids == gate.historical_excluded_vi002_ids
            assert evidence.gate_input_fingerprint_sha256 == gate.input_fingerprint_sha256
            assert evidence.gate_evaluation_id == persisted_gate_id
            assert not evidence.runtime_evaluable and not evidence.rules_executed
            assert not db.in_transaction()
            assert gate_counts() == (1, 0, 1)
            assert persisted_sources() == sources_before
            assert issue_ledger() == issues_before
            db.rollback()
            gate_ref = state.GateEvaluationRef.model_validate_json(json.dumps(asdict(gate)))
            assert gate_ref.gate_evaluation_id is None
            assert (
                state.GateEvaluationRef.model_validate_json(gate_ref.model_dump_json()) == gate_ref
            )
            evidence_ref = state.EvaluableEvidenceRef.model_validate_json(
                json.dumps(
                    {
                        k: v
                        for k, v in asdict(evidence).items()
                        if k in state.EvaluableEvidenceRef.model_fields
                    }
                )
            )
            assert evidence_ref.gate_evaluation_id == evidence.gate_evaluation_id
            assert (
                state.EvaluableEvidenceRef.model_validate_json(evidence_ref.model_dump_json())
                == evidence_ref
            )
            if omission_count == 28:
                # Deliberately injected storage drift: F0 cannot produce an omission
                # that is also selected. The insert tests the F1 count guard without
                # disabling the immutable UPDATE/DELETE triggers.
                from app.core.clock import format_utc

                selected_doc = db.get(Document, selected[0])
                gate_count = db.scalar(select(func.count()).select_from(RunGateEvaluation))
                blocker_count = db.scalar(select(func.count()).select_from(RunGateBlocker))
                audit_count = db.scalar(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(AuditEvent.event_type == "workflow.gate.evaluated")
                )
                db.add(
                    RunSourceOmission(
                        workflow_run_id=receipt.run_id,
                        document_id=selected_doc.id,
                        vi002_issue_id=next(iter(issue_by_doc.values())),
                        doctor_id=principal.user_id,
                        reason_code=REASON,
                        source_sha256=selected_doc.sha256,
                        created_at=format_utc(CLOCK),
                    )
                )
                db.commit()
                with pytest.raises(ApiError, match="Run manifest is invalid") as err:
                    evaluate_run_verification_gate(
                        db,
                        principal=principal,
                        run_id=receipt.run_id,
                        validation_clock=CLOCK,
                        upload_root=str(tmp_path / "uploads"),
                    )
                assert err.value.status_code == 409
                assert not db.in_transaction()
                assert db.scalar(select(func.count()).select_from(RunGateEvaluation)) == gate_count
                assert db.scalar(select(func.count()).select_from(RunGateBlocker)) == blocker_count
                assert (
                    db.scalar(
                        select(func.count())
                        .select_from(AuditEvent)
                        .where(AuditEvent.event_type == "workflow.gate.evaluated")
                    )
                    == audit_count
                )
                db.rollback()
