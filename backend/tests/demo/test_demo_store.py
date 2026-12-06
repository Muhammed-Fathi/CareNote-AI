"""Unit tests for the isolated SQLite ``DemoStore`` two-phase decision lifecycle.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4, uuid5

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.agents import state as S
from app.core.config import Settings
from app.core.enums import (
    FactField,
    MeasureType,
    ObservationSource,
    TrustLevel,
    Unit,
    ValidationState,
)
from app.core.errors import ApiError, ErrorCode
from app.services.demo_store import (
    DEMO_TASK_NAMESPACE,
    DemoInAppNotificationRow,
    DemoStore,
    assert_isolated_from_app_db,
    build_task_identity,
)

RUN = str(uuid4())
PATIENT = "11111111-1111-4111-8111-111111111111"
DOCTOR = "2dba488a-1af9-5ce5-941c-d02af58fd501"
DOC_ID = "c0ffee00-0000-4000-8000-000000000001"
OBS_ID = str(uuid4())
AS_OF = "2026-11-14T12:00:00Z"
VALIDATED = "2026-12-06T12:00:00Z"
DECIDED = "2026-12-06T12:00:05Z"


def _sha(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def _settings(tmp_path: Path, *, same_db: bool = False) -> Settings:
    app_url = f"sqlite:///{(tmp_path / 'app.db').as_posix()}"
    demo_url = app_url if same_db else f"sqlite:///{(tmp_path / 'demo.db').as_posix()}"
    return Settings(
        app_env="test",
        demo_mode=True,
        demo_workflow_enabled=True,
        database_url=app_url,
        demo_workflow_database_url=demo_url,
    )


def _awaiting_state(run_id: str = RUN) -> S.SharedGraphState:
    identity = S.RunIdentity(
        run_id=run_id,
        thread_id=run_id,
        patient_id=PATIENT,
        doctor_id=DOCTOR,
        workflow_version="1.0.0",
        state_schema_version="1.0.0",
        policy_version="demo-policy-1.1.0",
        mapping_version="map-1.0.0",
        as_of_utc=AS_OF,
        idempotency_key=_sha(f"idem-{run_id}"),
        started_at=AS_OF,
    )
    manifest = S.SelectedSourceManifest.build(
        document_ids=[DOC_ID],
        documents=[
            S.SelectedDocumentRef(
                document_id=DOC_ID, source_sha256="a" * 64, source_status="verified"
            )
        ],
        observation_ids=[OBS_ID],
        observations=[
            S.SelectedObservationRef(
                observation_id=OBS_ID,
                trust_level=TrustLevel.SELF_REPORTED_VALIDATED,
                observation_created_at="2026-11-05T08:00:00Z",
            )
        ],
        omission_document_ids=[],
        omissions=[],
    )
    obs = S.ObservationView(
        observation_id=OBS_ID,
        patient_id=PATIENT,
        role=S.ObservationRole.SELECTED_CURRENT,
        measure_type=MeasureType.SYSTOLIC_BP,
        value="121",
        unit=Unit.MMHG,
        measured_at="2026-11-05T08:00:00Z",
        source=ObservationSource.PATIENT_CHECKIN,
        validation=ValidationState.OK,
        trust_level=TrustLevel.SELF_REPORTED_VALIDATED,
    )
    fact = S.VerifiedFact(
        fact_id=str(uuid4()),
        document_id=DOC_ID,
        patient_id=PATIENT,
        field_name=FactField.VALUE,
        normalized_value="13.4",
        unit="g/dL",
    )
    gate = S.GateEvaluationRef(
        run_id=run_id,
        patient_id=PATIENT,
        doctor_id=DOCTOR,
        gate_version="1.0.0",
        input_fingerprint_sha256=_sha("gate"),
        decision=S.GateDecision.PROCEED,
        issues=[],
        historical_excluded_vi002_ids=[],
        blocking_fact_count=0,
        replayed=False,
    )
    draft = S.DraftSummary(
        draft_id=str(uuid4()),
        provider=S.DraftProvider.DETERMINISTIC_FALLBACK,
        execution_status=S.DraftExecutionStatus.FALLBACK_NO_MODEL,
        prompt_version="draft-v1",
        claims=[
            S.ClaimCitation(
                text="Systolic BP: 121 mmHg on 2026-11-05 (self-reported).",
                evidence=[
                    S.ProvenanceRef(kind=S.ProvenanceKind.OBSERVATION, observation_id=OBS_ID)
                ],
            )
        ],
        created_at=VALIDATED,
    )
    gate_event = S.NodeEvent(
        node=S.NodeName.FACT_VERIFY_GATE,
        attempt=1,
        started_at=VALIDATED,
        ended_at=VALIDATED,
        outcome=S.NodeOutcome.OK,
        tools_called=[],
        detail=S.GateDetail(decision="proceed", blocking_fact_count=0, issue_types=[]),
    )
    return S.SharedGraphState(
        identity=identity,
        selection=manifest,
        status=S.RunStatus.AWAITING_DECISION,
        current_node=S.NodeName.CLINICIAN_APPROVAL,
        last_validated_at_utc=VALIDATED,
        observations=[obs],
        verified_facts=[fact],
        verification_gate=gate,
        draft_summary=draft,
        events=[gate_event],
        updated_at=VALIDATED,
    )


def _task_draft(state: S.SharedGraphState, decision_id: str) -> S.TaskDraft:
    action_key, task_id = build_task_identity(
        workflow_version=state.identity.workflow_version,
        patient_id=state.patient_id,
        decision_id=decision_id,
    )
    return S.TaskDraft(
        action_key=action_key,
        task_id=task_id,
        title="Review synthetic follow-up check-in",
        due_date="2026-11-21",
        notification_text="Approved synthetic follow-up summary is available.",
    )


def _finalizing_state(
    pre: S.SharedGraphState, decision_id: str, decision: S.ApprovalChoice = S.ApprovalChoice.APPROVE
) -> tuple[S.SharedGraphState, S.TaskDraft | None]:
    is_reject = decision is S.ApprovalChoice.REJECT
    task = None if is_reject else _task_draft(pre, decision_id)
    approval = S.ApprovalDecision(
        decision_id=decision_id,
        decision=decision,
        doctor_id=DOCTOR,
        decided_at=DECIDED,
    )
    payload = pre.model_dump(mode="json")
    payload.update(
        {
            "status": S.RunStatus.COMPLETED.value if is_reject else S.RunStatus.FINALIZING.value,
            "current_node": (
                S.NodeName.CLINICIAN_APPROVAL.value
                if is_reject
                else S.NodeName.FINALIZE_ACTIONS.value
            ),
            "approval": approval.model_dump(mode="json"),
            "pending_tasks": [task.model_dump(mode="json")] if task else [],
            "updated_at": DECIDED,
        }
    )
    return S.SharedGraphState.model_validate_json(json.dumps(payload)), task


def test_store_refuses_application_database_url(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="must not point at"):
        assert_isolated_from_app_db(_settings(tmp_path, same_db=True))
    assert_isolated_from_app_db(_settings(tmp_path))


def test_store_creates_only_four_demo_tables(tmp_path: Path) -> None:
    store = DemoStore(_settings(tmp_path))
    try:
        names = set(inspect(store.engine).get_table_names())
        assert names == {
            "demo_run_snapshot",
            "demo_approval_decision",
            "demo_follow_up_task",
            "demo_in_app_notification",
        }
        assert not (tmp_path / "app.db").exists()
    finally:
        store.dispose()


def test_task_identity_is_deterministic_uuidv5_bound_to_decision() -> None:
    d1, d2 = str(uuid4()), str(uuid4())
    k1, t1 = build_task_identity(workflow_version="1.0.0", patient_id=PATIENT, decision_id=d1)
    k1_again, t1_again = build_task_identity(
        workflow_version="1.0.0", patient_id=PATIENT, decision_id=d1
    )
    _, t2 = build_task_identity(workflow_version="1.0.0", patient_id=PATIENT, decision_id=d2)
    assert (k1, t1) == (k1_again, t1_again)
    assert t1 == str(uuid5(DEMO_TASK_NAMESPACE, k1))
    assert t1 != t2
    assert uuid5(DEMO_TASK_NAMESPACE, k1).version == 5


def test_snapshot_round_trip_and_client_request_lookup(tmp_path: Path) -> None:
    store = DemoStore(_settings(tmp_path))
    try:
        pre = _awaiting_state()
        store.save_snapshot(
            pre, banner="Template summary", provider_mode="auto", client_request_id="req-1"
        )
        loaded = store.get_snapshot(RUN)
        assert loaded is not None
        assert loaded.state == pre
        assert loaded.state.verification_gate is not None
        assert loaded.state.verification_gate.decision is S.GateDecision.PROCEED
        assert loaded.banner == "Template summary"
        assert store.get_snapshot_by_request_key(pre.identity.idempotency_key) == loaded
        by_client = store.get_snapshot_by_client_request(
            doctor_id=DOCTOR, patient_id=PATIENT, client_request_id="req-1"
        )
        assert by_client == loaded
        assert (
            store.get_snapshot_by_client_request(
                doctor_id=str(uuid4()), patient_id=PATIENT, client_request_id="req-1"
            )
            is None
        )
        assert store.list_snapshots(
            doctor_id=DOCTOR, allowed_patient_ids=[PATIENT], status="awaiting_decision"
        ) == [loaded]
        assert (
            store.list_snapshots(doctor_id=DOCTOR, allowed_patient_ids=[str(uuid4())], status=None)
            == []
        )
    finally:
        store.dispose()


def test_phase_a_requires_existing_awaiting_snapshot_and_matching_doctor(tmp_path: Path) -> None:
    store = DemoStore(_settings(tmp_path))
    try:
        pre = _awaiting_state()
        decision_id = str(uuid4())
        phase_a, _ = _finalizing_state(pre, decision_id)
        with pytest.raises(ApiError) as missing:
            store.record_decision_phase_a(
                state=phase_a,
                decision_id=decision_id,
                decision="approve",
                edited_summary=None,
                reason=None,
                doctor_id=DOCTOR,
                decided_at=DECIDED,
                request_fingerprint=_sha("fp"),
                task_request={},
                banner=None,
                dropped_claim_count=0,
                final_summary="x",
            )
        assert missing.value.status_code == 404

        store.save_snapshot(pre, client_request_id="req-1")
        with pytest.raises(ApiError) as wrong_doctor:
            store.record_decision_phase_a(
                state=phase_a,
                decision_id=decision_id,
                decision="approve",
                edited_summary=None,
                reason=None,
                doctor_id=str(uuid4()),
                decided_at=DECIDED,
                request_fingerprint=_sha("fp"),
                task_request={},
                banner=None,
                dropped_claim_count=0,
                final_summary="x",
            )
        assert wrong_doctor.value.status_code == 403
    finally:
        store.dispose()


def test_two_phase_decision_is_idempotent_and_conflicts_fail_closed(tmp_path: Path) -> None:
    store = DemoStore(_settings(tmp_path))
    try:
        pre = _awaiting_state()
        store.save_snapshot(pre, client_request_id="req-1")
        decision_id = str(uuid4())
        phase_a, task = _finalizing_state(pre, decision_id)
        assert task is not None
        fp = _sha("request-fingerprint")
        summary_text = pre.draft_summary.claims[0].text if pre.draft_summary else ""

        record, replayed = store.record_decision_phase_a(
            state=phase_a,
            decision_id=decision_id,
            decision="approve",
            edited_summary=None,
            reason="Reviewed synthetic evidence.",
            doctor_id=DOCTOR,
            decided_at=DECIDED,
            request_fingerprint=fp,
            task_request={"create_follow_up_task": True},
            banner=None,
            dropped_claim_count=0,
            final_summary=summary_text,
        )
        assert replayed is False
        # Crash window after Phase A: decision is durable, zero tasks exist yet.
        assert store.list_tasks(allowed_patient_ids=[PATIENT]) == []
        again, replayed_again = store.record_decision_phase_a(
            state=phase_a,
            decision_id=str(uuid4()),  # ignored on exact fingerprint replay
            decision="approve",
            edited_summary=None,
            reason="Reviewed synthetic evidence.",
            doctor_id=DOCTOR,
            decided_at=DECIDED,
            request_fingerprint=fp,
            task_request={"create_follow_up_task": True},
            banner=None,
            dropped_claim_count=0,
            final_summary=summary_text,
        )
        assert replayed_again is True
        assert again.decision_id == record.decision_id == decision_id

        with pytest.raises(ApiError) as conflict:
            store.record_decision_phase_a(
                state=phase_a,
                decision_id=str(uuid4()),
                decision="reject",
                edited_summary=None,
                reason=None,
                doctor_id=DOCTOR,
                decided_at=DECIDED,
                request_fingerprint=_sha("different"),
                task_request={},
                banner=None,
                dropped_claim_count=0,
                final_summary=None,
            )
        assert conflict.value.status_code == 409
        assert conflict.value.code is ErrorCode.APPROVAL_CONFLICT

        completed = S.SharedGraphState.model_validate_json(
            json.dumps(
                {
                    **phase_a.model_dump(mode="json"),
                    "status": S.RunStatus.COMPLETED.value,
                    "current_node": S.NodeName.FINALIZE_ACTIONS.value,
                    "pending_tasks": [task.model_dump(mode="json")],
                    "created_task_ids": [task.task_id],
                }
            )
        )
        tasks_first = store.finalize_phase_b(
            state=completed,
            decision_row=record,
            task_draft=task,
            final_summary=summary_text,
            created_at=DECIDED,
            banner=None,
            dropped_claim_count=0,
        )
        tasks_second = store.finalize_phase_b(
            state=completed,
            decision_row=record,
            task_draft=task,
            final_summary=summary_text,
            created_at=DECIDED,
            banner=None,
            dropped_claim_count=0,
        )
        assert tasks_first == tasks_second
        assert len(tasks_first) == 1
        assert tasks_first[0].task_id == task.task_id

        with Session(store.engine) as session:
            notifications = session.scalar(
                select(func.count()).select_from(DemoInAppNotificationRow)
            )
            assert notifications == 1

        done = store.complete_task(task.task_id, completed_at="2026-12-06T12:05:00Z")
        assert done is not None and done.status == "completed"
        done_again = store.complete_task(task.task_id, completed_at="2026-12-06T12:09:00Z")
        assert done_again is not None
        assert done_again.completed_at == done.completed_at == "2026-12-06T12:05:00Z"
        assert store.list_tasks(allowed_patient_ids=[PATIENT], status="open") == []
        assert store.complete_task(str(uuid4()), completed_at=DECIDED) is None
    finally:
        store.dispose()


def test_rejected_run_cannot_create_task_or_notification(tmp_path: Path) -> None:
    store = DemoStore(_settings(tmp_path))
    try:
        run_id = str(uuid4())
        pre = _awaiting_state(run_id)
        store.save_snapshot(pre, client_request_id="req-reject")
        decision_id = str(uuid4())
        phase_a, _ = _finalizing_state(pre, decision_id, S.ApprovalChoice.REJECT)
        record, replayed = store.record_decision_phase_a(
            state=phase_a,
            decision_id=decision_id,
            decision="reject",
            edited_summary=None,
            reason="Synthetic rejection",
            doctor_id=DOCTOR,
            decided_at=DECIDED,
            request_fingerprint=_sha("reject"),
            task_request={},
            banner=None,
            dropped_claim_count=0,
            final_summary=None,
        )
        assert replayed is False
        forged_task = _task_draft(pre, decision_id)
        with pytest.raises(ApiError) as refused:
            store.finalize_phase_b(
                state=phase_a,
                decision_row=record,
                task_draft=forged_task,
                final_summary=None,
                created_at=DECIDED,
                banner=None,
                dropped_claim_count=0,
            )
        assert refused.value.code is ErrorCode.APPROVAL_REQUIRED

        completed = S.SharedGraphState.model_validate_json(
            json.dumps({**phase_a.model_dump(mode="json"), "pending_tasks": []})
        )
        assert (
            store.finalize_phase_b(
                state=completed,
                decision_row=record,
                task_draft=None,
                final_summary=None,
                created_at=DECIDED,
                banner=None,
                dropped_claim_count=0,
            )
            == []
        )
        assert store.get_snapshot(run_id).final_summary is None  # type: ignore[union-attr]
        with Session(store.engine) as session:
            assert session.scalar(select(func.count()).select_from(DemoInAppNotificationRow)) == 0
    finally:
        store.dispose()


def test_finalize_without_committed_decision_is_refused(tmp_path: Path) -> None:
    store = DemoStore(_settings(tmp_path))
    try:
        pre = _awaiting_state()
        store.save_snapshot(pre)
        decision_id = str(uuid4())
        phase_a, task = _finalizing_state(pre, decision_id)
        from app.services.demo_store import DemoDecisionRecord

        fake = DemoDecisionRecord(
            decision_id=decision_id,
            workflow_run_id=RUN,
            patient_id=PATIENT,
            doctor_id=DOCTOR,
            decision="approve",
            edited_summary=None,
            reason=None,
            request_fingerprint_sha256=_sha("fp"),
            task_request_json="{}",
            decided_at=DECIDED,
        )
        with pytest.raises(ApiError) as excinfo:
            store.finalize_phase_b(
                state=phase_a,
                decision_row=fake,
                task_draft=task,
                final_summary="x",
                created_at=DECIDED,
                banner=None,
                dropped_claim_count=0,
            )
        assert excinfo.value.status_code == 409
        assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED
    finally:
        store.dispose()
