"""Wire schemas for the isolated academic demo workflow API (``ARENA_10_API_HANDOFF`` §3).

Mounted only when ``settings.demo_workflow_active`` is true. Never part of the
default 17-path P1-P3 OpenAPI surface.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agents.state import (
    DEMO_NOTICE,
    STATE_SCHEMA_VERSION,
    WORKFLOW_VERSION,
    AgentError,
    ApprovalDecision,
    ComparisonResult,
    DraftSummary,
    EvidenceExclusion,
    GateDecision,
    GateIssueRef,
    GateUnavailableReason,
    HaltReason,
    NodeEvent,
    NodeName,
    ObservationView,
    ReviewFlag,
    RunStatus,
    VerifiedFact,
)
from app.core.enums import MAPPING_VERSION
from app.schemas.document import DocumentMeta, VerificationIssue
from app.schemas.observation import ObservationRead

POLICY_REFERENCE_VERSION = "demo-policy-1.1.0"
UuidText = str


class _StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DemoEnvelope(BaseModel):
    demo_only: Literal[True] = True
    disclaimer: Literal["EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"] = DEMO_NOTICE


class EmptyBody(_StrictBody):
    """Explicit empty JSON body for action endpoints (``{}``)."""


class DraftingStatusView(BaseModel):
    ollama_configured: bool
    ollama_base_url: str
    configured_model: str | None
    supported_local_model: str
    fallback_enabled: bool
    active_mode: Literal["ollama", "deterministic_fallback"]


class DemoCaseStatus(BaseModel):
    case_id: str
    external_ref: str
    patient_id: str | None
    seeded: bool


DEMO_REVIEW_EVALUATED_RULES: tuple[str, ...] = ("DR-001", "DR-003", "DR-005", "DR-008", "DR-009")


class DemoReviewParametersView(BaseModel):
    """Owner-ratified arbitrary synthetic demo parameters (NOT clinical thresholds)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    baseline_lookback_days: int
    stale_measurement_days: int
    demo_delta_systolic_mmHg: str
    demo_delta_diastolic_mmHg: str
    demo_delta_heart_rate_bpm: str
    demo_delta_glucose_mgdl: str
    ocr_confidence_floor: str
    conflict_tolerance: str
    max_items_per_type: int
    demo_as_of_utc: str


class DemoReviewPolicyView(BaseModel):
    """Explicit DEMO_ONLY ratification boundary, isolated from general runtime policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version: str
    policy_reference_sha256: str
    notice: str
    scope: Literal["demo_only_ratified_synthetic"] = "demo_only_ratified_synthetic"
    general_runtime_policy_status: Literal["unapproved"] = "unapproved"
    demo_only: Literal[True] = True
    evaluated_rule_ids: list[str]
    gated_prohibited_rule_ids: list[Literal["DR-006"]] = ["DR-006"]
    dr006_policy: Literal["prohibited_denied"] = "prohibited_denied"
    review_items_persisted: Literal[False] = False
    authorization_ref: str
    parameters: DemoReviewParametersView


class DemoReviewItemView(BaseModel):
    """One read-only DEMO_ONLY review prompt over stored run-scoped evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    display_order: int
    rule_id: Literal["DR-001", "DR-003", "DR-005", "DR-008", "DR-009"]
    reason_code: str
    workflow_hint: Literal["verification_needed", "data_quality", "change_to_review"]
    message: str
    trust_basis: Literal["doctor_verified", "self_reported", "mixed"]
    evidence: list[str]
    evidence_observation_ids: list[str]
    stored_lineage_proved: bool
    policy_version: str
    dedupe_key: str
    demo_only: Literal[True] = True


class DemoReviewExclusionView(BaseModel):
    """Layered exclusion identity (L0 loader / L1 eligibility / L2 evaluator)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    layer: Literal["l0_lineage", "l1_eligibility", "l2_evaluator"]
    observation_id: str
    reason_code: str


class DemoReviewResultView(BaseModel):
    """Truthful read-only demo review outcome; never implies S0 runtime policy activation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_status: Literal["executed", "not_executed", "unavailable", "denied"]
    demo_only: Literal[True] = True
    general_runtime_rules_executed: Literal[False] = False
    review_items_persisted: Literal[False] = False
    evaluator: Literal["p4_rb2_deterministic_readonly_adapter"] = (
        "p4_rb2_deterministic_readonly_adapter"
    )
    not_executed_reason: str | None = None
    denial_reason: str | None = None
    policy: DemoReviewPolicyView | None = None
    gate_evaluation_id: str | None = None
    gate_input_fingerprint_sha256: str | None = None
    bridge_input_fingerprint_sha256: str | None = None
    input_identity_sha256: str | None = None
    output_identity_sha256: str | None = None
    history_window_days: int = 90
    selected_observation_count: int = 0
    eligible_history_observation_count: int = 0
    scoped_observation_count: int = 0
    active_fact_count: int = 0
    items: list[DemoReviewItemView] = Field(default_factory=list)
    counts_by_rule: dict[str, int] = Field(
        default_factory=lambda: dict.fromkeys(DEMO_REVIEW_EVALUATED_RULES, 0)
    )
    exclusions: list[DemoReviewExclusionView] = Field(default_factory=list)

    @classmethod
    def not_executed(cls, reason: str) -> DemoReviewResultView:
        return cls(
            execution_status="not_executed",
            not_executed_reason=reason,
            counts_by_rule={},
        )


class DemoWorkflowStatusResponse(DemoEnvelope):
    enabled: Literal[True] = True
    lifecycle: Literal["single_process_sequential"] = "single_process_sequential"
    workflow_version: str = WORKFLOW_VERSION
    state_schema_version: str = STATE_SCHEMA_VERSION
    policy_version: str = POLICY_REFERENCE_VERSION
    policy_status: Literal["unapproved"] = "unapproved"
    rules_executed: Literal[False] = False
    mapping_version: str = MAPPING_VERSION
    as_of_utc: str
    document_free_supported: Literal[False] = False
    min_verified_documents_per_run: Literal[1] = 1
    max_selected_observations: Literal[6] = 6
    checkpoint_persistence: Literal["in_process_memory_only"] = "in_process_memory_only"
    durable_demo_store: Literal["isolated_sqlite_decisions_tasks_and_snapshots"] = (
        "isolated_sqlite_decisions_tasks_and_snapshots"
    )
    restart_recovery_supported: Literal[False] = False
    demo_review: DemoReviewPolicyView | None = None
    drafting: DraftingStatusView
    cases: list[DemoCaseStatus]
    limitations: list[str]


class DemoDocumentListResponse(DemoEnvelope):
    patient_id: str
    items: list[DocumentMeta]


class DocumentReadinessItem(BaseModel):
    meta: DocumentMeta
    active_fact_count: int
    verified_fact_count: int
    selectable: bool
    blocking_reasons: list[str]
    verification_issues: list[VerificationIssue]


class PatientReadinessResponse(DemoEnvelope):
    patient_id: str
    as_of_utc: str
    documents: list[DocumentReadinessItem]
    recent_observations: list[ObservationRead]
    default_observation_ids: list[str]
    document_free_supported: Literal[False] = False


class DemoRunCreateRequest(_StrictBody):
    patient_id: str = Field(min_length=36, max_length=36)
    document_ids: list[str] = Field(min_length=1, max_length=5)
    observation_ids: list[str] = Field(default_factory=list, max_length=6)
    omission_document_ids: list[str] = Field(default_factory=list, max_length=28)
    provider: Literal["auto", "deterministic_fallback", "ollama"] = "auto"

    @field_validator("document_ids", "observation_ids", "omission_document_ids")
    @classmethod
    def _canonical_unique_uuids(cls, value: list[str]) -> list[str]:
        import uuid

        cleaned = [item.strip().lower() for item in value]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("identifiers must be unique")
        for item in cleaned:
            parsed = uuid.UUID(item)
            if str(parsed) != item:
                raise ValueError("identifiers must be canonical lowercase UUIDs")
        return cleaned

    @model_validator(mode="after")
    def _disjoint(self) -> Self:
        if set(self.document_ids) & set(self.omission_document_ids):
            raise ValueError("an omitted recovery source cannot also be selected")
        return self


class DemoDecisionRequest(_StrictBody):
    decision: Literal["approve", "edit", "reject"]
    edited_summary: str | None = Field(default=None, min_length=1, max_length=4000)
    reason: str | None = Field(default=None, max_length=500)
    create_follow_up_task: bool | None = None
    task_title: str | None = Field(default=None, min_length=1, max_length=160)
    task_due_date: date | None = None
    task_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _decision_consistency(self) -> Self:
        if self.decision == "edit" and not (self.edited_summary and self.edited_summary.strip()):
            raise ValueError("edited_summary is required for an edit decision")
        if self.decision != "edit" and self.edited_summary is not None:
            raise ValueError("edited_summary is only allowed for an edit decision")
        if self.decision == "reject":
            if self.create_follow_up_task is True:
                raise ValueError("a rejected run cannot create a follow-up task")
            if any(
                value is not None for value in (self.task_title, self.task_due_date, self.task_note)
            ):
                raise ValueError("task fields are not allowed on a rejected run")
        return self


class FollowUpTaskView(BaseModel):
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
    status: Literal["open", "completed"]
    created_at: str
    completed_at: str | None


class ApprovedFollowUpView(BaseModel):
    workflow_run_id: str
    patient_id: str
    decision_id: str
    decision: Literal["approve", "edit"]
    final_summary: str
    summary_source: Literal["approved_grounded_draft", "doctor_edited"]
    provider: Literal["ollama", "deterministic_fallback"]
    model: str | None
    execution_status: str
    doctor_id: str
    decided_at: str
    tasks: list[FollowUpTaskView]
    disclaimer: str = DEMO_NOTICE


class TaskListResponse(DemoEnvelope):
    items: list[FollowUpTaskView]


class TaskCompleteResponse(DemoEnvelope):
    task: FollowUpTaskView


class FollowUpListResponse(DemoEnvelope):
    items: list[ApprovedFollowUpView]


class DemoRunSummary(BaseModel):
    run_id: str
    patient_id: str
    doctor_id: str
    status: RunStatus
    halt_reason: HaltReason | None
    as_of_utc: str
    provider: str | None
    decision: Literal["approve", "edit", "reject"] | None
    task_count: int
    demo_review_status: Literal["executed", "not_executed", "unavailable", "denied"] = (
        "not_executed"
    )
    demo_review_item_count: int = 0
    updated_at: str


class DemoRunListResponse(DemoEnvelope):
    items: list[DemoRunSummary]


class SelectionView(BaseModel):
    document_ids: list[str]
    observation_ids: list[str]
    omission_document_ids: list[str]
    selection_fingerprint: str


class GateView(BaseModel):
    gate_evaluation_id: str | None
    gate_version: str
    decision: GateDecision
    input_fingerprint_sha256: str
    blocking_fact_count: int
    unavailable_reason: GateUnavailableReason | None
    issues: list[GateIssueRef]
    historical_excluded_vi002_ids: list[str]


class EvidenceBundleView(BaseModel):
    bridge_input_fingerprint_sha256: str | None
    history_policy: Literal["f2-history-365d-v1"] = "f2-history-365d-v1"
    verified_facts: list[VerifiedFact]
    observations: list[ObservationView]
    comparisons: list[ComparisonResult]
    exclusions: list[EvidenceExclusion]
    no_current_reason: Literal["no_current_selected"] | None


class DraftView(DraftSummary):
    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    banner: str | None = None
    dropped_claim_count: int = 0


class DemoRunView(DemoEnvelope):
    run_id: str
    thread_id: str
    patient_id: str
    doctor_id: str
    status: RunStatus
    current_node: NodeName | None
    halt_reason: HaltReason | None
    workflow_version: str
    state_schema_version: str
    policy_version: str
    policy_status: Literal["unapproved"] = "unapproved"
    rules_executed: Literal[False] = False
    mapping_version: str
    as_of_utc: str
    replayed: bool = False
    selection: SelectionView
    gate: GateView | None
    evidence: EvidenceBundleView | None
    review_flags: list[ReviewFlag]
    demo_review: DemoReviewResultView = Field(
        default_factory=lambda: DemoReviewResultView.not_executed(
            "snapshot_precedes_demo_review_feature"
        )
    )
    draft: DraftView | None
    approval: ApprovalDecision | None
    final_summary: str | None
    tasks: list[FollowUpTaskView]
    events: list[NodeEvent]
    errors: list[AgentError]
    allowed_actions: list[Literal["decision", "revalidate"]]


__all__ = [
    "DEMO_REVIEW_EVALUATED_RULES",
    "ApprovedFollowUpView",
    "DemoCaseStatus",
    "DemoDecisionRequest",
    "DemoDocumentListResponse",
    "DemoEnvelope",
    "DemoReviewExclusionView",
    "DemoReviewItemView",
    "DemoReviewParametersView",
    "DemoReviewPolicyView",
    "DemoReviewResultView",
    "DemoRunCreateRequest",
    "DemoRunListResponse",
    "DemoRunSummary",
    "DemoRunView",
    "DemoWorkflowStatusResponse",
    "DocumentReadinessItem",
    "DraftView",
    "DraftingStatusView",
    "EmptyBody",
    "EvidenceBundleView",
    "FollowUpListResponse",
    "FollowUpTaskView",
    "GateView",
    "PatientReadinessResponse",
    "SelectionView",
    "TaskCompleteResponse",
    "TaskListResponse",
]
