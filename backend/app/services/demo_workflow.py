"""Single-process academic demo workflow orchestration service.

Reuses accepted services without modifying their transaction ownership:
* Scope: ``PrincipalDep`` + live ``require_assigned_patient`` / ``require_self_patient``.
* Readiness: ``p4_document_preflight.inspect_selected_document_verification``
  (read-only) + P3 ``open_issues`` + ``observation_to_read``.
* Run creation: ``p5_run_foundation.create_run_foundation`` (fresh session,
  caller commit, live auth clock) — unverified selections fail BEFORE F0 so
  Case C persists zero runs and returns ``409 E_UNVERIFIED_FACT``.
* Execution: ``app.agents.demo_graph.DemoGraphRunner`` (real LangGraph over F1,
  F2, S1 tools, grounded LLM/fallback, ``interrupt()``, finalize).
* Persistence: ``DemoStore`` (separate SQLite file) + existing ``workflow_run``
  status columns only. No cross-database atomicity is claimed.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.agents.demo_graph import (
    DemoGraphRunner,
    GraphRunContext,
    ResumeDecisionInput,
    build_initial_state,
    build_task_draft,
    requeue_run_for_gate_revalidation,
    sync_app_run_status,
)
from app.agents.state import (
    ApprovalChoice,
    ApprovalDecision,
    DraftExecutionStatus,
    DraftProvider,
    HaltReason,
    NodeName,
    RunStatus,
    SharedGraphState,
)
from app.core.clock import format_utc, parse_utc
from app.core.config import SUPPORTED_LOCAL_MODEL, Settings
from app.core.enums import ExtractionPath, Role, ValidationState
from app.core.errors import ApiError, ErrorCode
from app.core.policies import (
    Principal,
    require_assigned_patient,
    require_doctor,
    require_self_patient,
    self_patient_id,
)
from app.db.models import (
    Document,
    ExtractedFact,
    Observation,
    Patient,
    WorkflowRun,
)
from app.llm.contracts import FALLBACK_BANNER
from app.schemas.demo_workflow import (
    ApprovedFollowUpView,
    DemoCaseStatus,
    DemoDecisionRequest,
    DemoDocumentListResponse,
    DemoReviewResultView,
    DemoRunCreateRequest,
    DemoRunListResponse,
    DemoRunSummary,
    DemoRunView,
    DemoWorkflowStatusResponse,
    DocumentReadinessItem,
    DraftingStatusView,
    DraftView,
    EvidenceBundleView,
    FollowUpListResponse,
    FollowUpTaskView,
    GateView,
    PatientReadinessResponse,
    SelectionView,
    TaskCompleteResponse,
    TaskListResponse,
)
from app.schemas.document import EvidenceRef, VerificationIssue
from app.services.checkins import observation_to_read
from app.services.demo_review import ratified_demo_review_policy_view
from app.services.demo_store import (
    DemoDecisionRecord,
    DemoSnapshot,
    DemoStore,
    DemoTaskRecord,
    decision_fingerprint,
)
from app.services.documents.quality import decode_fact_ids, open_issues
from app.services.p4_document_preflight import inspect_selected_document_verification
from app.services.p4_recovery_selection_candidate import CandidateDoctorOmission
from app.services.p5_run_foundation import OMISSION_REASON, create_run_foundation
from app.services.seed import DEMO_CASES

#: Pinned synthetic evaluation clock matching the labelled Nov 2026 fixtures.
#: It fixes historical comparison windows only; it activates no review rule.
DEMO_EVALUATION_AS_OF_UTC = "2026-11-14T12:00:00Z"

DEMO_LIMITATIONS: list[str] = [
    "At least one doctor-verified document is required per run (accepted F0 refuses empty or unverified selections).",
    "Demo review prompts (DR-001/003/005/008/009) use owner-ratified arbitrary synthetic parameters (PR #49 comment 7456002511) read-only via the frozen RB2 evaluator over F2/RB1-scoped stored evidence; the general runtime policy stays unapproved, SharedGraphState.review_flags stays [], no review_item rows are written, and any DR-006 conflict denies the whole invocation.",
    "Single-process sequential lifecycle; no multi-worker concurrency. LangGraph checkpoints live in process memory only; awaiting_decision runs re-seed clinician_approval from the isolated SQLite snapshot rather than restoring durable LangGraph checkpoints.",
    "POST /api/v1/demo/reset returns 409 E_DEMO_RESET_BLOCKED once F0 workflow history exists (accepted B5 guard).",
]


def _validate_uuid_text(value: str, label: str = "identifier") -> str:
    import uuid

    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        raise ApiError(400, ErrorCode.VALIDATION, f"Invalid {label}.") from None
    if str(parsed) != value:
        raise ApiError(400, ErrorCode.VALIDATION, f"Invalid {label}.")
    return value


class DemoWorkflowService:
    def __init__(
        self, *, settings: Settings, app_engine: Engine, store: DemoStore, runner: DemoGraphRunner
    ) -> None:
        self.settings = settings
        self.app_engine = app_engine
        self.store = store
        self.runner = runner

    # -- live app.db authority helpers ---------------------------------------#

    @staticmethod
    def _doctor_patient(db: Session, principal: Principal, patient_id: str) -> Patient:
        require_doctor(principal)
        patient = db.get(Patient, _validate_uuid_text(patient_id, "patient_id"))
        if patient is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "Patient record is not available.")
        require_assigned_patient(principal, assigned_doctor_id=patient.assigned_doctor_id)
        if patient.data_source != "synthetic_fixture":
            raise ApiError(403, ErrorCode.FORBIDDEN, "Only synthetic demo records are supported.")
        return patient

    @staticmethod
    def _scoped_patient_ids(db: Session, principal: Principal, patient_id: str | None) -> list[str]:
        if principal.role is Role.PATIENT:
            own = self_patient_id(principal)
            if patient_id is not None:
                require_self_patient(principal, patient_id=patient_id)
            return [own]
        require_doctor(principal)
        if patient_id is not None:
            patient = DemoWorkflowService._doctor_patient(db, principal, patient_id)
            return [patient.id]
        return list(
            db.execute(
                select(Patient.id)
                .where(Patient.assigned_doctor_id == principal.user_id)
                .order_by(Patient.id)
            ).scalars()
        )

    def _context(
        self,
        *,
        principal: Principal,
        now: datetime,
        provider_mode: str = "auto",
        patient_alias: str = "Synthetic patient",
    ) -> GraphRunContext:
        mode = (
            provider_mode
            if provider_mode in {"auto", "ollama", "deterministic_fallback"}
            else "auto"
        )
        return GraphRunContext(
            principal=principal,
            app_engine=self.app_engine,
            settings=self.settings,
            validation_clock=now,
            auth_clock=lambda: now,
            provider_mode=mode,  # type: ignore[arg-type]
            patient_alias=patient_alias[:80],
        )

    # -- status / documents / readiness --------------------------------------#

    def status(self, *, principal: Principal) -> DemoWorkflowStatusResponse:
        del principal
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as db:
            cases: list[DemoCaseStatus] = []
            for case_id, external_ref in DEMO_CASES.items():
                patient = db.execute(
                    select(Patient).where(Patient.external_ref == external_ref)
                ).scalar_one_or_none()
                cases.append(
                    DemoCaseStatus(
                        case_id=case_id,
                        external_ref=external_ref,
                        patient_id=patient.id if patient else None,
                        seeded=patient is not None,
                    )
                )
        ollama_ok = False
        if self.settings.ollama_model:
            from app.llm.ollama import OllamaProvider

            try:
                probe = OllamaProvider(
                    base_url=self.settings.ollama_base_url,
                    model=self.settings.ollama_model,
                    timeout_seconds=min(2.0, self.settings.ollama_timeout_seconds),
                )
                ollama_ok = probe.probe(timeout=2.0) == "ok"
            except ValueError:
                ollama_ok = False
        active = "ollama" if ollama_ok else "deterministic_fallback"
        return DemoWorkflowStatusResponse(
            as_of_utc=DEMO_EVALUATION_AS_OF_UTC,
            demo_review=ratified_demo_review_policy_view(),
            drafting=DraftingStatusView(
                ollama_configured=bool(self.settings.ollama_model),
                ollama_base_url=self.settings.ollama_base_url,
                configured_model=self.settings.ollama_model,
                supported_local_model=SUPPORTED_LOCAL_MODEL,
                fallback_enabled=self.settings.llm_fallback_enabled,
                active_mode=active,
            ),
            cases=cases,
            limitations=list(DEMO_LIMITATIONS),
        )

    def list_documents(
        self, db: Session, *, principal: Principal, patient_id: str | None
    ) -> DemoDocumentListResponse:
        from app.api.v1.documents.read import read_document

        if principal.role is Role.PATIENT:
            own = self_patient_id(principal)
            if patient_id is not None:
                require_self_patient(principal, patient_id=patient_id)
            resolved_id = own
        else:
            if patient_id is None:
                raise ApiError(400, ErrorCode.VALIDATION, "patient_id query parameter is required.")
            resolved_id = self._doctor_patient(db, principal, patient_id).id
        rows = list(
            db.execute(
                select(Document)
                .where(Document.patient_id == resolved_id)
                .order_by(Document.uploaded_at.desc(), Document.id)
            ).scalars()
        )
        items = [read_document(row.id, principal, db) for row in rows]
        return DemoDocumentListResponse(patient_id=resolved_id, items=items)

    @staticmethod
    def _issue_views(db: Session, document: Document) -> list[VerificationIssue]:
        facts = list(
            db.execute(
                select(ExtractedFact)
                .where(ExtractedFact.document_id == document.id)
                .order_by(ExtractedFact.page_index, ExtractedFact.char_start, ExtractedFact.id)
            ).scalars()
        )
        by_id = {fact.id: fact for fact in facts}
        fallback_extractor = next(
            (
                fact.extractor
                for fact in facts
                if fact.extractor in {ExtractionPath.PYPDF.value, ExtractionPath.TESSERACT.value}
            ),
            ExtractionPath.PYPDF.value,
        )
        views: list[VerificationIssue] = []
        for row in open_issues(db, document=document):
            linked = [fid for fid in decode_fact_ids(row.fact_ids) if fid in by_id][:8]
            evidence = [
                EvidenceRef(
                    kind="document_span",
                    document_id=document.id,
                    page_index=by_id[fid].page_index,
                    char_start=by_id[fid].char_start,
                    char_end=by_id[fid].char_end,
                    raw_text=by_id[fid].raw_text,
                    extractor=by_id[fid].extractor,
                )
                for fid in linked
            ] or [
                EvidenceRef(
                    kind="document_span",
                    document_id=document.id,
                    extractor=fallback_extractor,
                )
            ]
            views.append(
                VerificationIssue(
                    issue_id=row.id,
                    issue_type=row.issue_type,
                    reason_code=row.reason_code,
                    blocking=True,
                    message=row.message,
                    document_id=document.id,
                    fact_ids=linked,
                    evidence=evidence,
                    created_at=row.created_at,
                )
            )
        return views

    def readiness(
        self, db: Session, *, principal: Principal, patient_id: str
    ) -> PatientReadinessResponse:
        from app.api.v1.documents.read import read_document

        patient = self._doctor_patient(db, principal, patient_id)
        as_of = parse_utc(DEMO_EVALUATION_AS_OF_UTC)
        window_start = format_utc(as_of - timedelta(days=365))
        documents = list(
            db.execute(
                select(Document)
                .where(Document.patient_id == patient.id)
                .order_by(Document.uploaded_at.desc(), Document.id)
            ).scalars()
        )
        items: list[DocumentReadinessItem] = []
        for document in documents:
            preflight = inspect_selected_document_verification(
                db,
                principal=principal,
                patient_id=patient.id,
                document_ids=(document.id,),
            )
            items.append(
                DocumentReadinessItem(
                    meta=read_document(document.id, principal, db),
                    active_fact_count=preflight.active_fact_count,
                    verified_fact_count=preflight.verified_fact_count,
                    selectable=preflight.candidate_documents_clear,
                    blocking_reasons=[block.reason_code for block in preflight.blockers],
                    verification_issues=self._issue_views(db, document),
                )
            )
        observations = list(
            db.execute(
                select(Observation)
                .where(
                    Observation.patient_id == patient.id,
                    Observation.validation != ValidationState.REJECTED.value,
                    Observation.measured_at >= window_start,
                    Observation.measured_at <= DEMO_EVALUATION_AS_OF_UTC,
                )
                .order_by(Observation.measured_at.desc(), Observation.id.desc())
                .limit(50)
            ).scalars()
        )
        latest_by_measure: dict[str, str] = {}
        for row in observations:
            latest_by_measure.setdefault(row.measure_type, row.id)
        default_ids = sorted(latest_by_measure.values())[:6]
        return PatientReadinessResponse(
            patient_id=patient.id,
            as_of_utc=DEMO_EVALUATION_AS_OF_UTC,
            documents=items,
            recent_observations=[observation_to_read(row) for row in observations],
            default_observation_ids=default_ids,
        )

    # -- run creation / execution --------------------------------------------#

    def create_run(
        self,
        *,
        principal: Principal,
        payload: DemoRunCreateRequest,
        client_request_id: str,
        now: datetime,
        auth_clock: Callable[[], datetime],
    ) -> tuple[DemoRunView, bool]:
        """Preflight -> F0 -> real LangGraph until pause/halt. Returns (view, replayed)."""
        require_doctor(principal)
        # 1) Read-only preflight on the request session (rolled back, never F0).
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as check_db:
            patient = self._doctor_patient(check_db, principal, payload.patient_id)
            preflight = inspect_selected_document_verification(
                check_db,
                principal=principal,
                patient_id=patient.id,
                document_ids=tuple(sorted(payload.document_ids)),
            )
            if not preflight.candidate_documents_clear:
                details = []
                for block in preflight.blockers:
                    doc = check_db.get(Document, block.document_id)
                    issues = (
                        [view.model_dump(mode="json") for view in self._issue_views(check_db, doc)]
                        if doc is not None
                        else []
                    )
                    details.append(
                        {
                            "field": "document_ids",
                            "reason": block.reason_code,
                            "document_id": block.document_id,
                            "verification_issues": issues[:8],
                        }
                    )
                raise ApiError(
                    409,
                    ErrorCode.UNVERIFIED_FACT,
                    "Selected document evidence is not doctor-verified and clear of open blockers.",
                    details=details,
                )
            alias = patient.display_name or "Synthetic patient"
            # Verify the F0 row still binds this doctor/patient before any
            # demo-layer replay short-circuit.
            existing_demo = self.store.get_snapshot_by_client_request(
                doctor_id=principal.user_id,
                patient_id=patient.id,
                client_request_id=client_request_id,
            )
            if existing_demo is not None:
                stored_run = check_db.get(WorkflowRun, existing_demo.run_id)
                if (
                    stored_run is None
                    or stored_run.idempotency_key != existing_demo.request_key
                    or stored_run.doctor_id != principal.user_id
                ):
                    raise ApiError(
                        409,
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "Stored run identity no longer matches the F0 record.",
                    )

        if existing_demo is not None:
            sel = existing_demo.state.selection
            same_selection = (
                sel.document_ids == sorted(payload.document_ids)
                and sel.observation_ids == sorted(payload.observation_ids)
                and sel.omission_document_ids == sorted(payload.omission_document_ids)
                and existing_demo.state.identity.as_of_utc == DEMO_EVALUATION_AS_OF_UTC
            )
            if not same_selection:
                raise ApiError(
                    409,
                    ErrorCode.IDEMPOTENCY_CONFLICT,
                    "Run request conflicts with saved selection.",
                )
            return self._run_view(existing_demo, replayed=True), True

        # 2) F0 in a fresh clean session; caller commits after projecting S0.
        omissions = tuple(
            CandidateDoctorOmission(terminal_document_id=doc_id, reason_code=OMISSION_REASON)
            for doc_id in sorted(payload.omission_document_ids)
        )
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as f0_db:
            try:
                receipt = create_run_foundation(
                    f0_db,
                    principal=principal,
                    patient_id=payload.patient_id,
                    document_ids=tuple(sorted(payload.document_ids)),
                    observation_ids=tuple(sorted(payload.observation_ids)),
                    omissions=omissions,
                    client_request_id=client_request_id,
                    as_of_utc=parse_utc(DEMO_EVALUATION_AS_OF_UTC),
                    auth_clock=auth_clock,
                )
                run_row = f0_db.get(WorkflowRun, receipt.run_id)
                if run_row is None:  # pragma: no cover - defensive
                    raise ApiError(500, ErrorCode.INTERNAL, "Run foundation row missing.")
                initial = build_initial_state(f0_db, run_row)
                f0_db.commit()
            except BaseException:
                f0_db.rollback()
                raise

        ctx = self._context(
            principal=principal, now=now, provider_mode=payload.provider, patient_alias=alias
        )
        final_state = self._execute_and_persist(initial, ctx, client_request_id=client_request_id)
        snapshot = self.store.get_snapshot(final_state.run_id)
        assert snapshot is not None
        return self._run_view(snapshot, replayed=False), False

    def _execute_and_persist(
        self,
        state: SharedGraphState,
        ctx: GraphRunContext,
        *,
        client_request_id: str | None = None,
        from_gate: bool = False,
    ) -> SharedGraphState:
        captured_review: list[DemoReviewResultView] = []
        exec_ctx = replace(ctx, review_sink=captured_review.append)
        try:
            result = (
                self.runner.revalidate_from_gate(state, exec_ctx)
                if from_gate
                else self.runner.run_until_pause(state, exec_ctx)
            )
            final_state = result.state
        except ApiError as exc:
            # Fail closed: producer/evidence error after F0 persists a terminal
            # error snapshot with no draft, no approval and no task.
            final_state = self._terminal_failure_state(state, ctx, exc)
        if captured_review:
            demo_review = captured_review[-1]
        elif final_state.status is RunStatus.NEEDS_VERIFICATION:
            demo_review = DemoReviewResultView.not_executed("fact_verification_gate_not_proceed")
        else:
            demo_review = DemoReviewResultView.not_executed("review_rules_node_not_reached")
        self.store.save_snapshot(
            final_state,
            dropped_claim_count=int(final_state.model_metadata.get("dropped_claim_count", "0")),
            provider_mode=ctx.provider_mode,
            client_request_id=client_request_id,
            demo_review=demo_review.model_dump(mode="json"),
        )
        sync_app_run_status(self.app_engine, final_state, principal=ctx.principal)
        return final_state

    @staticmethod
    def _terminal_failure_state(
        state: SharedGraphState, ctx: GraphRunContext, exc: ApiError
    ) -> SharedGraphState:
        from app.agents.demo_graph import _error, _event, _monotonic_stamp, _validated_state
        from app.agents.state import NodeOutcome

        node = state.current_node or NodeName.INTAKE_VALIDATE
        err = _error(
            state,
            ctx,
            code=exc.code.value,
            node=node if node in NodeName else NodeName.INTAKE_VALIDATE,
            message=exc.detail,
            retryable=False,
        )
        events = list(state.events)
        if not events or events[-1].node is not NodeName.HALTED:
            events.append(_event(state, ctx, node=NodeName.HALTED, outcome=NodeOutcome.HALTED))
        return _validated_state(
            state,
            status=RunStatus.FAILED_TERMINAL,
            current_node=NodeName.HALTED,
            halt_reason=HaltReason.RETRY_EXHAUSTED,
            draft_summary=None,
            approval=None,
            pending_tasks=[],
            created_task_ids=[],
            comparisons=state.comparisons if state.evaluable_evidence else [],
            errors=[*state.errors, err][-10:],
            events=events[-40:],
            updated_at=_monotonic_stamp(state, ctx),
        )

    def get_run(self, *, principal: Principal, run_id: str) -> DemoRunView:
        require_doctor(principal)
        snapshot = self.store.get_snapshot(_validate_uuid_text(run_id, "run_id"))
        if snapshot is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as db:
            self._doctor_patient(db, principal, snapshot.patient_id)
            if snapshot.doctor_id != principal.user_id:
                raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
        return self._run_view(snapshot, replayed=False)

    def list_runs(
        self, *, principal: Principal, patient_id: str | None, status: str | None
    ) -> DemoRunListResponse:
        require_doctor(principal)
        if status is not None and status not in {item.value for item in RunStatus}:
            raise ApiError(400, ErrorCode.VALIDATION, "Invalid run status filter.")
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as db:
            allowed = self._scoped_patient_ids(db, principal, patient_id)
        snapshots = self.store.list_snapshots(
            doctor_id=principal.user_id,
            allowed_patient_ids=allowed,
            patient_id=patient_id,
            status=status,
        )
        items: list[DemoRunSummary] = []
        for snap in snapshots:
            decision = self.store.get_decision(snap.run_id)
            tasks = self.store.list_tasks(allowed_patient_ids=[snap.patient_id])
            count = sum(1 for task in tasks if task.workflow_run_id == snap.run_id)
            review = self._snapshot_review(snap)
            items.append(
                DemoRunSummary(
                    run_id=snap.run_id,
                    patient_id=snap.patient_id,
                    doctor_id=snap.doctor_id,
                    status=snap.state.status,
                    halt_reason=snap.state.halt_reason,
                    as_of_utc=snap.state.identity.as_of_utc,
                    provider=(
                        snap.state.draft_summary.provider.value
                        if snap.state.draft_summary
                        else None
                    ),
                    decision=decision.decision if decision else None,  # type: ignore[arg-type]
                    task_count=count,
                    demo_review_status=review.execution_status,
                    demo_review_item_count=len(review.items),
                    updated_at=snap.updated_at,
                )
            )
        return DemoRunListResponse(items=items)

    def revalidate_run(self, *, principal: Principal, run_id: str, now: datetime) -> DemoRunView:
        require_doctor(principal)
        snapshot = self.store.get_snapshot(_validate_uuid_text(run_id, "run_id"))
        if snapshot is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as db:
            patient = self._doctor_patient(db, principal, snapshot.patient_id)
        if snapshot.doctor_id != principal.user_id:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
        if snapshot.state.status is not RunStatus.NEEDS_VERIFICATION:
            raise ApiError(
                409,
                ErrorCode.RUN_NOT_PAUSED,
                "Only a run halted for verification can be revalidated.",
            )
        if len(snapshot.state.events) > 34:
            raise ApiError(
                409,
                ErrorCode.VALIDATION,
                "Run trace capacity reached; create a new run after verifying the source.",
            )
        from app.agents.demo_graph import _validated_state

        # Keep the prior halt ``verification_gate`` and its append-only trace:
        # S0 requires the latest gate trace to mirror the current gate until
        # ``fact_verify_gate`` replaces both atomically.
        restart = _validated_state(
            snapshot.state,
            status=RunStatus.RUNNING,
            current_node=NodeName.INTAKE_VALIDATE,
            halt_reason=None,
            updated_at=snapshot.state.updated_at,
        )
        requeue_run_for_gate_revalidation(self.app_engine, restart, principal=principal)
        ctx = self._context(
            principal=principal,
            now=now,
            provider_mode=snapshot.provider_mode,
            patient_alias=patient.display_name or "Synthetic patient",
        )
        final_state = self._execute_and_persist(
            restart, ctx, client_request_id=snapshot.client_request_id, from_gate=True
        )
        stored = self.store.get_snapshot(final_state.run_id)
        assert stored is not None
        return self._run_view(stored, replayed=False)

    # -- decision / finalization ---------------------------------------------#

    def decide_run(
        self, *, principal: Principal, run_id: str, payload: DemoDecisionRequest, now: datetime
    ) -> DemoRunView:
        require_doctor(principal)
        run_uuid = _validate_uuid_text(run_id, "run_id")
        snapshot = self.store.get_snapshot(run_uuid)
        if snapshot is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")
        with Session(self.app_engine, autoflush=False, expire_on_commit=False) as db:
            patient = self._doctor_patient(db, principal, snapshot.patient_id)
        if snapshot.doctor_id != principal.user_id:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This run is not available.")

        fingerprint = decision_fingerprint(
            {
                "run_id": run_uuid,
                "doctor_id": principal.user_id,
                "request": payload.model_dump(mode="json"),
            }
        )
        task_request = {
            "create_follow_up_task": payload.create_follow_up_task,
            "task_title": payload.task_title,
            "task_due_date": payload.task_due_date.isoformat() if payload.task_due_date else None,
            "task_note": payload.task_note,
        }
        existing_decision = self.store.get_decision(run_uuid)
        if existing_decision is not None:
            if existing_decision.request_fingerprint_sha256 != fingerprint:
                raise ApiError(
                    409,
                    ErrorCode.APPROVAL_CONFLICT,
                    "A different decision has already been recorded for this run.",
                )
            current = self.store.get_snapshot(run_uuid)
            assert current is not None
            if current.state.status is RunStatus.COMPLETED:
                return self._run_view(current, replayed=True)
            # Phase A committed earlier; resume from pre-approval state so the
            # graph executes clinician_approval + finalize_actions honestly.
            resume = self._resume_from_record(existing_decision)
            pre_state = current.state.model_copy(
                update={
                    "status": RunStatus.AWAITING_DECISION,
                    "current_node": NodeName.CLINICIAN_APPROVAL,
                    "approval": None,
                    "pending_tasks": [],
                }
            )
            pre_state = SharedGraphState.revalidate(pre_state)
            return self._resume_graph(
                pre_state,
                resume,
                principal=principal,
                patient=patient,
                now=now,
                provider_mode=current.provider_mode,
            )

        if snapshot.state.status is not RunStatus.AWAITING_DECISION:
            raise ApiError(
                409,
                ErrorCode.RUN_NOT_PAUSED,
                "This run is not awaiting a doctor decision.",
            )

        decided_at = max(format_utc(now), snapshot.state.updated_at)
        decision_id = str(uuid4())
        resume = ResumeDecisionInput(
            decision_id=decision_id,
            decision=payload.decision,
            doctor_id=principal.user_id,
            decided_at=decided_at,
            edited_summary=payload.edited_summary.strip() if payload.edited_summary else None,
            reason=payload.reason,
            **task_request,
        )
        task = build_task_draft(snapshot.state, resume)
        approval = ApprovalDecision(
            decision_id=decision_id,
            decision=ApprovalChoice(payload.decision),
            edited_summary=resume.edited_summary,
            reason=resume.reason,
            doctor_id=principal.user_id,
            decided_at=decided_at,
        )
        from app.agents.demo_graph import _render_approved_summary, _validated_state
        from app.llm.grounding import content_violations

        if resume.edited_summary and content_violations(resume.edited_summary):
            raise ApiError(
                400,
                ErrorCode.VALIDATION,
                "Edited summary contains prohibited clinical interpretation or addressing.",
            )
        is_reject = payload.decision == "reject"
        phase_a_state = _validated_state(
            snapshot.state,
            status=RunStatus.COMPLETED if is_reject else RunStatus.FINALIZING,
            current_node=(NodeName.CLINICIAN_APPROVAL if is_reject else NodeName.FINALIZE_ACTIONS),
            approval=approval,
            pending_tasks=[task] if task is not None else [],
            updated_at=decided_at,
        )
        final_summary = (
            None
            if is_reject
            else (
                resume.edited_summary
                if payload.decision == "edit" and resume.edited_summary
                else _render_approved_summary(phase_a_state)
            )
        )
        _, replayed = self.store.record_decision_phase_a(
            state=phase_a_state,
            decision_id=decision_id,
            decision=payload.decision,
            edited_summary=resume.edited_summary,
            reason=resume.reason,
            doctor_id=principal.user_id,
            decided_at=decided_at,
            request_fingerprint=fingerprint,
            task_request=task_request,
            banner=None,
            dropped_claim_count=int(snapshot.state.model_metadata.get("dropped_claim_count", "0")),
            final_summary=final_summary,
        )
        sync_app_run_status(self.app_engine, phase_a_state, principal=principal)
        if is_reject:
            stored = self.store.get_snapshot(run_uuid)
            assert stored is not None
            return self._run_view(stored, replayed=replayed)
        return self._resume_graph(
            snapshot.state,
            resume,
            principal=principal,
            patient=patient,
            now=now,
            provider_mode=snapshot.provider_mode,
        )

    @staticmethod
    def _resume_from_record(record: DemoDecisionRecord) -> ResumeDecisionInput:
        task_request = json.loads(record.task_request_json or "{}")
        return ResumeDecisionInput(
            decision_id=record.decision_id,
            decision=record.decision,  # type: ignore[arg-type]
            doctor_id=record.doctor_id,
            decided_at=record.decided_at,
            edited_summary=record.edited_summary,
            reason=record.reason,
            **task_request,
        )

    def _resume_graph(
        self,
        pre_state: SharedGraphState,
        resume: ResumeDecisionInput,
        *,
        principal: Principal,
        patient: Patient,
        now: datetime,
        provider_mode: str,
    ) -> DemoRunView:
        ctx = self._context(
            principal=principal,
            now=now,
            provider_mode=provider_mode,
            patient_alias=patient.display_name or "Synthetic patient",
        )
        result = self.runner.resume_with_decision(pre_state, resume, ctx)
        final_state = result.state
        from app.agents.demo_graph import _render_approved_summary

        final_summary = (
            resume.edited_summary
            if resume.decision == "edit" and resume.edited_summary
            else (_render_approved_summary(final_state) if final_state.draft_summary else None)
        )
        self.store.save_snapshot(
            final_state,
            dropped_claim_count=int(final_state.model_metadata.get("dropped_claim_count", "0")),
            final_summary=final_summary,
            provider_mode=provider_mode,
        )
        sync_app_run_status(self.app_engine, final_state, principal=principal)
        stored = self.store.get_snapshot(final_state.run_id)
        assert stored is not None
        return self._run_view(stored, replayed=False)

    # -- tasks & approved follow-ups -----------------------------------------#

    @staticmethod
    def _snapshot_review(snapshot: DemoSnapshot) -> DemoReviewResultView:
        if snapshot.demo_review is None:
            return DemoReviewResultView.not_executed("snapshot_precedes_demo_review_feature")
        return DemoReviewResultView.model_validate(snapshot.demo_review)

    @staticmethod
    def _task_view(row: DemoTaskRecord) -> FollowUpTaskView:
        return FollowUpTaskView(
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
            status=row.status,  # type: ignore[arg-type]
            created_at=row.created_at,
            completed_at=row.completed_at,
        )

    def list_tasks(
        self, db: Session, *, principal: Principal, patient_id: str | None, status: str | None
    ) -> TaskListResponse:
        if status is not None and status not in {"open", "completed"}:
            raise ApiError(400, ErrorCode.VALIDATION, "Invalid task status filter.")
        allowed = self._scoped_patient_ids(db, principal, patient_id)
        rows = self.store.list_tasks(allowed_patient_ids=allowed, status=status)
        return TaskListResponse(items=[self._task_view(row) for row in rows])

    def complete_task(
        self, db: Session, *, principal: Principal, task_id: str, now: datetime
    ) -> TaskCompleteResponse:
        row = self.store.get_task(_validate_uuid_text(task_id, "task_id"))
        if row is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This task is not available.")
        allowed = self._scoped_patient_ids(db, principal, row.patient_id)
        if row.patient_id not in allowed:
            raise ApiError(404, ErrorCode.NOT_FOUND, "This task is not available.")
        completed = self.store.complete_task(
            row.task_id, completed_at=max(format_utc(now), row.created_at)
        )
        assert completed is not None
        return TaskCompleteResponse(task=self._task_view(completed))

    def list_follow_ups(
        self, db: Session, *, principal: Principal, patient_id: str | None
    ) -> FollowUpListResponse:
        allowed = self._scoped_patient_ids(db, principal, patient_id)
        if principal.role is Role.DOCTOR:
            snapshots = self.store.list_snapshots(
                doctor_id=principal.user_id, allowed_patient_ids=allowed
            )
        else:
            # Patients never receive pre-approval drafts or rejected runs.
            with Session(self.store.engine, autoflush=False, expire_on_commit=False) as s:
                from app.services.demo_store import DemoRunSnapshotRow

                rows = list(
                    s.execute(
                        select(DemoRunSnapshotRow)
                        .where(
                            DemoRunSnapshotRow.patient_id.in_(allowed),
                            DemoRunSnapshotRow.status == RunStatus.COMPLETED.value,
                        )
                        .order_by(DemoRunSnapshotRow.updated_at.desc())
                    ).scalars()
                )
            snapshots = [self.store.get_snapshot(row.run_id) for row in rows]
        items: list[ApprovedFollowUpView] = []
        for snap in snapshots:
            if snap is None or snap.state.status is not RunStatus.COMPLETED:
                continue
            if not snap.final_summary:
                continue
            decision = self.store.get_decision(snap.run_id)
            if decision is None or decision.decision not in {"approve", "edit"}:
                continue
            draft = snap.state.draft_summary
            if draft is None:
                continue
            tasks = [
                self._task_view(task)
                for task in self.store.list_tasks(allowed_patient_ids=[snap.patient_id])
                if task.workflow_run_id == snap.run_id
            ]
            items.append(
                ApprovedFollowUpView(
                    workflow_run_id=snap.run_id,
                    patient_id=snap.patient_id,
                    decision_id=decision.decision_id,
                    decision=decision.decision,  # type: ignore[arg-type]
                    final_summary=snap.final_summary,
                    summary_source=(
                        "doctor_edited"
                        if decision.decision == "edit"
                        else "approved_grounded_draft"
                    ),
                    provider=draft.provider.value,  # type: ignore[arg-type]
                    model=draft.model,
                    execution_status=draft.execution_status.value,
                    doctor_id=decision.doctor_id,
                    decided_at=decision.decided_at,
                    tasks=tasks,
                )
            )
        return FollowUpListResponse(items=items)

    # -- serialization --------------------------------------------------------#

    def _run_view(self, snapshot: DemoSnapshot, *, replayed: bool) -> DemoRunView:
        state = snapshot.state
        gate = state.verification_gate
        gate_view = (
            GateView(
                gate_evaluation_id=gate.gate_evaluation_id,
                gate_version=gate.gate_version,
                decision=gate.decision,
                input_fingerprint_sha256=gate.input_fingerprint_sha256,
                blocking_fact_count=gate.blocking_fact_count,
                unavailable_reason=gate.unavailable_reason,
                issues=gate.issues,
                historical_excluded_vi002_ids=gate.historical_excluded_vi002_ids,
            )
            if gate is not None
            else None
        )
        evidence_view = None
        if (
            state.verified_facts
            or state.comparisons
            or state.evaluable_evidence is not None
            or state.evidence_exclusions
        ):
            evidence_view = EvidenceBundleView(
                bridge_input_fingerprint_sha256=(
                    state.evaluable_evidence.bridge_input_fingerprint_sha256
                    if state.evaluable_evidence
                    else None
                ),
                verified_facts=state.verified_facts,
                observations=state.observations,
                comparisons=state.comparisons,
                exclusions=state.evidence_exclusions,
                no_current_reason=(
                    state.evaluable_evidence.no_current_reason if state.evaluable_evidence else None
                ),
            )
        draft_view = None
        if state.draft_summary is not None:
            dropped = int(state.model_metadata.get("dropped_claim_count", "0"))
            strategy = state.model_metadata.get("drafting_strategy", "")
            banner: str | None = None
            if state.draft_summary.provider is DraftProvider.DETERMINISTIC_FALLBACK:
                if state.draft_summary.execution_status is DraftExecutionStatus.FALLBACK_NO_MODEL:
                    banner = FALLBACK_BANNER
                else:
                    banner = f"{FALLBACK_BANNER} ({state.draft_summary.execution_status.value})."
            elif dropped:
                banner = f"Local model draft — {dropped} ungrounded claim(s) removed."
            elif strategy == "structured_selection":
                banner = "Local model structured selection — deterministic evidence rendering."
            draft_view = DraftView(
                **state.draft_summary.model_dump(),
                banner=banner,
                dropped_claim_count=dropped,
            )
        tasks = [
            self._task_view(row)
            for row in self.store.list_tasks(allowed_patient_ids=[state.patient_id])
            if row.workflow_run_id == state.run_id
        ]
        final_summary = (
            snapshot.final_summary
            if state.status is RunStatus.COMPLETED
            and state.approval is not None
            and state.approval.decision in {ApprovalChoice.APPROVE, ApprovalChoice.EDIT}
            else None
        )
        allowed_actions: list[str] = []
        if state.status is RunStatus.AWAITING_DECISION:
            allowed_actions = ["decision"]
        elif state.status is RunStatus.NEEDS_VERIFICATION:
            allowed_actions = ["revalidate"]
        return DemoRunView(
            run_id=state.run_id,
            thread_id=state.identity.thread_id,
            patient_id=state.patient_id,
            doctor_id=state.identity.doctor_id,
            status=state.status,
            current_node=state.current_node,
            halt_reason=state.halt_reason,
            workflow_version=state.identity.workflow_version,
            state_schema_version=state.identity.state_schema_version,
            policy_version=state.identity.policy_version,
            mapping_version=state.identity.mapping_version,
            as_of_utc=state.identity.as_of_utc,
            replayed=replayed,
            selection=SelectionView(
                document_ids=state.selection.document_ids,
                observation_ids=state.selection.observation_ids,
                omission_document_ids=state.selection.omission_document_ids,
                selection_fingerprint=state.selection.selection_fingerprint,
            ),
            gate=gate_view,
            evidence=evidence_view,
            review_flags=state.review_flags,
            demo_review=self._snapshot_review(snapshot),
            draft=draft_view,
            approval=state.approval,
            final_summary=final_summary,
            tasks=tasks,
            events=state.events,
            errors=state.errors,
            allowed_actions=allowed_actions,  # type: ignore[arg-type]
        )


__all__ = [
    "DEMO_EVALUATION_AS_OF_UTC",
    "DEMO_LIMITATIONS",
    "DemoWorkflowService",
]
