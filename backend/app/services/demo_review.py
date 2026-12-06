"""Read-only DEMO_ONLY review evaluation over real run-scoped stored evidence.

Owner authorization: ``OWNER-AUTHORIZE-FUNCTIONAL-V1-FINAL-INTEGRATION``
(PR #49 comment ``7456002511``, 2026-12-06). The exact documented synthetic
``demo-policy-1.1.0`` parameters are ratified **for this isolated demo only**.

This module is NOT a parallel rule engine: it reuses RB3's accepted read-only
adapter steps (Phase-1 F2/RB1 cross-checks, F1 gate re-inspection, L0/L1
provenance and eligibility reconstruction, full 90-day explicit-history
comparison, canonical input/output identities, T12 DR-006 whole-invocation
denial and T13 evidence-scope resolution) and invokes the frozen deterministic
``evaluate_p4_rb2_offline_fixture`` evaluator unchanged.

Zero writes: no ``ReviewItem``, ``ReviewEvaluation``, ``EvidenceLink`` or
``AuditEvent`` rows are created, no ``BEGIN IMMEDIATE`` writer lock is taken,
and the read transaction is always rolled back. ``SharedGraphState`` honesty
literals (``policy_status='unapproved'``, ``rules_executed=False``,
``review_flags=[]``) and the unaccepted general runtime policy are untouched.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import format_utc, parse_utc
from app.core.enums import MAPPING_VERSION, Role
from app.core.errors import ApiError, ErrorCode
from app.core.policies import Principal, require_assigned_patient, require_doctor
from app.db.models import (
    Document,
    ExtractedFact,
    FactVerification,
    Observation,
    Patient,
    RunGateEvaluation,
    RunSelectedDocument,
    RunSelectedObservation,
    RunSourceOmission,
    User,
    UserSession,
    WorkflowRun,
)
from app.schemas.demo_workflow import (
    DEMO_REVIEW_EVALUATED_RULES,
    DemoReviewExclusionView,
    DemoReviewItemView,
    DemoReviewParametersView,
    DemoReviewPolicyView,
    DemoReviewResultView,
)
from app.schemas.p4_rb2_offline_rules import (
    OfflineObservation,
    OfflineRuleError,
    OfflineRuleInput,
    OfflineRulePolicy,
)
from app.schemas.p4_rb3_review_persistence import (
    LayeredEvidenceExclusionsV1,
    PersistedEvidenceExclusionV1,
    RB3DenialReason,
)
from app.schemas.p4_run_bound_preview import RunBoundReviewInputPreviewV1
from app.schemas.p5_review_evidence import EvaluableReviewEvidenceV2
from app.services import p4_rb3_review_persistence as rb3
from app.services.monitoring import MonitoringInputError, ObservationSnapshot, admissibility_reason
from app.services.p4_explicit_history import (
    ExplicitCurrentComparison,
    compare_explicit_current_with_history,
)
from app.services.p4_rb2_offline_rules import evaluate_p4_rb2_offline_fixture
from app.services.p4_readonly_provenance import MAX_OFFLINE_ROWS, load_readonly_provenance_evidence
from app.services.p4_run_bound_preview import build_p4_run_bound_review_input_preview
from app.services.p5_evidence_bridge import CONTRACT_VERSION, build_run_evaluable_review_evidence
from app.services.p5_run_foundation import (
    POLICY_REFERENCE_VERSION,
    STATE_SCHEMA_VERSION,
    WORKFLOW_VERSION,
)
from app.services.p5_run_gate import GATE_VERSION, inspect_current_run_gate_locked

DEMO_REVIEW_AUTHORIZATION_REF = (
    "OWNER-AUTHORIZE-FUNCTIONAL-V1-FINAL-INTEGRATION (PR #49 issuecomment-7456002511)"
)
DEMO_REVIEW_ADAPTER_VERSION = "demo-readonly-review-1.0.0"


def ratified_demo_review_policy_view() -> DemoReviewPolicyView:
    """Typed view of the exact owner-ratified synthetic parameters (verified by RB3)."""
    candidate = rb3._validated_pinned_policy()
    return DemoReviewPolicyView(
        policy_version=candidate.policy_version,
        policy_reference_sha256=rb3.RB3_PINNED_POLICY_SHA256,
        notice=candidate.notice,
        evaluated_rule_ids=list(DEMO_REVIEW_EVALUATED_RULES),
        authorization_ref=DEMO_REVIEW_AUTHORIZATION_REF,
        parameters=DemoReviewParametersView(
            baseline_lookback_days=candidate.baseline_lookback_days,
            stale_measurement_days=candidate.stale_measurement_days,
            demo_delta_systolic_mmHg=str(candidate.demo_delta_systolic_mmHg),
            demo_delta_diastolic_mmHg=str(candidate.demo_delta_diastolic_mmHg),
            demo_delta_heart_rate_bpm=str(candidate.demo_delta_heart_rate_bpm),
            demo_delta_glucose_mgdl=str(candidate.demo_delta_glucose_mgdl),
            ocr_confidence_floor=str(candidate.ocr_confidence_floor),
            conflict_tolerance=str(candidate.conflict_tolerance),
            max_items_per_type=candidate.max_items_per_type,
            demo_as_of_utc=format_utc(candidate.demo_as_of_utc),
        ),
    )


def evaluate_demo_readonly_review(
    db: Session,
    *,
    principal: Principal,
    run_id: str,
    auth_clock: datetime,
    upload_root: str,
) -> DemoReviewResultView:
    """Evaluate DR-001/003/005/008/009 (and conservative DR-006 gate) read-only.

    Requires a fresh, clean ``Session`` on ``app.db``. Every denial fails closed
    with zero emitted flags; DR-006 returns ``execution_status='denied'`` with an
    empty item list (whole-invocation denial). Never writes to ``app.db``.
    """
    if not isinstance(principal, Principal):
        raise ApiError(403, ErrorCode.FORBIDDEN, "Authenticated doctor required.")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ApiError(400, ErrorCode.VALIDATION, "Run identifier required.")
    if not isinstance(upload_root, str) or not upload_root:
        raise ApiError(400, ErrorCode.VALIDATION, "Trusted local source root required.")
    if not isinstance(auth_clock, datetime) or auth_clock.tzinfo is None:
        raise ApiError(400, ErrorCode.VALIDATION, "Aware validation clock required.")
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        raise ApiError(400, ErrorCode.VALIDATION, "A fresh clean Session is required.")

    policy_view = ratified_demo_review_policy_view()
    with localcontext(rb3._RB3_ARITHMETIC_CONTEXT):
        # --- Phase 1: read-only F2 & RB1 pins (helpers own & roll back locks) ---
        try:
            evidence = build_run_evaluable_review_evidence(
                db,
                principal=principal,
                run_id=run_id,
                validation_clock=auth_clock,
                upload_root=upload_root,
            )
            preview = build_p4_run_bound_review_input_preview(
                db,
                principal=principal,
                run_id=run_id,
                validation_clock=auth_clock,
                upload_root=upload_root,
            )
        except OverflowError:
            raise rb3._deny(
                RB3DenialReason.MEASUREMENT_TIMESTAMP_OUT_OF_SUPPORTED_RANGE.value
            ) from None

        if (
            preview.contract_version != "p4-rb1-preview-1.0.0"
            or preview.policy_version != rb3.RB3_POLICY_VERSION
            or preview.policy_reference_sha256 != rb3.RB3_PINNED_POLICY_SHA256
            or preview.policy_baseline_lookback_days != 90
            or preview.as_of_utc != rb3.RB3_PINNED_AS_OF_UTC
            or preview.runtime_evaluable is not False
            or preview.rules_executed is not False
            or preview.policy_status != "unapproved"
            or preview.review_items_persisted is not False
            or evidence.contract_version != CONTRACT_VERSION
            or evidence.gate_version != GATE_VERSION
            or evidence.bridge_validated is not True
            or evidence.runtime_evaluable is not False
            or evidence.rules_executed is not False
            or evidence.policy_status != "unapproved"
        ):
            raise rb3._deny("Phase-1 preview or F2 literals do not match pinned bounds.")

        if evidence.as_of_utc != rb3.RB3_PINNED_AS_OF_UTC:
            raise rb3._deny("F2 run clock does not match pinned demo evaluation clock.")
        try:
            as_of_clock = parse_utc(preview.as_of_utc)
        except (TypeError, ValueError, AttributeError):
            raise rb3._deny("Invalid preview UTC clock.") from None

        if (
            preview.run_id != evidence.run_id
            or preview.run_id != run_id
            or preview.patient_id != evidence.patient_id
            or preview.doctor_id != evidence.doctor_id
            or preview.as_of_utc != evidence.as_of_utc
            or preview.policy_version != evidence.policy_version
            or preview.gate_evaluation_id != evidence.gate_evaluation_id
            or preview.gate_input_fingerprint_sha256 != evidence.gate_input_fingerprint_sha256
            or preview.bridge_input_fingerprint_sha256 != evidence.bridge_input_fingerprint_sha256
            or preview.selected_document_ids != evidence.selected_document_ids
            or preview.selected_observation_ids != evidence.selected_observation_ids
            or preview.history_exclusions != evidence.history_exclusions
            or preview.verified_facts != evidence.verified_facts
            or preview.selected_observations != evidence.selected_observations
            or preview.no_current_reason != evidence.no_current_reason
        ):
            raise rb3._deny("Phase-1 F2 and RB1 DTOs disagree.")

        if db.in_transaction() or db.new or db.dirty or db.deleted:
            raise ApiError(400, ErrorCode.VALIDATION, "A fresh clean Session is required.")

        # --- Read-only pin phase: deferred READ transaction, always rolled back ---
        db.connection()
        try:
            return _evaluate_in_read_transaction(
                db,
                principal=principal,
                run_id=run_id,
                auth_clock=auth_clock,
                as_of_clock=as_of_clock,
                upload_root=upload_root,
                evidence=evidence,
                preview=preview,
                policy_view=policy_view,
            )
        finally:
            # Proof of read-only discipline before releasing the transaction.
            if db.new or db.dirty or db.deleted:
                db.rollback()
                raise ApiError(
                    409,
                    ErrorCode.VALIDATION,
                    "Read-only demo review attempted an ORM state mutation.",
                )
            db.rollback()


def _evaluate_in_read_transaction(
    db: Session,
    *,
    principal: Principal,
    run_id: str,
    auth_clock: datetime,
    as_of_clock: datetime,
    upload_root: str,
    evidence: EvaluableReviewEvidenceV2,
    preview: RunBoundReviewInputPreviewV1,
    policy_view: DemoReviewPolicyView,
) -> DemoReviewResultView:
    require_doctor(principal)
    run = db.get(WorkflowRun, run_id)
    if run is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Run is unavailable.")
    if run.doctor_id != principal.user_id:
        raise ApiError(403, ErrorCode.FORBIDDEN, "Run is unavailable to this doctor.")

    stored_session = db.execute(
        select(UserSession).where(
            UserSession.id == principal.session_id,
            UserSession.user_id == principal.user_id,
        )
    ).scalar_one_or_none()
    try:
        session_active = (
            stored_session is not None
            and stored_session.revoked_at is None
            and parse_utc(stored_session.created_at)
            <= auth_clock
            < parse_utc(stored_session.expires_at)
        )
    except (TypeError, ValueError, AttributeError):
        session_active = False
    user = db.get(User, principal.user_id)
    if not session_active or user is None or user.role != Role.DOCTOR.value or user.is_active != 1:
        raise ApiError(403, ErrorCode.FORBIDDEN, "An active doctor session is required.")

    patient = db.get(Patient, run.patient_id)
    if (
        patient is None
        or patient.data_source != "synthetic_fixture"
        or patient.id != run.patient_id
    ):
        raise ApiError(403, ErrorCode.FORBIDDEN, "Synthetic patient scope is required.")
    require_assigned_patient(principal, assigned_doctor_id=patient.assigned_doctor_id)

    # Inside the demo graph's review_rules node, workflow_run is still queued
    # (sync_app_run_status mirrors execution state only after invoke returns).
    if run.status != "queued":
        raise rb3._deny("Run is not queued for read-only demo review evaluation.")
    if (
        run.mapping_version != MAPPING_VERSION
        or run.workflow_version != WORKFLOW_VERSION
        or run.state_schema_version != STATE_SCHEMA_VERSION
        or run.policy_version != POLICY_REFERENCE_VERSION
        or any(
            value is not None for value in (run.current_node, run.halt_reason, run.checkpoint_ref)
        )
    ):
        raise rb3._deny("Run version identity or execution state is invalid.")
    try:
        run_clock = parse_utc(run.as_of_utc)
    except (TypeError, ValueError, AttributeError):
        raise rb3._deny("Invalid persisted run clock.") from None
    if run.as_of_utc != rb3.RB3_PINNED_AS_OF_UTC or run_clock != as_of_clock:
        raise rb3._deny("Persisted run clock does not match pinned evaluation clock.")
    if run.patient_id != preview.patient_id or run.doctor_id != preview.doctor_id:
        raise rb3._deny("Run scope differs from Phase-1 pin.")

    receipt_gate = inspect_current_run_gate_locked(
        db, principal=principal, run_id=run.id, at=auth_clock, upload_root=upload_root
    )
    if (
        receipt_gate.decision != "proceed"
        or receipt_gate.blocking_fact_count != 0
        or receipt_gate.gate_version != GATE_VERSION
    ):
        raise rb3._deny("Current F1 gate is not eligible.")

    stored_gate = db.execute(
        select(RunGateEvaluation).where(
            RunGateEvaluation.workflow_run_id == run.id,
            RunGateEvaluation.gate_version == GATE_VERSION,
            RunGateEvaluation.input_fingerprint_sha256 == receipt_gate.input_fingerprint_sha256,
            RunGateEvaluation.decision == "proceed",
        )
    ).scalar_one_or_none()
    if (
        stored_gate is None
        or stored_gate.id != preview.gate_evaluation_id
        or receipt_gate.input_fingerprint_sha256 != preview.gate_input_fingerprint_sha256
        or receipt_gate.gate_version != evidence.gate_version
    ):
        raise rb3._deny("F1 gate identity changed since Phase-1 pin.")

    selected_docs_manifest = tuple(
        db.execute(
            select(RunSelectedDocument)
            .where(RunSelectedDocument.workflow_run_id == run.id)
            .order_by(RunSelectedDocument.document_id)
        ).scalars()
    )
    selected_obs_manifest = tuple(
        db.execute(
            select(RunSelectedObservation)
            .where(RunSelectedObservation.workflow_run_id == run.id)
            .order_by(RunSelectedObservation.observation_id)
        ).scalars()
    )
    omissions_manifest = tuple(
        db.execute(
            select(RunSourceOmission)
            .where(RunSourceOmission.workflow_run_id == run.id)
            .order_by(RunSourceOmission.document_id)
        ).scalars()
    )
    if (
        not 1 <= len(selected_docs_manifest) <= rb3.MAX_SELECTED_DOCUMENTS
        or len(selected_obs_manifest) > rb3.MAX_MANIFEST_OBSERVATIONS
        or len(omissions_manifest) > rb3.MAX_MANIFEST_OMISSIONS
        or len(selected_obs_manifest) > rb3.MAX_SELECTED_CURRENT
    ):
        raise rb3._deny("Run manifest bounds exceeded.")
    document_ids = tuple(item.document_id for item in selected_docs_manifest)
    observation_ids = tuple(item.observation_id for item in selected_obs_manifest)
    if len(set(document_ids)) != len(document_ids) or len(set(observation_ids)) != len(
        observation_ids
    ):
        raise rb3._deny("Run manifest contains duplicate identifiers.")
    if (
        document_ids != evidence.selected_document_ids
        or observation_ids != evidence.selected_observation_ids
    ):
        raise rb3._deny("Run manifest selection changed since Phase-1 pin.")

    docs_by_id: dict[str, Document] = {}
    file_hashes: dict[str, str] = {}
    for item in selected_docs_manifest:
        doc = db.get(Document, item.document_id)
        if doc is None:
            raise rb3._deny("Selected document scope changed.")
        if doc.patient_id != run.patient_id:
            raise ApiError(
                403, ErrorCode.SCOPE_VIOLATION, "Selected document belongs to another patient."
            )
        if (
            doc.sha256 != item.source_sha256
            or doc.extraction_status != item.source_status
            or doc.extraction_status != "verified"
            or doc.failure_code is not None
        ):
            raise rb3._deny("Selected document state changed.")
        docs_by_id[doc.id] = doc
        file_hashes[doc.id] = rb3._rehash_document_bytes(doc, upload_root)

    all_facts = tuple(
        db.execute(
            select(ExtractedFact)
            .where(ExtractedFact.document_id.in_(document_ids))
            .order_by(ExtractedFact.id)
            .limit(rb3.MAX_SELECTED_FACTS + 1)
        ).scalars()
    )
    if len(all_facts) > rb3.MAX_SELECTED_FACTS:
        raise rb3._deny("Selected facts exceed bounded cap.")
    for fact in all_facts:
        if fact.patient_id != run.patient_id:
            raise ApiError(
                403, ErrorCode.SCOPE_VIOLATION, "Selected fact belongs to another patient."
            )
    fact_ids = tuple(f.id for f in all_facts)
    all_decisions = (
        tuple(
            db.execute(
                select(FactVerification)
                .where(FactVerification.fact_id.in_(fact_ids))
                .order_by(FactVerification.id)
            ).scalars()
        )
        if fact_ids
        else ()
    )

    # Complete scoped observation snapshot (never a truncated UI list).
    obs_rows = tuple(
        db.execute(
            select(Observation)
            .where(Observation.patient_id == run.patient_id)
            .order_by(Observation.id)
            .limit(MAX_OFFLINE_ROWS + 1)
        ).scalars()
    )
    if len(obs_rows) > MAX_OFFLINE_ROWS:
        raise rb3._deny("Too many scoped patient observations.")
    obs_rows_by_id = {row.id: row for row in obs_rows}

    provenance = load_readonly_provenance_evidence(
        db, principal=principal, patient_id=run.patient_id, as_of_utc=as_of_clock
    )
    if len(provenance.records) > MAX_OFFLINE_ROWS or len(provenance.records) != len(obs_rows_by_id):
        raise rb3._deny("Scoped patient observation snapshot changed.")
    provenance_by_obs = {entry.observation.id: entry for entry in provenance.records}
    if len(provenance_by_obs) != len(provenance.records) or set(provenance_by_obs) != set(
        obs_rows_by_id
    ):
        raise rb3._deny("Scoped observation snapshot mismatch.")

    l0_checks = tuple(
        sorted(
            PersistedEvidenceExclusionV1(item.observation_id, item.reason)
            for item in provenance.lineage_exclusions
        )
    )
    l0_excluded_ids = {item.observation_id for item in l0_checks}

    doc_set = set(document_ids)
    current_set = set(observation_ids)
    l1_list: list[PersistedEvidenceExclusionV1] = []
    eligible_history_ids_list: list[str] = []
    eligible_history_snapshots: list[ObservationSnapshot] = []
    proved_by_obs: dict[str, bool] = {}

    for obs_id in sorted(provenance_by_obs):
        entry = provenance_by_obs[obs_id]
        obs_row = obs_rows_by_id[obs_id]
        src_reason = rb3._l1_source_reason(
            db, entry=entry, patient_id=run.patient_id, doc_set=doc_set
        )
        proved_by_obs[obs_id] = bool(
            entry.source == "verified_document"
            and obs_row.trust_level == "doctor_verified"
            and obs_row.verified_by_user_id is not None
            and obs_row.verified_at is not None
            and entry.source_fact_id is not None
            and entry.source_document_id is not None
            and entry.source_fact_verification_status == "verified"
            and obs_id not in l0_excluded_ids
            and src_reason is None
        )
        if obs_id in current_set:
            continue
        reason = src_reason
        if reason is None:
            try:
                reason = admissibility_reason(
                    entry.observation, patient_id=run.patient_id, as_of_utc=as_of_clock
                )
            except MonitoringInputError:
                reason = "malformed_history"
        if reason is not None:
            l1_list.append(PersistedEvidenceExclusionV1(obs_id, reason))
        else:
            eligible_history_ids_list.append(obs_id)
            eligible_history_snapshots.append(entry.observation)

    l1_exclusions = tuple(sorted(l1_list))
    eligible_history_ids = tuple(eligible_history_ids_list)
    l1_by_obs = {item.observation_id: item.reason_code for item in l1_exclusions}

    for check_item in l0_checks:
        if check_item.observation_id in current_set:
            raise rb3._deny(RB3DenialReason.STORED_LINEAGE_EVIDENCE_INCONSISTENT.value)
        if l1_by_obs.get(check_item.observation_id) not in rb3._L0_COVERING_L1_REASONS:
            raise rb3._deny(RB3DenialReason.STORED_LINEAGE_EVIDENCE_INCONSISTENT.value)

    cached_f2 = tuple(
        sorted(
            PersistedEvidenceExclusionV1(e.observation_id, e.reason_code)
            for e in evidence.history_exclusions
        )
    )
    cached_rb1 = tuple(
        sorted(
            PersistedEvidenceExclusionV1(e.observation_id, e.reason_code)
            for e in preview.history_exclusions
        )
    )
    if l1_exclusions != cached_f2 or l1_exclusions != cached_rb1:
        raise rb3._deny(RB3DenialReason.HISTORICAL_EXCLUSION_EVIDENCE_CHANGED.value)
    if set(l1_by_obs).intersection(current_set):
        raise rb3._deny(RB3DenialReason.SELECTED_CURRENT_EVIDENCE_EXCLUDED.value)

    projected_by_id = {obs.observation_id: obs for obs in evidence.selected_observations}
    if len(projected_by_id) != len(observation_ids) or set(projected_by_id) != current_set:
        raise rb3._deny("Selected observation projection mismatch.")

    selected_snapshots: list[ObservationSnapshot] = []
    for manifest_obs in selected_obs_manifest:
        obs_id = manifest_obs.observation_id
        entry = provenance_by_obs.get(obs_id)
        obs_row = obs_rows_by_id.get(obs_id)
        projected = projected_by_id.get(obs_id)
        if entry is None or obs_row is None or projected is None:
            raise rb3._deny("Selected current observation missing from stored scope.")
        if (
            rb3._l1_source_reason(db, entry=entry, patient_id=run.patient_id, doc_set=doc_set)
            is not None
        ):
            raise rb3._deny("Selected observation has invalid recorded provenance.")
        if (
            manifest_obs.trust_level != obs_row.trust_level
            or manifest_obs.source_fact_id != entry.source_fact_id
            or manifest_obs.observation_created_at != entry.created_at
            or obs_row.created_at != entry.created_at
        ):
            raise rb3._deny("Selected observation manifest changed.")
        try:
            obs_value = Decimal(str(obs_row.value))
            obs_measured = parse_utc(obs_row.measured_at)
            obs_measured_str = format_utc(obs_measured)
        except (InvalidOperation, TypeError, ValueError, AttributeError):
            raise rb3._deny("Selected current observation is malformed.") from None
        if (
            obs_row.patient_id != run.patient_id
            or obs_row.patient_id != projected.patient_id
            or obs_row.measure_type != projected.measure_type
            or obs_row.unit != projected.unit
            or obs_value != projected.value
            or obs_measured_str != projected.measured_at
            or obs_row.trust_level != projected.trust_level
            or entry.source != projected.source
            or obs_row.source != projected.source
            or entry.source_fact_id != projected.source_fact_id
            or entry.source_document_id != projected.source_document_id
        ):
            raise rb3._deny("Selected observation stored values changed.")
        try:
            why = admissibility_reason(
                entry.observation, patient_id=run.patient_id, as_of_utc=as_of_clock
            )
        except MonitoringInputError:
            raise rb3._deny("Selected current observation is malformed.") from None
        if why is not None:
            raise rb3._deny("Selected current observation is inadmissible.")
        selected_snapshots.append(entry.observation)

    for snap in (*selected_snapshots, *eligible_history_snapshots):
        try:
            stamp = parse_utc(cast(str, snap.measured_at))
        except (TypeError, ValueError, AttributeError):
            raise rb3._deny("Malformed measurement timestamp in supported domain.") from None
        if stamp < rb3.SUPPORTED_MIN_MEASURED_AT:
            raise rb3._deny(RB3DenialReason.MEASUREMENT_TIMESTAMP_OUT_OF_SUPPORTED_RANGE.value)

    comparisons_90d: tuple[ExplicitCurrentComparison, ...]
    if not selected_snapshots:
        if (
            preview.no_current_reason != "no_current_selected"
            or preview.policy_comparisons != ()
            or evidence.comparisons != ()
            or evidence.no_current_reason != "no_current_selected"
        ):
            raise rb3._deny("Zero-selection preview/F2 semantics mismatch.")
        comparisons_90d = ()
    else:
        if preview.no_current_reason is not None or evidence.no_current_reason is not None:
            raise rb3._deny("Non-empty selection unexpected no_current_reason.")
        try:
            compared = compare_explicit_current_with_history(
                current=tuple(selected_snapshots),
                history=tuple(eligible_history_snapshots),
                patient_id=run.patient_id,
                as_of_utc=as_of_clock,
                baseline_lookback_days=90,
            )
        except MonitoringInputError:
            raise rb3._deny("90-day comparison input is invalid.") from None
        except OverflowError:
            raise rb3._deny(
                RB3DenialReason.MEASUREMENT_TIMESTAMP_OUT_OF_SUPPORTED_RANGE.value
            ) from None
        if compared.excluded_history or len(compared.comparisons) != len(selected_snapshots):
            raise rb3._deny("90-day comparison produced unexpected exclusions or mismatch.")
        if len(compared.comparisons) != len(preview.policy_comparisons):
            raise rb3._deny("90-day comparison count differs from preview.")
        for comp_item, prev_item in zip(
            compared.comparisons,
            preview.policy_comparisons,
            strict=True,
        ):
            mapped_reason = (
                "no_baseline" if comp_item.incomparable_reason == "missing_baseline" else None
            )
            if (
                comp_item.current_observation_id != prev_item.current_observation_id
                or comp_item.baseline_observation_id != prev_item.baseline_observation_id
                or comp_item.measure_type != prev_item.measure_type
                or comp_item.unit != prev_item.unit
                or comp_item.comparable != prev_item.comparable
                or comp_item.delta != prev_item.delta
                or mapped_reason != prev_item.incomparable_reason
                or comp_item.trust_basis != prev_item.trust_basis
            ):
                raise rb3._deny("90-day comparison differs from Phase-1 preview.")
        comparisons_90d = compared.comparisons

    policy_candidate = rb3._validated_pinned_policy()
    if (
        policy_candidate.policy_version != preview.policy_version
        or preview.policy_reference_sha256 != rb3.RB3_PINNED_POLICY_SHA256
    ):
        raise rb3._deny("Pinned policy differs from Phase-1 preview.")

    active_statuses_list: list[str] = []
    for doc_id in document_ids:
        doc_facts = [f for f in all_facts if f.document_id == doc_id]
        verified_corrections = {
            f.corrected_from_fact_id
            for f in doc_facts
            if f.corrected_from_fact_id and f.verification_status == "verified"
        }
        active_facts = [f for f in doc_facts if f.id not in verified_corrections]
        active_statuses_list.extend(f.verification_status for f in active_facts)
    active_statuses = tuple(active_statuses_list)

    def _to_offline_observation(obs_id: str) -> OfflineObservation:
        entry = provenance_by_obs[obs_id]
        obs_row = obs_rows_by_id[obs_id]
        proved = proved_by_obs[obs_id]
        return OfflineObservation(
            id=obs_row.id,
            patient_id=obs_row.patient_id,
            measure_type=obs_row.measure_type,
            value=Decimal(str(obs_row.value)),
            unit=obs_row.unit,
            measured_at=obs_row.measured_at,
            validation=obs_row.validation,
            trust_level=obs_row.trust_level,
            created_at=obs_row.created_at,
            source=obs_row.source,
            source_document_id=getattr(entry, "source_document_id", None),
            source_fact_id=getattr(entry, "source_fact_id", None),
            source_fact_verification_status=getattr(entry, "source_fact_verification_status", None),
            # Transport marker required by the frozen RB2 evaluator after real
            # RB3 stored-lineage proof above; never an independent attestation.
            lineage_status="fixture_asserted" if proved else "unavailable",
        )

    rb2_policy = OfflineRulePolicy(
        policy_version=policy_candidate.policy_version,
        demo_only=True,
        demo_as_of_utc=policy_candidate.demo_as_of_utc,
        baseline_lookback_days=policy_candidate.baseline_lookback_days,
        stale_measurement_days=policy_candidate.stale_measurement_days,
        demo_delta_systolic_mmHg=policy_candidate.demo_delta_systolic_mmHg,
        demo_delta_diastolic_mmHg=policy_candidate.demo_delta_diastolic_mmHg,
        demo_delta_heart_rate_bpm=policy_candidate.demo_delta_heart_rate_bpm,
        demo_delta_glucose_mgdl=policy_candidate.demo_delta_glucose_mgdl,
        ocr_confidence_floor=policy_candidate.ocr_confidence_floor,
        conflict_tolerance=policy_candidate.conflict_tolerance,
        max_items_per_type=policy_candidate.max_items_per_type,
        enabled_verification_issues=policy_candidate.enabled_verification_issues,
        enabled_rules=policy_candidate.enabled_rules,
        notice=policy_candidate.notice,
    )
    rule_input = OfflineRuleInput(
        patient_id=run.patient_id,
        selected_current=tuple(_to_offline_observation(oid) for oid in observation_ids),
        history=tuple(_to_offline_observation(oid) for oid in eligible_history_ids),
        as_of_utc=as_of_clock,
        policy=rb2_policy,
        active_fact_verification_statuses=active_statuses,
    )

    input_identity_sha256 = rb3._compute_input_identity(
        run=run,
        patient=patient,
        stored_gate=stored_gate,
        receipt_gate_version=receipt_gate.gate_version,
        receipt_gate_fingerprint=receipt_gate.input_fingerprint_sha256,
        receipt_gate_decision=receipt_gate.decision,
        receipt_gate_blocking_count=receipt_gate.blocking_fact_count,
        receipt_gate_vi002_ids=receipt_gate.historical_excluded_vi002_ids,
        bridge_fingerprint=evidence.bridge_input_fingerprint_sha256,
        rb1_contract_version=preview.contract_version,
        policy=policy_candidate,
        clock=as_of_clock,
        selected_docs_manifest=selected_docs_manifest,
        selected_obs_manifest=selected_obs_manifest,
        omissions_manifest=omissions_manifest,
        docs_by_id=docs_by_id,
        file_hashes=file_hashes,
        obs_rows_by_id=obs_rows_by_id,
        selected_current_ids=observation_ids,
        eligible_history_ids=eligible_history_ids,
        l1_exclusions=l1_exclusions,
        l0_checks=l0_checks,
        proved_by_obs=proved_by_obs,
        provenance_by_obs=provenance_by_obs,
        all_facts=all_facts,
        all_decisions=all_decisions,
        active_statuses=active_statuses,
        comparisons_90d=comparisons_90d,
        rule_input=rule_input,
    )

    # Frozen deterministic evaluator (unchanged). DR-006 is enabled in the
    # evaluator solely so the conservative whole-invocation gate below sees it.
    try:
        rule_result = evaluate_p4_rb2_offline_fixture(rule_input)
    except OfflineRuleError as err:
        if err.code == "E_SCOPE_VIOLATION":
            raise ApiError(403, ErrorCode.SCOPE_VIOLATION, f"{err.code}: {err}") from None
        raise rb3._deny(f"{err.code}: {err}") from None

    if (
        rule_result.policy_version != rb3.RB3_POLICY_VERSION
        or rule_result.demo_only is not True
        or rule_result.offline_candidate_rules_evaluated is not True
        or rule_result.runtime_evaluable is not False
        or rule_result.rules_executed is not False
        or rule_result.review_items_persisted is not False
        or rule_result.policy_status != "unapproved"
    ):
        raise rb3._deny("Evaluator result honesty literals drifted.")

    common: dict[str, object] = {
        "policy": policy_view,
        "gate_evaluation_id": preview.gate_evaluation_id,
        "gate_input_fingerprint_sha256": preview.gate_input_fingerprint_sha256,
        "bridge_input_fingerprint_sha256": evidence.bridge_input_fingerprint_sha256,
        "input_identity_sha256": input_identity_sha256,
        "selected_observation_count": len(observation_ids),
        "eligible_history_observation_count": len(eligible_history_ids),
        "scoped_observation_count": len(obs_rows),
        "active_fact_count": len(active_statuses),
    }

    # T12: conservative DR-006 whole-invocation denial — zero items emitted.
    if any(flag.rule_id == "DR-006" for flag in rule_result.flags):
        return DemoReviewResultView(
            execution_status="denied",
            denial_reason=RB3DenialReason.DR006_PERSISTENCE_NOT_AUTHORIZED.value,
            items=[],
            counts_by_rule={},
            **common,  # type: ignore[arg-type]
        )

    l2_exclusions = tuple(
        PersistedEvidenceExclusionV1(item.observation_id, item.reason)
        for item in rule_result.excluded
    )
    l3_merged = tuple(sorted(set(l1_exclusions) | set(l2_exclusions)))
    if len(l3_merged) > rb3.MAX_EXCLUSIONS:
        raise rb3._deny("Exclusion count exceeds bounded design maximum.")

    allowed_obs_ids = current_set | set(eligible_history_ids)
    if len(rule_result.flags) > rb3.MAX_PERSISTED_ITEMS:
        raise rb3._deny("Evaluator item count exceeds bounded design maximum.")

    prepared_items: list[
        tuple[
            int,
            str,
            str,
            str,
            str,
            str,
            str,
            str,
            str,
            str,
            int,
            list[tuple[str, str | None, str | None, int | None, int | None, int | None]],
        ]
    ] = []
    view_items: list[DemoReviewItemView] = []
    counts_by_rule = dict.fromkeys(DEMO_REVIEW_EVALUATED_RULES, 0)
    total_links = 0

    for display_order, flag in enumerate(rule_result.flags):
        if (
            flag.provenance_status != "fixture_asserted"
            or flag.policy_version != rb3.RB3_POLICY_VERSION
            or flag.demo_only is not True
            or not flag.evidence
            or len(flag.evidence) > 2
        ):
            raise rb3._deny("Evaluator flag metadata or evidence shape invalid.")
        if flag.rule_id == "DR-006":
            # Unreachable after T12; defensive whole-invocation guard.
            raise rb3._deny(RB3DenialReason.DR006_PERSISTENCE_NOT_AUTHORIZED.value)
        if flag.rule_id not in counts_by_rule:
            raise rb3._deny("Evaluator emitted an unauthorized rule identifier.")
        item_obs_ids: list[str] = []
        for ref in flag.evidence:
            if not isinstance(ref, str) or not ref.startswith("observation:"):
                raise rb3._deny("Evidence is not resolvable to stored sources.")
            ref_obs_id = ref.removeprefix("observation:")
            obs_row = obs_rows_by_id.get(ref_obs_id)
            if obs_row is None:
                obs_owner_patient_id = db.execute(
                    select(Observation.patient_id).where(Observation.id == ref_obs_id)
                ).scalar_one_or_none()
                if obs_owner_patient_id is not None and obs_owner_patient_id != run.patient_id:
                    raise ApiError(
                        403, ErrorCode.SCOPE_VIOLATION, "Evidence belongs to another patient."
                    )
                raise rb3._deny("Evidence is not resolvable to stored sources.")
            if obs_row.patient_id != run.patient_id:
                raise ApiError(
                    403, ErrorCode.SCOPE_VIOLATION, "Evidence belongs to another patient."
                )
            if ref_obs_id not in allowed_obs_ids:
                raise rb3._deny("Evidence is not resolvable to stored sources.")
            item_obs_ids.append(ref_obs_id)
        if len(set(item_obs_ids)) != len(item_obs_ids):
            raise rb3._deny("Duplicate observation reference within one flag.")
        sorted_obs_ids = sorted(item_obs_ids)
        stored_lineage_proved = 1 if all(proved_by_obs[oid] for oid in item_obs_ids) else 0
        links_for_item = [("observation", None, oid, None, None, None) for oid in sorted_obs_ids]
        total_links += len(links_for_item)
        prepared_items.append(
            (
                display_order,
                flag.rule_id,
                flag.reason_code,
                flag.workflow_hint,
                flag.trust_basis,
                flag.message,
                flag.policy_version,
                flag.dedupe_key,
                "open",
                flag.provenance_status,
                stored_lineage_proved,
                links_for_item,
            )
        )
        counts_by_rule[flag.rule_id] += 1
        view_items.append(
            DemoReviewItemView(
                display_order=display_order,
                rule_id=flag.rule_id,  # type: ignore[arg-type]
                reason_code=flag.reason_code,
                workflow_hint=flag.workflow_hint,  # type: ignore[arg-type]
                message=flag.message,
                trust_basis=flag.trust_basis,  # type: ignore[arg-type]
                evidence=list(flag.evidence),
                evidence_observation_ids=sorted_obs_ids,
                stored_lineage_proved=bool(stored_lineage_proved),
                policy_version=flag.policy_version,
                dedupe_key=flag.dedupe_key,
            )
        )
    if total_links > rb3.MAX_PERSISTED_LINKS:
        raise rb3._deny("Evidence link count exceeds bounded design maximum.")

    output_identity_sha256 = rb3._compute_output_identity(
        items_with_links=prepared_items, l2_exclusions=l2_exclusions
    )
    layered = LayeredEvidenceExclusionsV1(
        l0_lineage_checks=l0_checks,
        l1_exclusions=l1_exclusions,
        l2_exclusions=l2_exclusions,
        l3_merged=l3_merged,
    )
    exclusions = [
        *(
            DemoReviewExclusionView(
                layer="l0_lineage", observation_id=e.observation_id, reason_code=e.reason_code
            )
            for e in layered.l0_lineage_checks
        ),
        *(
            DemoReviewExclusionView(
                layer="l1_eligibility", observation_id=e.observation_id, reason_code=e.reason_code
            )
            for e in layered.l1_exclusions
        ),
        *(
            DemoReviewExclusionView(
                layer="l2_evaluator", observation_id=e.observation_id, reason_code=e.reason_code
            )
            for e in layered.l2_exclusions
        ),
    ]
    return DemoReviewResultView(
        execution_status="executed",
        output_identity_sha256=output_identity_sha256,
        items=view_items,
        counts_by_rule=counts_by_rule,
        exclusions=exclusions,
        **common,  # type: ignore[arg-type]
    )


__all__ = [
    "DEMO_REVIEW_ADAPTER_VERSION",
    "DEMO_REVIEW_AUTHORIZATION_REF",
    "evaluate_demo_readonly_review",
    "ratified_demo_review_policy_view",
]
