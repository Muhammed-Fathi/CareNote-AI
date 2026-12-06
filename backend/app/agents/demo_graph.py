"""Bounded single-process academic demonstration LangGraph workflow.

**Only this module** in ``backend/app`` imports ``langgraph`` (owner emergency
demo authorization, ``PHASE_PROGRESS.md`` 2026-12-06). Every node calls the
accepted F1/F2/S1/LLM building blocks through a fresh clean ``app.db`` session
and revalidates the full ``SharedGraphState`` from JSON on every transition —
LangGraph's partial-update channel does not run Pydantic model validators.

Lifecycle::

    START -> intake_validate -> fact_verify_gate
      |- halt        -> halted (needs_verification) -> END
      |- unavailable -> halted (failed_retryable)   -> END   [no fabricated trace decision]
      `- proceed     -> monitor_compare -> review_rules -> draft_summary -> draft_validation
             |- invalid -> halted (failed_terminal / model_failed) -> END
             `- valid   -> clinician_approval [interrupt()]
                  |- reject       -> completed -> END
                  `- approve/edit -> finalizing -> finalize_actions -> completed -> END

``review_rules`` reads verified facts via S1 and (when a ``review_sink`` is
supplied by the isolated demo service) runs ``demo_review.evaluate_demo_readonly_review``
under the owner-ratified DEMO_ONLY synthetic parameters (PR #49 comment
``7456002511``). ``SharedGraphState`` is untouched: ``review_flags=[]`` and
``policy_status='unapproved'`` remain fixed, no ``review_item`` rows are
written, and any DR-006 finding fails closed with whole-invocation denial.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.agents.state import (
    DEMO_NOTICE,
    AgentError,
    ApprovalChoice,
    ApprovalDecision,
    CheckpointRef,
    EvaluableEvidenceRef,
    EvidenceExclusion,
    ExclusionReason,
    Extractor,
    FinalizeDetail,
    GateDecision,
    GateDetail,
    GateEvaluationRef,
    GateIssueRef,
    GateUnavailableReason,
    HaltReason,
    IssueType,
    MeasureType,
    NodeEvent,
    NodeName,
    NodeOutcome,
    ObservationRole,
    ObservationView,
    ProvenanceKind,
    ProvenanceRef,
    RunIdentity,
    RunStatus,
    SelectedDocumentRef,
    SelectedObservationRef,
    SelectedOmissionRef,
    SelectedSourceManifest,
    SharedGraphState,
    TaskDraft,
    ToolName,
    TrustLevel,
    ValidationDetail,
    ValidationOutcome,
    VerifiedFact,
    ViolationCode,
    exact_delta,
)
from app.agents.tools import (
    ToolContext,
    compare_observations,
    read_observations,
    read_verified_facts,
)
from app.core.clock import format_utc, parse_utc
from app.core.config import Settings
from app.core.enums import ObservationSource, Unit, ValidationState
from app.core.errors import ApiError, ErrorCode
from app.core.policies import Principal
from app.db.models import (
    ExtractedFact,
    Observation,
    RunGateEvaluation,
    RunSelectedDocument,
    RunSelectedObservation,
    RunSourceOmission,
    WorkflowRun,
)
from app.llm.contracts import DraftOutcome, DraftRequest
from app.llm.grounding import content_violations
from app.llm.ollama import DraftMode, GroundedDraftingService
from app.schemas.demo_workflow import DemoReviewResultView
from app.services.demo_store import (
    DEFAULT_TASK_NOTE,
    DEFAULT_TASK_TITLE,
    DemoStore,
    build_task_identity,
)
from app.services.documents import storage
from app.services.p5_evidence_bridge import build_run_evaluable_review_evidence
from app.services.p5_run_gate import RunGateOverflowRefusal, evaluate_run_verification_gate


def _pure_data_msgpack_allowlist() -> list[tuple[str, str]]:
    """Closed allowlist of pure data classes/enums for in-process checkpoint serde.

    Pickle stays disabled (``pickle_fallback=False``) and LangGraph's separate
    method-invocation gate remains untouched; only the frozen S0 data models and
    closed enums defined in these three pure-data modules are registered.
    """
    from app.agents import state as state_module
    from app.core import enums as enums_module
    from app.schemas import p4_rb3_review_persistence as rb3_module

    allowed: list[tuple[str, str]] = []
    for module in (state_module, enums_module, rb3_module):
        for name, obj in vars(module).items():
            if isinstance(obj, type) and obj.__module__ == module.__name__:
                allowed.append((module.__name__, name))
    return allowed


@dataclass(frozen=True, slots=True)
class GraphRunContext:
    """Per-invocation trusted server inputs (never client-supplied state)."""

    principal: Principal
    app_engine: Engine
    settings: Settings
    validation_clock: datetime
    auth_clock: Callable[[], datetime]
    provider_mode: DraftMode = "auto"
    patient_alias: str = "Synthetic patient"
    #: Out-of-band server sink for the separate typed DEMO_ONLY review result;
    #: never part of ``SharedGraphState``. ``None`` disables demo review capture.
    review_sink: Callable[[DemoReviewResultView], None] | None = None


class ResumeDecisionInput(BaseModel):
    """Server-constructed payload returned by ``interrupt()`` on doctor decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: str
    decision: Literal["approve", "edit", "reject"]
    doctor_id: str
    decided_at: str
    edited_summary: str | None = Field(default=None, max_length=4000)
    reason: str | None = Field(default=None, max_length=500)
    create_follow_up_task: bool | None = None
    task_title: str | None = Field(default=None, max_length=160)
    task_due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    task_note: str | None = Field(default=None, max_length=500)


@dataclass(frozen=True, slots=True)
class GraphRunResult:
    state: SharedGraphState
    interrupted: bool
    interrupt_payload: dict[str, Any] | None


def _monotonic_stamp(state: SharedGraphState, ctx: GraphRunContext) -> str:
    """UTC stamp never earlier than run start or the previous state update."""
    live = format_utc(ctx.validation_clock)
    return max(live, state.updated_at, state.identity.started_at)


def _validated(state: SharedGraphState, **changes: Any) -> SharedGraphState:
    """Merge a node update and re-run **every** S0 validator (fail closed).

    Returns a validated ``SharedGraphState`` instance (not a JSON dict): S0 is
    ``strict=True``, so downstream nodes must receive real enum instances rather
    than strings, while JSON round-tripping re-checks decimal-string invariants.
    """
    payload: dict[str, Any] = json.loads(state.model_dump_json())
    for key, value in changes.items():
        if key not in payload:
            raise ValueError(f"unknown state field update: {key}")
        payload[key] = json.loads(json.dumps(value, default=_json_default))
    return SharedGraphState.model_validate_json(json.dumps(payload))


def _json_default(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return json.loads(value.model_dump_json())
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "value"):
        return value.value
    raise TypeError(f"unserializable state value: {type(value).__name__}")


def _event(
    state: SharedGraphState,
    ctx: GraphRunContext,
    *,
    node: NodeName,
    outcome: NodeOutcome,
    tools: list[ToolName] | None = None,
    detail: Any = None,
    attempt: int = 1,
) -> NodeEvent:
    stamp = _monotonic_stamp(state, ctx)
    last_same = [e for e in state.events if e.node is node and e.started_at == stamp]
    started = stamp
    if last_same:
        # NodeEvent allows equal started/ended instants; re-use the same instant.
        started = last_same[-1].started_at
    return NodeEvent(
        node=node,
        attempt=attempt,
        started_at=started,
        ended_at=stamp,
        outcome=outcome,
        tools_called=list(dict.fromkeys(tools or [])),
        detail=detail,
    )


def _error(
    state: SharedGraphState,
    ctx: GraphRunContext,
    *,
    code: str,
    node: NodeName,
    message: str,
    retryable: bool,
) -> AgentError:
    return AgentError(
        code=code,
        node=node,
        message=message[:300],
        retryable=retryable,
        attempt=min(5, max(1, state.retry_counts.get(node, 1))),
        occurred_at=_monotonic_stamp(state, ctx),
    )


def upload_root_for(settings: Settings) -> str:
    return str(storage._resolved_upload_root(settings.upload_dir))


def _project_verified_fact_provenance(
    session: Session,
    facts: list[VerifiedFact],
    *,
    patient_id: str,
) -> list[VerifiedFact]:
    """Attach stored document-span ``ProvenanceRef`` evidence to verified facts.

    Uses only stored ``ExtractedFact`` columns already reconciled by the S1
    ``read_verified_facts`` adapter (and the superseded original row when
    ``corrected_from_fact_id`` is present and needed). Never fabricates page
    indices, character offsets, extractors, or raw text.
    """
    if not facts:
        return []
    fact_ids = {item.fact_id for item in facts}
    parent_ids = {
        item.corrected_from_fact_id for item in facts if item.corrected_from_fact_id is not None
    }
    stored_rows = {
        row.id: row
        for row in session.execute(
            select(ExtractedFact).where(ExtractedFact.id.in_(fact_ids | parent_ids))
        ).scalars()
    }
    allowed_extractors = {member.value for member in Extractor}
    enriched: list[VerifiedFact] = []
    for item in facts:
        if item.evidence:
            enriched.append(item)
            continue
        stored = stored_rows.get(item.fact_id)
        if (
            stored is None
            or stored.patient_id != patient_id
            or stored.document_id != item.document_id
        ):
            enriched.append(item)
            continue
        parent = (
            stored_rows.get(item.corrected_from_fact_id)
            if item.corrected_from_fact_id is not None
            else None
        )
        if parent is not None and (
            parent.patient_id != patient_id or parent.document_id != item.document_id
        ):
            parent = None

        page_index = stored.page_index
        char_start = stored.char_start
        char_end = stored.char_end
        if (
            not (
                page_index is not None
                and char_start is not None
                and char_end is not None
                and 0 <= page_index <= 200
                and 0 <= char_start < char_end
            )
            and parent is not None
            and parent.page_index is not None
            and parent.char_start is not None
            and parent.char_end is not None
            and 0 <= parent.page_index <= 200
            and 0 <= parent.char_start < parent.char_end
        ):
            page_index = parent.page_index
            char_start = parent.char_start
            char_end = parent.char_end

        has_valid_span = (
            page_index is not None
            and char_start is not None
            and char_end is not None
            and 0 <= page_index <= 200
            and 0 <= char_start < char_end
        )
        extractor_token = stored.extractor or (parent.extractor if parent is not None else None)
        extractor_val = (
            Extractor(extractor_token) if extractor_token in allowed_extractors else None
        )
        raw_source = stored.raw_text or (parent.raw_text if parent is not None else None)
        raw_text = raw_source[:500] if raw_source else None

        ref = ProvenanceRef(
            kind=ProvenanceKind.DOCUMENT_SPAN,
            document_id=item.document_id,
            page_index=page_index if has_valid_span else None,
            char_start=char_start if has_valid_span else None,
            char_end=char_end if has_valid_span else None,
            raw_text=raw_text,
            extractor=extractor_val,
        )
        enriched.append(item.model_copy(update={"evidence": [ref]}))
    return enriched


def build_initial_state(db: Session, run: WorkflowRun) -> SharedGraphState:
    """Project the immutable F0 run + manifest + selected observations into S0."""
    doc_rows = sorted(
        db.execute(
            select(RunSelectedDocument).where(RunSelectedDocument.workflow_run_id == run.id)
        ).scalars(),
        key=lambda row: row.document_id,
    )
    obs_rows = sorted(
        db.execute(
            select(RunSelectedObservation).where(RunSelectedObservation.workflow_run_id == run.id)
        ).scalars(),
        key=lambda row: row.observation_id,
    )
    omission_rows = sorted(
        db.execute(
            select(RunSourceOmission).where(RunSourceOmission.workflow_run_id == run.id)
        ).scalars(),
        key=lambda row: row.document_id,
    )
    manifest = SelectedSourceManifest.build(
        document_ids=[row.document_id for row in doc_rows],
        documents=[
            SelectedDocumentRef(
                document_id=row.document_id,
                source_sha256=row.source_sha256,
                source_status=row.source_status,
            )
            for row in doc_rows
        ],
        observation_ids=[row.observation_id for row in obs_rows],
        observations=[
            SelectedObservationRef(
                observation_id=row.observation_id,
                trust_level=TrustLevel(row.trust_level),
                source_fact_id=row.source_fact_id,
                observation_created_at=row.observation_created_at,
            )
            for row in obs_rows
        ],
        omission_document_ids=[row.document_id for row in omission_rows],
        omissions=[
            SelectedOmissionRef(
                document_id=row.document_id,
                vi002_issue_id=row.vi002_issue_id,
                reason_code="selected_separate_recovery_source",
                doctor_id=row.doctor_id,
                source_sha256=row.source_sha256,
            )
            for row in omission_rows
        ],
    )
    observations: list[ObservationView] = []
    for selected in obs_rows:
        stored = db.get(Observation, selected.observation_id)
        if stored is None:
            raise ApiError(409, ErrorCode.VALIDATION, "Selected observation is no longer stored.")
        source_document_id: str | None = None
        if stored.source_fact_id is not None:
            fact = db.get(ExtractedFact, stored.source_fact_id)
            if fact is None:
                raise ApiError(
                    409, ErrorCode.VALIDATION, "Selected observation lineage fact is missing."
                )
            source_document_id = fact.document_id
        observations.append(
            ObservationView(
                observation_id=stored.id,
                patient_id=stored.patient_id,
                role=ObservationRole.SELECTED_CURRENT,
                measure_type=MeasureType(stored.measure_type),
                value=str(stored.value),
                unit=Unit(stored.unit),
                measured_at=format_utc(parse_utc(stored.measured_at)),
                source=ObservationSource(stored.source),
                validation=ValidationState(stored.validation),
                trust_level=TrustLevel(stored.trust_level),
                verified_by=stored.verified_by_user_id,
                verified_at=stored.verified_at,
                source_fact_id=stored.source_fact_id,
                source_document_id=source_document_id,
            )
        )
    identity = RunIdentity(
        run_id=run.id,
        thread_id=run.id,
        patient_id=run.patient_id,
        doctor_id=run.doctor_id,
        workflow_version=run.workflow_version,
        state_schema_version=run.state_schema_version,
        policy_version=run.policy_version,
        prompt_version="draft-v1",
        mapping_version=run.mapping_version,
        as_of_utc=run.as_of_utc,
        idempotency_key=run.idempotency_key,
        started_at=run.started_at,
    )
    return SharedGraphState.revalidate(
        SharedGraphState(
            identity=identity,
            selection=manifest,
            status=RunStatus.QUEUED,
            current_node=None,
            observations=observations,
            updated_at=run.started_at,
        )
    )


def _begin_immediate_with_retry(session: Session, *, attempts: int = 25) -> None:
    """Acquire SQLite ``BEGIN IMMEDIATE`` with a short bounded busy retry."""
    for attempt in range(attempts):
        try:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return
        except OperationalError as exc:
            message = str(exc.orig).lower()
            if ("locked" not in message and "busy" not in message) or attempt == attempts - 1:
                raise
            session.rollback()
            time.sleep(0.02)


def sync_app_run_status(
    app_engine: Engine, state: SharedGraphState, *, principal: Principal
) -> None:
    """Mirror terminal/paused status onto the accepted ``workflow_run`` row.

    Uses only existing ``workflow_run`` columns and its existing CHECK enum —
    no migration. Refuses if the run's stored doctor/patient binding changed.
    """
    with Session(app_engine, autoflush=False, expire_on_commit=False) as session:
        _begin_immediate_with_retry(session)
        try:
            run = session.get(WorkflowRun, state.run_id)
            if (
                run is None
                or run.doctor_id != principal.user_id
                or run.patient_id != state.patient_id
            ):
                session.rollback()
                raise ApiError(403, ErrorCode.FORBIDDEN, "Run authority no longer matches.")
            run.status = state.status.value
            run.current_node = state.current_node.value if state.current_node else None
            run.halt_reason = state.halt_reason.value if state.halt_reason else None
            run.updated_at = max(run.updated_at, state.updated_at)
            run.retry_counts = json.dumps(
                {key.value: value for key, value in state.retry_counts.items()},
                sort_keys=True,
                separators=(",", ":"),
            )
            run.ended_at = (
                run.updated_at
                if state.status
                in {
                    RunStatus.COMPLETED,
                    RunStatus.FAILED_TERMINAL,
                    RunStatus.FAILED_RETRYABLE,
                    RunStatus.NEEDS_VERIFICATION,
                }
                else None
            )
            if state.checkpoint is not None:
                run.checkpoint_ref = state.checkpoint.checkpoint_id
            session.commit()
        except BaseException:
            session.rollback()
            raise


def requeue_run_for_gate_revalidation(
    app_engine: Engine, state: SharedGraphState, *, principal: Principal
) -> None:
    """Return a ``needs_verification`` run's mirrored status to ``queued`` for F1.

    Accepted P5-F1 (``evaluate_run_verification_gate``) only evaluates runs whose
    ``workflow_run.status == 'queued'``. Immutable F0 manifest and prior
    ``run_gate_evaluation`` rows stay untouched; F1 replays or supersedes its own
    evaluation honestly, and the graph mirrors the resulting status afterwards.
    """
    with Session(app_engine, autoflush=False, expire_on_commit=False) as session:
        _begin_immediate_with_retry(session)
        try:
            run = session.get(WorkflowRun, state.run_id)
            if (
                run is None
                or run.doctor_id != principal.user_id
                or run.patient_id != state.patient_id
            ):
                session.rollback()
                raise ApiError(403, ErrorCode.FORBIDDEN, "Run authority no longer matches.")
            if run.status != RunStatus.NEEDS_VERIFICATION.value:
                session.rollback()
                raise ApiError(
                    409,
                    ErrorCode.RUN_NOT_PAUSED,
                    "Only a run halted for verification can be revalidated.",
                )
            run.status = RunStatus.QUEUED.value
            run.current_node = None
            run.halt_reason = None
            run.checkpoint_ref = None
            run.ended_at = None
            session.commit()
        except BaseException:
            session.rollback()
            raise


def build_task_draft(state: SharedGraphState, resume: ResumeDecisionInput) -> TaskDraft | None:
    wants_task = (
        resume.decision != "reject"
        if resume.create_follow_up_task is None
        else resume.create_follow_up_task
    )
    if resume.decision == "reject" or not wants_task:
        return None
    action_key, task_id = build_task_identity(
        workflow_version=state.identity.workflow_version,
        patient_id=state.patient_id,
        decision_id=resume.decision_id,
    )
    title = (resume.task_title or DEFAULT_TASK_TITLE).strip()
    if not title:
        title = DEFAULT_TASK_TITLE
    note = (resume.task_note or DEFAULT_TASK_NOTE).strip()[:500]
    notification = f"Synthetic follow-up task ready for in-app review: {title}"[:240]
    return TaskDraft(
        action_key=action_key,
        task_id=task_id,
        title=title[:160],
        due_date=resume.task_due_date,
        note=note,
        notification_text=notification,
    )


class DemoGraphRunner:
    """Compiled real LangGraph over ``SharedGraphState`` (single-process demo)."""

    def __init__(self, *, settings: Settings, store: DemoStore) -> None:
        self.settings = settings
        self.store = store
        self.checkpointer = MemorySaver(
            serde=JsonPlusSerializer(
                pickle_fallback=False,
                allowed_msgpack_modules=_pure_data_msgpack_allowlist(),
            )
        )
        self.drafting = GroundedDraftingService(settings=settings, prefer_structured_selection=True)
        builder = StateGraph(SharedGraphState, context_schema=GraphRunContext)
        builder.add_node(NodeName.INTAKE_VALIDATE.value, self._intake_validate)
        builder.add_node(NodeName.FACT_VERIFY_GATE.value, self._fact_verify_gate)
        builder.add_node(NodeName.MONITOR_COMPARE.value, self._monitor_compare)
        builder.add_node(NodeName.REVIEW_RULES.value, self._review_rules)
        builder.add_node(NodeName.DRAFT_SUMMARY.value, self._draft_summary)
        builder.add_node(NodeName.DRAFT_VALIDATION.value, self._draft_validation)
        builder.add_node(NodeName.CLINICIAN_APPROVAL.value, self._clinician_approval)
        builder.add_node(NodeName.FINALIZE_ACTIONS.value, self._finalize_actions)
        builder.add_node(NodeName.HALTED.value, self._halted)

        builder.add_edge(START, NodeName.INTAKE_VALIDATE.value)
        builder.add_edge(NodeName.INTAKE_VALIDATE.value, NodeName.FACT_VERIFY_GATE.value)
        builder.add_conditional_edges(
            NodeName.FACT_VERIFY_GATE.value,
            self._route_after_gate,
            {
                "proceed": NodeName.MONITOR_COMPARE.value,
                "halted": NodeName.HALTED.value,
            },
        )
        builder.add_edge(NodeName.MONITOR_COMPARE.value, NodeName.REVIEW_RULES.value)
        builder.add_edge(NodeName.REVIEW_RULES.value, NodeName.DRAFT_SUMMARY.value)
        builder.add_edge(NodeName.DRAFT_SUMMARY.value, NodeName.DRAFT_VALIDATION.value)
        builder.add_conditional_edges(
            NodeName.DRAFT_VALIDATION.value,
            self._route_after_validation,
            {
                "approval": NodeName.CLINICIAN_APPROVAL.value,
                "halted": NodeName.HALTED.value,
            },
        )
        builder.add_conditional_edges(
            NodeName.CLINICIAN_APPROVAL.value,
            self._route_after_approval,
            {
                "finalize": NodeName.FINALIZE_ACTIONS.value,
                "done": END,
            },
        )
        builder.add_edge(NodeName.FINALIZE_ACTIONS.value, END)
        builder.add_edge(NodeName.HALTED.value, END)
        self.graph = builder.compile(checkpointer=self.checkpointer)

    # -- nodes ---------------------------------------------------------------#

    def _intake_validate(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        if not state.identity.supported_versions():
            raise ApiError(409, ErrorCode.VALIDATION, "Unsupported run contract version.")
        # Verify selected documents are still present, in patient scope, and not
        # carrying raw unverified text into state. Extraction stays in P3 services.
        with Session(ctx.app_engine, autoflush=False, expire_on_commit=False) as session:
            run = session.get(WorkflowRun, state.run_id)
            if run is None or run.doctor_id != ctx.principal.user_id:
                raise ApiError(403, ErrorCode.FORBIDDEN, "Run authority no longer matches.")
        event = _event(state, ctx, node=NodeName.INTAKE_VALIDATE, outcome=NodeOutcome.OK)
        return _validated(
            state,
            status=RunStatus.RUNNING,
            current_node=NodeName.FACT_VERIFY_GATE,
            events=[*state.events, event],
            updated_at=_monotonic_stamp(state, ctx),
        )

    def _fact_verify_gate(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        # Re-sample live authentication/validation clock on every gate call.
        live_clock = ctx.auth_clock()
        stamp = max(format_utc(live_clock), state.updated_at, state.identity.started_at)
        with Session(ctx.app_engine, autoflush=False, expire_on_commit=False) as session:
            receipt = evaluate_run_verification_gate(
                session,
                principal=ctx.principal,
                run_id=state.run_id,
                validation_clock=live_clock,
                upload_root=upload_root_for(ctx.settings),
            )
        if isinstance(receipt, RunGateOverflowRefusal):
            # Non-persistable refusal: keep gate None, fail closed as retryable.
            retries = min(5, state.retry_counts.get(NodeName.FACT_VERIFY_GATE, 0) + 1)
            err = _error(
                state,
                ctx,
                code=ErrorCode.VALIDATION.value,
                node=NodeName.FACT_VERIFY_GATE,
                message="Gate refused: too many blocking facts for the bounded gate receipt.",
                retryable=True,
            )
            halted_event = _event(state, ctx, node=NodeName.HALTED, outcome=NodeOutcome.HALTED)
            return _validated(
                state,
                status=RunStatus.FAILED_RETRYABLE,
                current_node=NodeName.HALTED,
                halt_reason=HaltReason.RETRY_EXHAUSTED,
                retry_counts={**state.retry_counts, NodeName.FACT_VERIFY_GATE: retries},
                errors=[*state.errors, err][-10:],
                events=[*state.events, halted_event],
                updated_at=stamp,
            )

        gate_evaluation_id: str | None = None
        with Session(ctx.app_engine, autoflush=False, expire_on_commit=False) as session:
            stored_gate = (
                session.execute(
                    select(RunGateEvaluation)
                    .where(
                        RunGateEvaluation.workflow_run_id == state.run_id,
                        RunGateEvaluation.input_fingerprint_sha256
                        == receipt.input_fingerprint_sha256,
                    )
                    .order_by(RunGateEvaluation.evaluated_at.desc())
                )
                .scalars()
                .first()
            )
            if stored_gate is not None:
                gate_evaluation_id = stored_gate.id

        gate = GateEvaluationRef(
            run_id=receipt.run_id,
            patient_id=receipt.patient_id,
            doctor_id=receipt.doctor_id,
            gate_version=receipt.gate_version,
            input_fingerprint_sha256=receipt.input_fingerprint_sha256,
            decision=GateDecision(receipt.decision),
            issues=[
                GateIssueRef(
                    issue_type=IssueType(item.issue_type),
                    reason_code=item.reason_code,
                    document_id=item.document_id,
                    fact_ids=list(item.fact_ids),
                    message=item.message,
                )
                for item in receipt.issues
            ],
            historical_excluded_vi002_ids=sorted(receipt.historical_excluded_vi002_ids),
            blocking_fact_count=receipt.blocking_fact_count,
            unavailable_reason=(
                GateUnavailableReason(receipt.unavailable_reason)
                if receipt.unavailable_reason
                else None
            ),
            replayed=receipt.replayed,
            gate_evaluation_id=gate_evaluation_id,
        )

        if gate.decision is GateDecision.UNAVAILABLE:
            # Owner decision D-01: never fabricate a proceed/halt GateDetail for an
            # evaluation failure. Record the gate ref + AgentError, omit GateDetail.
            retries = min(5, state.retry_counts.get(NodeName.FACT_VERIFY_GATE, 0) + 1)
            err = _error(
                state,
                ctx,
                code=ErrorCode.VALIDATION.value,
                node=NodeName.FACT_VERIFY_GATE,
                message=f"Gate evaluation unavailable ({gate.unavailable_reason.value}).",
                retryable=True,
            )
            halted_event = _event(state, ctx, node=NodeName.HALTED, outcome=NodeOutcome.HALTED)
            return _validated(
                state,
                status=RunStatus.FAILED_RETRYABLE,
                current_node=NodeName.HALTED,
                halt_reason=HaltReason.RETRY_EXHAUSTED,
                last_validated_at_utc=format_utc(live_clock)
                if format_utc(live_clock) >= state.identity.started_at
                else state.identity.started_at,
                verification_gate=gate,
                retry_counts={**state.retry_counts, NodeName.FACT_VERIFY_GATE: retries},
                errors=[*state.errors, err][-10:],
                events=[*state.events, halted_event],
                updated_at=stamp,
            )

        detail = GateDetail.from_gate_evaluation(gate)
        outcome = NodeOutcome.OK if gate.decision is GateDecision.PROCEED else NodeOutcome.HALTED
        gate_event = _event(
            state, ctx, node=NodeName.FACT_VERIFY_GATE, outcome=outcome, detail=detail
        )
        validated_at = (
            format_utc(live_clock)
            if format_utc(live_clock) >= state.identity.started_at
            else state.identity.started_at
        )
        if gate.decision is GateDecision.HALT:
            return _validated(
                state,
                status=RunStatus.NEEDS_VERIFICATION,
                current_node=NodeName.HALTED,
                halt_reason=HaltReason.UNVERIFIED_FACTS,
                last_validated_at_utc=validated_at,
                verification_gate=gate,
                events=[*state.events, gate_event],
                updated_at=stamp,
            )
        return _validated(
            state,
            status=RunStatus.RUNNING,
            current_node=NodeName.MONITOR_COMPARE,
            last_validated_at_utc=validated_at,
            verification_gate=gate,
            events=[*state.events, gate_event],
            updated_at=stamp,
        )

    @staticmethod
    def _route_after_gate(state: SharedGraphState) -> Literal["proceed", "halted"]:
        if (
            state.verification_gate is not None
            and state.verification_gate.decision is GateDecision.PROCEED
        ):
            return "proceed"
        return "halted"

    def _monitor_compare(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        live_clock = ctx.auth_clock()
        root = upload_root_for(ctx.settings)
        with Session(ctx.app_engine, autoflush=False, expire_on_commit=False) as session:
            # 1) F2 read-only projection (always rolls back its own read tx).
            bridge = build_run_evaluable_review_evidence(
                session,
                principal=ctx.principal,
                run_id=state.run_id,
                validation_clock=live_clock,
                upload_root=root,
            )
            tool_ctx = ToolContext(
                db=session,
                principal=ctx.principal,
                run_id=state.run_id,
                node=NodeName.MONITOR_COMPARE,
                validation_clock=live_clock,
                upload_root=root,
            )
            obs_result = read_observations(tool_ctx)
            if not obs_result.ok or obs_result.data is None:
                raise ApiError(
                    409,
                    ErrorCode.VALIDATION,
                    "Selected observations could not be reconciled against stored rows.",
                )
            cmp_result = compare_observations(tool_ctx)
            if not cmp_result.ok or cmp_result.data is None:
                raise ApiError(
                    409,
                    ErrorCode.VALIDATION,
                    "Comparisons could not be reconciled against stored rows.",
                )
            observations = list(obs_result.data.observations)
            # Include every resolved comparison baseline as a HISTORY view so S0
            # structural binding holds for both current and baseline rows.
            known = {row.observation_id for row in observations}
            for comparison in cmp_result.data:
                baseline_id = comparison.baseline_observation_id
                if baseline_id is None or baseline_id in known:
                    continue
                stored = session.get(Observation, baseline_id)
                if stored is None:
                    raise ApiError(409, ErrorCode.VALIDATION, "Comparison baseline is missing.")
                doc_id: str | None = None
                if stored.source_fact_id is not None:
                    fact = session.get(ExtractedFact, stored.source_fact_id)
                    if fact is None:
                        raise ApiError(
                            409, ErrorCode.VALIDATION, "Baseline lineage fact is missing."
                        )
                    doc_id = fact.document_id
                observations.append(
                    ObservationView(
                        observation_id=stored.id,
                        patient_id=stored.patient_id,
                        role=ObservationRole.HISTORY,
                        measure_type=MeasureType(stored.measure_type),
                        value=str(stored.value),
                        unit=Unit(stored.unit),
                        measured_at=format_utc(parse_utc(stored.measured_at)),
                        source=ObservationSource(stored.source),
                        validation=ValidationState(stored.validation),
                        trust_level=TrustLevel(stored.trust_level),
                        verified_by=stored.verified_by_user_id,
                        verified_at=stored.verified_at,
                        source_fact_id=stored.source_fact_id,
                        source_document_id=doc_id,
                    )
                )
                known.add(baseline_id)
            session.rollback()

        by_id = {row.observation_id: row for row in observations}
        comparisons = []
        for comp in cmp_result.data:
            refs: list[ProvenanceRef] = [
                ProvenanceRef(
                    kind=ProvenanceKind.OBSERVATION, observation_id=comp.current_observation_id
                )
            ]
            if comp.baseline_observation_id is not None:
                refs.append(
                    ProvenanceRef(
                        kind=ProvenanceKind.OBSERVATION,
                        observation_id=comp.baseline_observation_id,
                    )
                )
            current = by_id[comp.current_observation_id]
            baseline = (
                by_id[comp.baseline_observation_id]
                if comp.baseline_observation_id is not None
                else None
            )
            for bound_obs in (current, baseline):
                if (
                    bound_obs is not None
                    and bound_obs.source_document_id is not None
                    and len(refs) < 4
                ):
                    doc_ref = ProvenanceRef(
                        kind=ProvenanceKind.DOCUMENT_SPAN,
                        document_id=bound_obs.source_document_id,
                    )
                    if doc_ref not in refs:
                        refs.append(doc_ref)
            comparisons.append(
                comp.model_copy(
                    update={
                        "delta": (
                            exact_delta(current.value, baseline.value)
                            if comp.comparable and baseline is not None
                            else None
                        ),
                        "evidence": refs,
                    }
                )
            )

        evidence_ref = EvaluableEvidenceRef(
            run_id=bridge.run_id,
            patient_id=bridge.patient_id,
            doctor_id=bridge.doctor_id,
            as_of_utc=bridge.as_of_utc,
            workflow_version=bridge.workflow_version,
            state_schema_version=bridge.state_schema_version,
            mapping_version=bridge.mapping_version,
            policy_version=bridge.policy_version,
            gate_evaluation_id=bridge.gate_evaluation_id,
            gate_version=bridge.gate_version,
            gate_input_fingerprint_sha256=bridge.gate_input_fingerprint_sha256,
            bridge_input_fingerprint_sha256=bridge.bridge_input_fingerprint_sha256,
            selected_document_ids=sorted(bridge.selected_document_ids),
            selected_observation_ids=sorted(bridge.selected_observation_ids),
            historical_excluded_vi002_ids=sorted(bridge.historical_excluded_vi002_ids),
            no_current_reason=bridge.no_current_reason,
        )
        exclusions = [
            EvidenceExclusion(
                observation_id=item.observation_id, reason_code=ExclusionReason(item.reason_code)
            )
            for item in bridge.history_exclusions
        ]
        event = _event(
            state,
            ctx,
            node=NodeName.MONITOR_COMPARE,
            outcome=NodeOutcome.OK,
            tools=[ToolName.READ_OBSERVATIONS, ToolName.COMPARE_OBSERVATIONS],
        )
        return _validated(
            state,
            current_node=NodeName.REVIEW_RULES,
            evaluable_evidence=evidence_ref,
            observations=observations,
            comparisons=comparisons,
            evidence_exclusions=exclusions,
            events=[*state.events, event],
            updated_at=_monotonic_stamp(state, ctx),
        )

    def _review_rules(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        live_clock = ctx.auth_clock()
        with Session(ctx.app_engine, autoflush=False, expire_on_commit=False) as session:
            tool_ctx = ToolContext(
                db=session,
                principal=ctx.principal,
                run_id=state.run_id,
                node=NodeName.REVIEW_RULES,
                validation_clock=live_clock,
                upload_root=upload_root_for(ctx.settings),
            )
            result = read_verified_facts(tool_ctx)
            if not result.ok or result.data is None:
                raise ApiError(
                    409,
                    ErrorCode.UNVERIFIED_FACT,
                    "Verified document facts could not be reconciled against stored rows.",
                )
            facts = _project_verified_fact_provenance(
                session, result.data, patient_id=state.patient_id
            )
            session.rollback()

        facts_by_id = {fact.fact_id: fact for fact in facts}
        observations_by_id = {row.observation_id: row for row in state.observations}
        upgraded_comparisons = []
        for comp in state.comparisons:
            refs: list[ProvenanceRef] = [
                ProvenanceRef(
                    kind=ProvenanceKind.OBSERVATION, observation_id=comp.current_observation_id
                )
            ]
            if comp.baseline_observation_id is not None:
                refs.append(
                    ProvenanceRef(
                        kind=ProvenanceKind.OBSERVATION,
                        observation_id=comp.baseline_observation_id,
                    )
                )
            current = observations_by_id.get(comp.current_observation_id)
            baseline = (
                observations_by_id.get(comp.baseline_observation_id)
                if comp.baseline_observation_id is not None
                else None
            )
            for bound_obs in (current, baseline):
                if bound_obs is None or len(refs) >= 4:
                    continue
                if bound_obs.source_fact_id and bound_obs.source_fact_id in facts_by_id:
                    fact = facts_by_id[bound_obs.source_fact_id]
                    if fact.evidence:
                        span_ref = fact.evidence[0]
                        if span_ref not in refs:
                            refs.append(span_ref)
                            continue
                if bound_obs.source_document_id is not None:
                    doc_ref = ProvenanceRef(
                        kind=ProvenanceKind.DOCUMENT_SPAN,
                        document_id=bound_obs.source_document_id,
                    )
                    if doc_ref not in refs:
                        refs.append(doc_ref)
            upgraded_comparisons.append(comp.model_copy(update={"evidence": refs[:4]}))

        if ctx.review_sink is not None:
            from app.services.demo_review import evaluate_demo_readonly_review

            # Fresh clean session while workflow_run is still queued (before
            # sync_app_run_status mirrors paused/awaiting_decision state).
            with Session(ctx.app_engine, autoflush=False, expire_on_commit=False) as review_db:
                review = evaluate_demo_readonly_review(
                    review_db,
                    principal=ctx.principal,
                    run_id=state.run_id,
                    auth_clock=live_clock,
                    upload_root=upload_root_for(ctx.settings),
                )
            # Persist the typed result (zero items on DR-006) before failing closed.
            ctx.review_sink(review)
            if review.execution_status == "denied":
                raise ApiError(
                    409,
                    ErrorCode.VALIDATION,
                    f"{review.denial_reason}: DR-006 verified-source conflict refuses "
                    "the entire demo review invocation; no draft or task is produced.",
                )

        # SharedGraphState honesty invariants stay unchanged: review_flags=[]
        # and policy_status='unapproved'. The typed result travels via review_sink.
        event = _event(
            state,
            ctx,
            node=NodeName.REVIEW_RULES,
            outcome=NodeOutcome.OK,
            tools=[ToolName.READ_VERIFIED_FACTS],
        )
        return _validated(
            state,
            current_node=NodeName.DRAFT_SUMMARY,
            verified_facts=facts,
            comparisons=upgraded_comparisons,
            review_flags=[],
            events=[*state.events, event],
            updated_at=_monotonic_stamp(state, ctx),
        )

    def _draft_summary(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        stamp = _monotonic_stamp(state, ctx)
        request = DraftRequest(
            patient_alias=ctx.patient_alias,
            as_of_utc=state.identity.as_of_utc,
            verified_facts=state.verified_facts[:20],
            observations=[
                row
                for row in state.observations
                if row.role is ObservationRole.SELECTED_CURRENT
                or any(
                    comp.baseline_observation_id == row.observation_id for comp in state.comparisons
                )
            ][:20],
            comparisons=state.comparisons[:20],
            exclusions_count=len(state.evidence_exclusions),
            prompt_version=state.identity.prompt_version or "draft-v1",
        )
        outcome: DraftOutcome = self.drafting.draft(
            request,
            mode=ctx.provider_mode,
            draft_id=str(uuid4()),
            created_at=stamp,
        )
        metadata = dict(outcome.model_metadata)
        metadata.pop("latency_ms", None)
        metadata.pop("claims_count", None)
        metadata["validation_outcome"] = outcome.validation.validation_outcome.value
        metadata["attempt_index"] = str(outcome.validation.attempt_index)
        if outcome.validation.violation_codes:
            metadata["violation_codes"] = ",".join(
                code.value for code in outcome.validation.violation_codes
            )[:128]
        if outcome.dropped_claim_count:
            metadata["dropped_claim_count"] = str(outcome.dropped_claim_count)
        # ``model`` / ``requested_model`` already live on DraftSummary.model /
        # trace metadata; cap at the S0 8-key bound without dropping identity.
        if len(metadata) > 8:
            for optional in ("prompt_version", "temperature"):
                if len(metadata) <= 8:
                    break
                metadata.pop(optional, None)
        event = _event(
            state,
            ctx,
            node=NodeName.DRAFT_SUMMARY,
            outcome=NodeOutcome.OK,
            tools=[ToolName.DRAFT_GROUNDED_SUMMARY],
        )
        return _validated(
            state,
            current_node=NodeName.DRAFT_VALIDATION,
            draft_summary=outcome.summary,
            model_metadata=metadata,
            events=[*state.events, event],
            updated_at=stamp,
        )

    def _draft_validation(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        draft = state.draft_summary
        if draft is None:
            raise ApiError(500, ErrorCode.INTERNAL, "Draft validation reached without a draft.")
        codes = [
            ViolationCode(part)
            for part in state.model_metadata.get("violation_codes", "").split(",")
            if part
        ]
        detail = ValidationDetail(
            validation_outcome=ValidationOutcome(state.model_metadata["validation_outcome"]),
            attempt_index=int(state.model_metadata.get("attempt_index", "1")),
            violation_codes=codes,
        )
        problems: list[ViolationCode] = []
        if draft.disclaimer != DEMO_NOTICE:
            problems.append(ViolationCode.MISSING_DISCLAIMER)
        if not draft.not_asserted:
            problems.append(ViolationCode.MISSING_DISCLAIMER)
        if not draft.claims and (state.verified_facts or state.comparisons or state.observations):
            problems.append(ViolationCode.SCHEMA_INVALID)
        for claim in draft.claims:
            problems.extend(sorted(content_violations(claim.text)))
        if problems:
            # Fail closed: never publish a summary missing its notice or guard.
            merged_codes = list(dict.fromkeys([*codes, *problems]))[:6]
            failed_detail = ValidationDetail(
                validation_outcome=ValidationOutcome.FALLBACK_SELECTED,
                attempt_index=detail.attempt_index,
                violation_codes=merged_codes,
            )
            validation_event = _event(
                state,
                ctx,
                node=NodeName.DRAFT_VALIDATION,
                outcome=NodeOutcome.FAILED,
                detail=failed_detail,
            )
            halted_event = _event(state, ctx, node=NodeName.HALTED, outcome=NodeOutcome.HALTED)
            err = _error(
                state,
                ctx,
                code="E_MODEL_UNAVAILABLE",
                node=NodeName.DRAFT_VALIDATION,
                message="Draft failed mandatory notice/content validation.",
                retryable=False,
            )
            return _validated(
                state,
                status=RunStatus.FAILED_TERMINAL,
                current_node=NodeName.HALTED,
                halt_reason=HaltReason.MODEL_FAILED,
                draft_summary=None,
                errors=[*state.errors, err][-10:],
                events=[*state.events, validation_event, halted_event],
                updated_at=_monotonic_stamp(state, ctx),
            )
        event = _event(
            state,
            ctx,
            node=NodeName.DRAFT_VALIDATION,
            outcome=NodeOutcome.OK,
            detail=detail,
        )
        # Setting awaiting_decision BEFORE clinician_approval's interrupt() means
        # the paused LangGraph checkpoint is already a valid S0 awaiting_decision.
        return _validated(
            state,
            status=RunStatus.AWAITING_DECISION,
            current_node=NodeName.CLINICIAN_APPROVAL,
            approval=None,
            events=[*state.events, event],
            updated_at=_monotonic_stamp(state, ctx),
        )

    @staticmethod
    def _route_after_validation(state: SharedGraphState) -> Literal["approval", "halted"]:
        return "approval" if state.status is RunStatus.AWAITING_DECISION else "halted"

    def _clinician_approval(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        raw_resume: Any = interrupt(
            {
                "run_id": state.run_id,
                "draft_id": state.draft_summary.draft_id if state.draft_summary else None,
                "prompt": "doctor_decision_required",
                "allowed_decisions": ["approve", "edit", "reject"],
            }
        )
        try:
            resume = ResumeDecisionInput.model_validate(raw_resume)
        except ValidationError as exc:
            raise ApiError(400, ErrorCode.VALIDATION, "Invalid resume decision payload.") from exc
        if (
            resume.doctor_id != ctx.principal.user_id
            or resume.doctor_id != state.identity.doctor_id
        ):
            raise ApiError(
                403, ErrorCode.FORBIDDEN, "Decision doctor does not match the run doctor."
            )
        stored_decision = self.store.get_decision(state.run_id)
        if (
            stored_decision is None
            or stored_decision.decision_id != resume.decision_id
            or stored_decision.doctor_id != resume.doctor_id
            or stored_decision.decision != resume.decision
        ):
            raise ApiError(
                409,
                ErrorCode.APPROVAL_REQUIRED,
                "No matching committed doctor decision exists for this run.",
            )

        approval = ApprovalDecision(
            decision_id=resume.decision_id,
            decision=ApprovalChoice(resume.decision),
            edited_summary=resume.edited_summary,
            reason=resume.reason,
            doctor_id=resume.doctor_id,
            decided_at=max(resume.decided_at, state.identity.started_at),
        )
        task = build_task_draft(state, resume)
        tasks = [task] if task is not None else []
        if resume.decision == "reject":
            if resume.create_follow_up_task is True:
                raise ApiError(
                    400, ErrorCode.VALIDATION, "A rejected run cannot request a follow-up task."
                )
            next_status = RunStatus.COMPLETED
        else:
            if (
                resume.decision == "edit"
                and resume.edited_summary
                and content_violations(resume.edited_summary)
            ):
                raise ApiError(
                    400,
                    ErrorCode.VALIDATION,
                    "Edited summary contains prohibited clinical interpretation or addressing.",
                )
            next_status = RunStatus.FINALIZING
        event = _event(state, ctx, node=NodeName.CLINICIAN_APPROVAL, outcome=NodeOutcome.OK)
        return _validated(
            state,
            status=next_status,
            current_node=(
                NodeName.CLINICIAN_APPROVAL
                if next_status is RunStatus.COMPLETED
                else NodeName.FINALIZE_ACTIONS
            ),
            approval=approval,
            pending_tasks=tasks,
            events=[*state.events, event],
            updated_at=max(resume.decided_at, _monotonic_stamp(state, ctx)),
        )

    @staticmethod
    def _route_after_approval(state: SharedGraphState) -> Literal["finalize", "done"]:
        if state.status is RunStatus.COMPLETED:
            return "done"
        return "finalize"

    def _finalize_actions(
        self, state: SharedGraphState, runtime: Runtime[GraphRunContext]
    ) -> dict[str, Any]:
        ctx = runtime.context
        if state.approval is None or not state.approval.recorded:
            raise ApiError(
                403, ErrorCode.APPROVAL_REQUIRED, "Doctor approval is required before finalizing."
            )
        if state.approval.decision not in {ApprovalChoice.APPROVE, ApprovalChoice.EDIT}:
            raise ApiError(
                409, ErrorCode.APPROVAL_REQUIRED, "Only an approve/edit decision may finalize."
            )
        stored = self.store.get_decision(state.run_id)
        if stored is None or stored.decision_id != state.approval.decision_id:
            raise ApiError(
                409,
                ErrorCode.APPROVAL_REQUIRED,
                "Committed approval decision missing from the demo store.",
            )
        stamp = _monotonic_stamp(state, ctx)
        task = state.pending_tasks[0] if state.pending_tasks else None
        final_summary = (
            state.approval.edited_summary
            if state.approval.decision is ApprovalChoice.EDIT and state.approval.edited_summary
            else _render_approved_summary(state)
        )
        # Phase B: task + in-app notification + completed snapshot commit atomically.
        self.store.finalize_phase_b(
            state=_validated_state(
                state,
                status=RunStatus.COMPLETED,
                current_node=NodeName.FINALIZE_ACTIONS,
                created_task_ids=[task.task_id] if task else [],
                updated_at=stamp,
            ),
            decision_row=stored,
            task_draft=task,
            final_summary=final_summary,
            created_at=stamp,
            banner=None,
            dropped_claim_count=int(state.model_metadata.get("dropped_claim_count", "0")),
        )
        detail = FinalizeDetail(
            approval_decision=state.approval.decision.value,
            task_created=task is not None,
            notification_created=bool(task and task.notification_text),
        )
        event = _event(
            state,
            ctx,
            node=NodeName.FINALIZE_ACTIONS,
            outcome=NodeOutcome.OK,
            tools=[ToolName.CREATE_IN_APP_TASK] if task else [],
            detail=detail,
        )
        return _validated(
            state,
            status=RunStatus.COMPLETED,
            current_node=NodeName.FINALIZE_ACTIONS,
            created_task_ids=[task.task_id] if task else [],
            events=[*state.events, event],
            updated_at=stamp,
        )

    def _halted(self, state: SharedGraphState, runtime: Runtime[GraphRunContext]) -> dict[str, Any]:
        # halt/unavailable already appended their halted trace in the gate or
        # validation node so unavailable never fabricates a GateDetail. If the
        # last event is already halted, keep events unchanged.
        if state.events and state.events[-1].node is NodeName.HALTED:
            return _validated(state, current_node=NodeName.HALTED)
        ctx = runtime.context
        event = _event(state, ctx, node=NodeName.HALTED, outcome=NodeOutcome.HALTED)
        return _validated(
            state,
            current_node=NodeName.HALTED,
            events=[*state.events, event],
            updated_at=_monotonic_stamp(state, ctx),
        )

    # -- public drivers ------------------------------------------------------#

    @staticmethod
    def _extract_result(raw: dict[str, Any]) -> GraphRunResult:
        interrupts = raw.get("__interrupt__") or ()
        payload = None
        if interrupts:
            first = interrupts[0]
            payload = getattr(first, "value", None)
        clean = {key: value for key, value in raw.items() if key != "__interrupt__"}
        state = SharedGraphState.model_validate_json(json.dumps(clean, default=_json_default))
        return GraphRunResult(state=state, interrupted=bool(interrupts), interrupt_payload=payload)

    def run_until_pause(self, state: SharedGraphState, ctx: GraphRunContext) -> GraphRunResult:
        config = {"configurable": {"thread_id": state.run_id}}
        raw = self.graph.invoke(state, config=config, context=ctx)
        result = self._extract_result(raw)
        checkpoint_id = None
        try:
            snapshot = self.graph.get_state(config)
            checkpoint_id = snapshot.config["configurable"].get("checkpoint_id")
        except Exception:  # pragma: no cover - informational checkpoint id only
            checkpoint_id = None
        if checkpoint_id:
            token = str(checkpoint_id)[:64]
            if re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", token):
                result = GraphRunResult(
                    state=SharedGraphState.revalidate(
                        result.state.model_copy(
                            update={
                                "checkpoint": CheckpointRef(
                                    checkpoint_id=token,
                                    thread_id=result.state.run_id,
                                    last_completed_node=result.state.events[-1].node
                                    if result.state.events
                                    else None,
                                    claimed_status=result.state.status,
                                )
                            }
                        )
                    ),
                    interrupted=result.interrupted,
                    interrupt_payload=result.interrupt_payload,
                )
        return result

    def revalidate_from_gate(self, state: SharedGraphState, ctx: GraphRunContext) -> GraphRunResult:
        """Re-enter ``fact_verify_gate`` (never ``intake_validate``) on warm or cold state.

        ``graph.invoke(state, config)`` on an existing checkpoint only merges a
        partial update at the halted ``END`` node; ``update_state(...,
        as_node='intake_validate')`` + ``invoke(None)`` schedules its sole
        successor ``fact_verify_gate`` so F1 genuinely re-evaluates live truth.
        """
        validated = SharedGraphState.revalidate(state)
        config = {"configurable": {"thread_id": validated.run_id}}
        self.graph.update_state(config, validated, as_node=NodeName.INTAKE_VALIDATE.value)
        raw = self.graph.invoke(None, config=config, context=ctx)
        return self._extract_result(raw)

    def resume_with_decision(
        self, state: SharedGraphState, resume: ResumeDecisionInput, ctx: GraphRunContext
    ) -> GraphRunResult:
        config = {"configurable": {"thread_id": state.run_id}}
        snapshot = self.graph.get_state(config)
        if not snapshot.next:
            # Cold checkpointer: seed the validated pre-approval state from the
            # authoritative demo store and resume at clinician_approval.
            self.graph.update_state(
                config,
                state,
                as_node=NodeName.DRAFT_VALIDATION.value,
            )
        raw = self.graph.invoke(Command(resume=resume.model_dump()), config=config, context=ctx)
        return self._extract_result(raw)


def _validated_state(state: SharedGraphState, **changes: Any) -> SharedGraphState:
    return _validated(state, **changes)


def _render_approved_summary(state: SharedGraphState) -> str:
    draft = state.draft_summary
    if draft is None:
        raise ApiError(409, ErrorCode.APPROVAL_REQUIRED, "Approved summary requires a draft.")
    lines = [claim.text for claim in draft.claims]
    for item in draft.uncertainties:
        lines.append(f"Note: {item}")
    lines.extend(draft.not_asserted)
    lines.append(draft.disclaimer)
    return "\n".join(lines)[:4000]


__all__ = [
    "DemoGraphRunner",
    "GraphRunContext",
    "GraphRunResult",
    "ResumeDecisionInput",
    "build_initial_state",
    "build_task_draft",
    "sync_app_run_status",
    "upload_root_for",
]
