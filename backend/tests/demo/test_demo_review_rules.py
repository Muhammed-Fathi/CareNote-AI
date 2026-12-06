"""Genuine read-only DEMO_ONLY review evaluation over real run-scoped evidence.

Authority: ``OWNER-AUTHORIZE-FUNCTIONAL-V1-FINAL-INTEGRATION`` (PR #49 comment
``7456002511``). Exercises DR-001/003/005/008/009 through real P2/P3/F0/F1/F2/RB1
producers and the frozen RB2 evaluator, verifies DR-006 whole-invocation denial,
proves zero ``review_item``/``review_evaluation``/``evidence_link``/``audit_event``
writes, and checks backward/forward snapshot + owner-journey compatibility.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from demo_test_support import (
    DemoEnv,
    MutableClock,
    build_demo_env,
    login_headers,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.auth.dependencies import clear_limiter_cache, current_time
from app.core.clock import parse_utc
from app.core.config import reset_settings_cache
from app.core.paths import REPO_ROOT
from app.db.models import AuditEvent, EvidenceLink, Observation, ReviewEvaluation, ReviewItem
from app.db.session import create_db_engine, dispose_engines
from app.main import create_app
from app.schemas.observation import CheckInCreate
from app.services.checkins import create_check_in
from app.services.demo_review import evaluate_demo_readonly_review
from app.services.demo_setup import issue_principal
from app.services.demo_store import DemoRunSnapshotRow

SCRIPTS_PY = REPO_ROOT / "scripts" / "python"
if str(SCRIPTS_PY) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_PY))
from generate_p3_fixtures import build_pdf  # noqa: E402

BASE = "/api/v1/demo/workflow"
PINNED = parse_utc("2026-11-14T12:00:00Z")
ALL_FIVE = ("DR-001", "DR-003", "DR-005", "DR-008", "DR-009")


@pytest.fixture()
def review_env(tmp_path: Path) -> Iterator[DemoEnv]:
    env = build_demo_env(tmp_path / "env")
    try:
        yield env
    finally:
        dispose_engines(env.app_url)


def _bind_env(monkeypatch: pytest.MonkeyPatch, env: DemoEnv) -> None:
    monkeypatch.setenv("DATABASE_URL", env.app_url)
    monkeypatch.setenv("DEMO_WORKFLOW_DATABASE_URL", env.demo_url)
    monkeypatch.setenv("UPLOAD_DIR", str(env.upload_dir))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("TESSERACT_CMD", "")
    monkeypatch.setenv("PASSWORD_ITERATIONS", "1000")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    reset_settings_cache()
    clear_limiter_cache()


def _teardown_app(app: object, env: DemoEnv) -> None:
    app.dependency_overrides.clear()  # type: ignore[attr-defined]
    cache = getattr(app.state, "_demo_workflow_runtime", {})  # type: ignore[attr-defined]
    for service in cache.values():
        service.store.dispose()
    dispose_engines(env.app_url)
    clear_limiter_cache()
    reset_settings_cache()


@pytest.fixture()
def review_client(
    monkeypatch: pytest.MonkeyPatch, review_env: DemoEnv
) -> Iterator[tuple[TestClient, MutableClock]]:
    _bind_env(monkeypatch, review_env)
    clock = MutableClock()
    app = create_app()
    app.dependency_overrides[current_time] = clock
    from app.api.v1.demo.router import live_clock

    app.dependency_overrides[live_clock] = lambda: clock
    try:
        with TestClient(app) as client:
            yield client, clock
    finally:
        _teardown_app(app, review_env)


def _persistence_counts(app_url: str) -> dict[str, int]:
    engine = create_db_engine(app_url)
    try:
        with Session(engine) as db:
            return {
                model.__tablename__: int(db.scalar(select(func.count()).select_from(model)) or 0)
                for model in (ReviewItem, ReviewEvaluation, EvidenceLink)
            }
    finally:
        engine.dispose()


def _create_run(
    client: TestClient,
    env: DemoEnv,
    doc_h: dict[str, str],
    case: str,
    key: str,
    clock: MutableClock,
    *,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    target = env.cases[case]
    clock.tick(1)
    ready = client.get(f"{BASE}/patients/{target.patient_id}/readiness", headers=doc_h)
    assert ready.status_code == 200, ready.text
    payload: dict[str, object] = {
        "patient_id": target.patient_id,
        "document_ids": [target.document_id],
        "observation_ids": ready.json()["default_observation_ids"],
    }
    if extra:
        payload.update(extra)
    clock.tick(1)
    response = client.post(f"{BASE}/runs", headers={**doc_h, "Idempotency-Key": key}, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _add_checkin(
    env: DemoEnv,
    case: str,
    *,
    measure: str,
    value: float,
    unit: str,
    measured_at: str,
    tag: str,
) -> str:
    settings = env.settings()
    engine = create_db_engine(env.app_url)
    username = f"demo_patient_{case.lower()}"
    try:
        with Session(engine) as db:
            _, patient = issue_principal(
                db, settings, username=username, password=env.password, now=PINNED
            )
            obs, _created = create_check_in(
                db,
                principal=patient,
                payload=CheckInCreate(
                    measured_at=parse_utc(measured_at),
                    measure_type=measure,  # type: ignore[arg-type]
                    value=value,
                    unit=unit,
                    note=f"Synthetic test check-in {tag} (self-reported).",
                    client_request_id=f"review-test-{tag}",
                ),
                idempotency_key=str(uuid.uuid5(uuid.NAMESPACE_URL, f"review-test-{tag}")),
                now=PINNED,
                request_id=str(uuid.uuid4()),
            )
            db.commit()
            return obs.id
    finally:
        engine.dispose()


def _insert_stored_observation(
    env: DemoEnv,
    case: str,
    *,
    measure: str,
    value: float,
    unit: str,
    measured_at: str,
) -> str:
    engine = create_db_engine(env.app_url)
    try:
        with Session(engine) as db:
            row = Observation(
                patient_id=env.cases[case].patient_id,
                measure_type=measure,
                value=value,
                unit=unit,
                measured_at=measured_at,
                source="patient_checkin",
                validation="ok",
                trust_level="self_reported_validated",
                created_at="2026-11-14T12:00:00Z",
            )
            db.add(row)
            db.commit()
            return row.id
    finally:
        engine.dispose()


def _upload_and_verify_glucose_pdf(
    env: DemoEnv,
    *,
    case: str,
    report_date: str,
    value: int,
    filename: str,
    expect_promoted: bool = True,
) -> tuple[str, str]:
    """Upload + extract + doctor-verify a synthetic glucose PDF via real P3 services."""
    from app.api.v1.documents.read import read_file
    from app.db.models import Document, ExtractedFact
    from app.schemas.document import VerificationDecision
    from app.services.documents.intake import accept_upload, run_extraction
    from app.services.documents.verification import record_decision

    lines = [
        "SYNTHETIC DEMO DATA - NOT A REAL MEDICAL RECORD",
        (
            f"Demo Patient {case}            Ref: DEMO-{case}-001            "
            f"Report date: {report_date}"
        ),
        f"Test: Fasting glucose     Value: {value} mg/dL",
        "Reference range: 70 - 99 mg/dL",
    ]
    pdf = build_pdf([lines])
    settings = env.settings()
    engine = create_db_engine(env.app_url)
    try:
        with Session(engine) as db:
            _, patient = issue_principal(
                db,
                settings,
                username=f"demo_patient_{case.lower()}",
                password=env.password,
                now=PINNED,
            )
            assert patient.patient_id is not None
            outcome = accept_upload(
                db,
                patient_id=patient.patient_id,
                uploaded_by_user_id=patient.user_id,
                payload=pdf,
                original_filename=filename,
                declared_type="application/pdf",
                settings=settings,
                now=PINNED,
            )
            doc_id = outcome.document.id
            db.flush()
            run_extraction(db, document=outcome.document, settings=settings, now=PINNED)
            db.commit()

            _, doctor = issue_principal(
                db, settings, username="demo_doctor", password=env.password, now=PINNED
            )
            resp = read_file(doc_id, doctor, db, settings, PINNED, str(uuid.uuid4()), None)
            assert resp.status_code == 200
            db.commit()
            doc = db.get(Document, doc_id)
            assert doc is not None
            facts = list(
                db.execute(
                    select(ExtractedFact)
                    .where(ExtractedFact.document_id == doc_id)
                    .order_by(ExtractedFact.page_index, ExtractedFact.char_start, ExtractedFact.id)
                ).scalars()
            )
            for fact in facts:
                if fact.verification_status == "pending":
                    record_decision(
                        db,
                        document=doc,
                        fact=fact,
                        decision=VerificationDecision.VERIFIED,
                        doctor_user_id=doctor.user_id,
                        upload_dir=settings.upload_dir,
                        now=PINNED,
                    )
                    db.commit()
            value_fact = db.scalar(
                select(ExtractedFact).where(
                    ExtractedFact.document_id == doc_id,
                    ExtractedFact.field_name == "value",
                    ExtractedFact.verification_status == "verified",
                )
            )
            assert value_fact is not None
            # record_decision(VERIFIED) materialized the doctor_verified Observation.
            obs = db.scalar(select(Observation).where(Observation.source_fact_id == value_fact.id))
            if not expect_promoted:
                # P3 R03: VI-006 keeps fact decisions as data but refuses promotion.
                assert obs is None
                return doc_id, ""
            assert obs is not None
            return doc_id, obs.id
    finally:
        engine.dispose()


# -- status & primary owner journeys ----------------------------------------#


def test_status_exposes_ratified_demo_review_boundary(
    review_client: tuple[TestClient, MutableClock], review_env: DemoEnv
) -> None:
    client, _clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")
    body = client.get(f"{BASE}/status", headers=doc_h).json()
    # General runtime policy stays unapproved / unexecuted.
    assert body["policy_status"] == "unapproved"
    assert body["rules_executed"] is False
    review = body["demo_review"]
    assert review["scope"] == "demo_only_ratified_synthetic"
    assert review["general_runtime_policy_status"] == "unapproved"
    assert review["policy_version"] == "demo-policy-1.1.0"
    assert review["evaluated_rule_ids"] == list(ALL_FIVE)
    assert review["gated_prohibited_rule_ids"] == ["DR-006"]
    assert review["dr006_policy"] == "prohibited_denied"
    assert review["review_items_persisted"] is False
    assert "7456002511" in review["authorization_ref"]
    assert review["parameters"] == {
        "baseline_lookback_days": 90,
        "stale_measurement_days": 30,
        "demo_delta_systolic_mmHg": "10",
        "demo_delta_diastolic_mmHg": "8",
        "demo_delta_heart_rate_bpm": "15",
        "demo_delta_glucose_mgdl": "40",
        "ocr_confidence_floor": "0.7",
        "conflict_tolerance": "0",
        "max_items_per_type": 3,
        "demo_as_of_utc": "2026-11-14T12:00:00Z",
    }


def test_case_a_stable_review_approve_and_restart_recovery(
    monkeypatch: pytest.MonkeyPatch,
    review_client: tuple[TestClient, MutableClock],
    review_env: DemoEnv,
) -> None:
    client, clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")
    run = _create_run(client, review_env, doc_h, "A", str(uuid.uuid4()), clock)
    run_id = run["run_id"]

    assert run["status"] == "awaiting_decision"
    assert run["policy_status"] == "unapproved"
    assert run["rules_executed"] is False
    assert run["review_flags"] == []
    review = run["demo_review"]
    assert review["execution_status"] == "executed"
    assert review["general_runtime_rules_executed"] is False
    assert review["review_items_persisted"] is False
    assert review["items"] == []
    assert review["counts_by_rule"] == dict.fromkeys(ALL_FIVE, 0)
    assert review["selected_observation_count"] == 3
    assert review["eligible_history_observation_count"] == 6
    assert review["scoped_observation_count"] == 9
    assert (
        review["selected_observation_count"] + review["eligible_history_observation_count"]
        == review["scoped_observation_count"]
    )
    assert review["active_fact_count"] == 5
    assert len(review["input_identity_sha256"]) == 64
    assert len(review["output_identity_sha256"]) == 64
    assert uuid.UUID(review["gate_evaluation_id"])
    assert len(review["gate_input_fingerprint_sha256"]) == 64
    # UI-facing evidence.observations is capped; demo_review covers the full RB1 scope.
    assert len(run["evidence"]["observations"]) <= review["scoped_observation_count"]
    assert _persistence_counts(review_env.app_url) == {
        "review_item": 0,
        "review_evaluation": 0,
        "evidence_link": 0,
    }

    # Approve -> persisted in-app task; review payload survives Phase A + Phase B.
    clock.tick(1)
    decision_body = {
        "decision": "approve",
        "create_follow_up_task": True,
        "task_due_date": "2026-11-21",
    }
    approved = client.post(f"{BASE}/runs/{run_id}/decision", headers=doc_h, json=decision_body)
    assert approved.status_code == 200, approved.text
    completed = approved.json()
    assert completed["status"] == "completed"
    assert len(completed["tasks"]) == 1
    assert completed["demo_review"] == review

    # Duplicate approval is idempotent.
    clock.tick(1)
    again = client.post(f"{BASE}/runs/{run_id}/decision", headers=doc_h, json=decision_body)
    assert again.status_code == 200
    assert again.json()["replayed"] is True
    assert len(again.json()["tasks"]) == 1

    # Simulate process restart: fresh app, empty LangGraph MemorySaver, same DBs.
    _teardown_app(client.app, review_env)
    _bind_env(monkeypatch, review_env)
    app2 = create_app()
    app2.dependency_overrides[current_time] = clock
    from app.api.v1.demo.router import live_clock

    app2.dependency_overrides[live_clock] = lambda: clock
    try:
        with TestClient(app2) as restarted:
            doc_h2 = login_headers(restarted, review_env, "demo_doctor", clock)
            fetched = restarted.get(f"{BASE}/runs/{run_id}", headers=doc_h2)
            assert fetched.status_code == 200
            assert fetched.json()["demo_review"] == review
            assert len(fetched.json()["tasks"]) == 1
            pa_h = login_headers(restarted, review_env, "demo_patient_a", clock)
            task_id = fetched.json()["tasks"][0]["task_id"]
            clock.tick(1)
            done = restarted.post(f"{BASE}/tasks/{task_id}/complete", headers=pa_h, json={})
            assert done.status_code == 200, done.text
            pb_h = login_headers(restarted, review_env, "demo_patient_b", clock)
            clock.tick(1)
            assert (
                restarted.post(
                    f"{BASE}/tasks/{task_id}/complete", headers=pb_h, json={}
                ).status_code
                == 403
            )
    finally:
        _teardown_app(app2, review_env)


def test_case_b_dr005_comparison_review_reject_and_cold_decision_resume(
    monkeypatch: pytest.MonkeyPatch,
    review_client: tuple[TestClient, MutableClock],
    review_env: DemoEnv,
) -> None:
    client, clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")
    run = _create_run(client, review_env, doc_h, "B", str(uuid.uuid4()), clock)
    run_id = run["run_id"]

    review = run["demo_review"]
    assert run["status"] == "awaiting_decision"
    assert run["review_flags"] == []
    assert review["execution_status"] == "executed"
    assert review["counts_by_rule"] == {
        "DR-001": 0,
        "DR-003": 0,
        "DR-005": 1,
        "DR-008": 0,
        "DR-009": 0,
    }
    assert review["scoped_observation_count"] == 11
    assert review["selected_observation_count"] + review["eligible_history_observation_count"] == 11
    # Deterministic F2 comparisons are populated alongside the read-only review.
    comparisons = run["evidence"]["comparisons"]
    assert len(comparisons) >= 4
    assert len(run["evidence"]["observations"]) <= review["scoped_observation_count"]
    assert len(review["items"]) == 1
    item = review["items"][0]
    assert item["rule_id"] == "DR-005"
    assert item["reason_code"] == "change_exceeds_demo_parameter"
    assert item["workflow_hint"] == "change_to_review"
    assert item["trust_basis"] == "self_reported"
    assert item["stored_lineage_proved"] is False
    assert (
        item["message"]
        == "Systolic BP differs from the previous recorded value by 12 mmHg (self-reported)."
    )
    # Evidence identities are the real stored Oct 20 (146) and Nov 3 (158) SBP rows.
    engine = create_db_engine(review_env.app_url)
    try:
        with Session(engine) as db:
            rows = [db.get(Observation, oid) for oid in item["evidence_observation_ids"]]
            assert all(
                r is not None and r.patient_id == review_env.cases["B"].patient_id for r in rows
            )
            assert sorted(float(r.value) for r in rows if r is not None) == [146.0, 158.0]
    finally:
        engine.dispose()

    # List summary exposes review execution distinctly from legacy review_flags.
    listed = client.get(f"{BASE}/runs", headers=doc_h).json()["items"]
    summary = next(entry for entry in listed if entry["run_id"] == run_id)
    assert summary["demo_review_status"] == "executed"
    assert summary["demo_review_item_count"] == 1

    # Cold decision resume with a fresh app (empty MemorySaver): reject -> 0 tasks.
    _teardown_app(client.app, review_env)
    _bind_env(monkeypatch, review_env)
    app2 = create_app()
    app2.dependency_overrides[current_time] = clock
    from app.api.v1.demo.router import live_clock

    app2.dependency_overrides[live_clock] = lambda: clock
    try:
        with TestClient(app2) as restarted:
            doc_h2 = login_headers(restarted, review_env, "demo_doctor", clock)
            clock.tick(1)
            rejected = restarted.post(
                f"{BASE}/runs/{run_id}/decision",
                headers=doc_h2,
                json={"decision": "reject", "reason": "Synthetic rejection check."},
            )
            assert rejected.status_code == 200, rejected.text
            body = rejected.json()
            assert body["status"] == "completed"
            assert body["tasks"] == []
            assert body["final_summary"] is None
            assert body["demo_review"] == review
    finally:
        _teardown_app(app2, review_env)


def test_case_c_blocked_before_run_has_no_draft_task_or_review(
    review_client: tuple[TestClient, MutableClock], review_env: DemoEnv
) -> None:
    client, clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")
    target = review_env.cases["C"]
    ready = client.get(f"{BASE}/patients/{target.patient_id}/readiness", headers=doc_h).json()
    assert "active_fact_unverified" in ready["documents"][0]["blocking_reasons"]
    clock.tick(1)
    response = client.post(
        f"{BASE}/runs",
        headers={**doc_h, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "patient_id": target.patient_id,
            "document_ids": [target.document_id],
            "observation_ids": ready["default_observation_ids"],
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "E_UNVERIFIED_FACT"
    assert client.get(f"{BASE}/runs", headers=doc_h).json()["items"] == []
    assert client.get(f"{BASE}/tasks", headers=doc_h).json()["items"] == []


# -- parity, DR-006 denial, and every rule over real evidence ----------------#


def test_readonly_review_matches_accepted_rb3_receipt_without_writes(review_env: DemoEnv) -> None:
    from test_demo_workflow_api import _f0_state_for_case, _isolated_service

    from app.core.security import LoginRateLimiter
    from app.services.accounts import build_principal, login
    from app.services.p4_rb3_review_persistence import persist_run_review_items
    from app.services.p5_run_foundation import create_run_foundation
    from app.services.p5_run_gate import evaluate_run_verification_gate

    svc, live_doctor = _isolated_service(review_env)
    engine = svc.app_engine
    live_clock = parse_utc("2026-12-06T12:05:00Z")
    pid = review_env.cases["B"].patient_id
    doc_ids = (review_env.cases["B"].document_id,)
    try:
        with Session(engine) as db:
            obs_ids = tuple(
                db.execute(
                    select(Observation.id)
                    .where(Observation.patient_id == pid)
                    .order_by(Observation.measured_at.desc(), Observation.id)
                ).scalars()
            )[:6]

        # Run 1: our read-only adapter at live wall clock (zero writes, zero audit rows).
        run_ro, _ = _f0_state_for_case(review_env, live_doctor, "B", "ro-parity-b")
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            evaluate_run_verification_gate(
                db,
                principal=live_doctor,
                run_id=run_ro,
                validation_clock=live_clock,
                upload_root=str(review_env.upload_dir),
            )
        with Session(engine) as db:
            audits_before = int(db.scalar(select(func.count()).select_from(AuditEvent)) or 0)
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            ro = evaluate_demo_readonly_review(
                db,
                principal=live_doctor,
                run_id=run_ro,
                auth_clock=live_clock,
                upload_root=str(review_env.upload_dir),
            )
        with Session(engine) as db:
            audits_after = int(db.scalar(select(func.count()).select_from(AuditEvent)) or 0)
        assert audits_after == audits_before, "read-only evaluation must not write audit events"
        assert _persistence_counts(review_env.app_url) == {
            "review_item": 0,
            "review_evaluation": 0,
            "evidence_link": 0,
        }

        # Run 2 (twin): accepted RB3 durable persistence on identical stored selection.
        # RB3 enforces validation_clock == 2026-11-14T12:00:00Z, so use a session valid
        # at that pinned clock; demo_review additionally verified live-clock operation above.
        with Session(engine) as db:
            _raw, sess_row, user = login(
                db,
                username="demo_doctor",
                password=review_env.password,
                limiter=LoginRateLimiter(),
                now=PINNED,
                ttl_minutes=60,
                request_id="rb3-parity-login",
            )
            db.commit()
            pinned_doctor = build_principal(user, sess_row)
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            rec2 = create_run_foundation(
                db,
                principal=pinned_doctor,
                patient_id=pid,
                document_ids=doc_ids,
                observation_ids=obs_ids,
                omissions=(),
                client_request_id="rb3-twin-b",
                as_of_utc=PINNED,
                auth_clock=lambda: PINNED,
            )
            db.commit()
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            evaluate_run_verification_gate(
                db,
                principal=pinned_doctor,
                run_id=rec2.run_id,
                validation_clock=PINNED,
                upload_root=str(review_env.upload_dir),
            )
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            receipt = persist_run_review_items(
                db,
                principal=pinned_doctor,
                run_id=rec2.run_id,
                validation_clock=PINNED,
                upload_root=str(review_env.upload_dir),
            )
        with Session(engine) as db:
            rb3_items = list(
                db.execute(
                    select(ReviewItem)
                    .where(ReviewItem.workflow_run_id == rec2.run_id)
                    .order_by(ReviewItem.display_order)
                ).scalars()
            )
        assert receipt.review_items_persisted == len(ro.items) == 1
        assert receipt.output_identity_sha256 == ro.output_identity_sha256
        for persisted, view in zip(rb3_items, ro.items, strict=True):
            assert persisted.rule_id == view.rule_id
            assert persisted.reason_code == view.reason_code
            assert persisted.workflow_hint == view.workflow_hint
            assert persisted.trust_basis == view.trust_basis
            assert persisted.message == view.message
            assert persisted.dedupe_key == view.dedupe_key
            assert bool(persisted.stored_lineage_proved) == view.stored_lineage_proved
    finally:
        svc.store.dispose()
        engine.dispose()


def test_dr006_verified_source_conflict_denies_whole_invocation_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    review_client: tuple[TestClient, MutableClock],
    review_env: DemoEnv,
) -> None:
    from test_demo_workflow_api import _isolated_service

    from app.agents.demo_graph import build_initial_state
    from app.core.errors import ApiError
    from app.db.models import WorkflowRun
    from app.schemas.demo_workflow import DemoDecisionRequest, DemoReviewResultView
    from app.services.p5_run_foundation import create_run_foundation
    from app.services.p5_run_gate import evaluate_run_verification_gate

    client, clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")

    svc, principal = _isolated_service(review_env)
    engine = svc.app_engine
    live_clock = parse_utc("2026-12-06T12:05:00Z")
    try:
        doc1, obs1 = _upload_and_verify_glucose_pdf(
            review_env,
            case="B",
            report_date="2026-11-06",
            value=110,
            filename="report_b_glucose_src1.pdf",
        )
        doc2, obs2 = _upload_and_verify_glucose_pdf(
            review_env,
            case="B",
            report_date="2026-11-07",
            value=120,
            filename="report_b_glucose_src2.pdf",
        )
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            rec = create_run_foundation(
                db,
                principal=principal,
                patient_id=review_env.cases["B"].patient_id,
                document_ids=(review_env.cases["B"].document_id, doc1, doc2),
                observation_ids=tuple(sorted((obs1, obs2))),
                omissions=(),
                client_request_id="dr006-boundary-b",
                as_of_utc=PINNED,
                auth_clock=lambda: live_clock,
            )
            db.commit()
            run_id = rec.run_id
            run_row = db.get(WorkflowRun, run_id)
            assert run_row is not None
            initial = build_initial_state(db, run_row)
        # Persist genuine F1 proceed on the clean selection first.
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            gate = evaluate_run_verification_gate(
                db,
                principal=principal,
                run_id=run_id,
                validation_clock=live_clock,
                upload_root=str(review_env.upload_dir),
            )
            assert gate.decision == "proceed"

        # Layer 2 (in-memory evidence boundary, mirroring P4-RB3 test_rb3_66_99):
        # Upstream P3 R03 + F0/F1 VI-006 + post-F1 freshness checks prevent stored DR-006
        # from reaching RB2 end-to-end. Pin two stored-proved observations to the same
        # measurement timestamp in the evaluable DTO (DB stays untouched) and run the
        # REAL provenance + frozen RB2 + T12 denial path.
        from dataclasses import replace as dc_replace

        from app.services import demo_review as demo_review_mod
        from app.services.demo_review import ratified_demo_review_policy_view
        from app.services.p4_run_bound_preview import build_p4_run_bound_review_input_preview
        from app.services.p5_evidence_bridge import build_run_evaluable_review_evidence

        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            clean_evidence = build_run_evaluable_review_evidence(
                db,
                principal=principal,
                run_id=run_id,
                validation_clock=live_clock,
                upload_root=str(review_env.upload_dir),
            )
            db.rollback()
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            clean_preview = build_p4_run_bound_review_input_preview(
                db,
                principal=principal,
                run_id=run_id,
                validation_clock=live_clock,
                upload_root=str(review_env.upload_dir),
            )
            db.rollback()
        conflict_obs = tuple(
            dc_replace(obs, measured_at="2026-11-06T00:00:00Z")
            if obs.observation_id == obs2
            else obs
            for obs in clean_evidence.selected_observations
        )
        conflict_evidence = dc_replace(clean_evidence, selected_observations=conflict_obs)
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            db.connection()
            clean_gate = demo_review_mod.inspect_current_run_gate_locked(
                db,
                principal=principal,
                run_id=run_id,
                at=live_clock,
                upload_root=str(review_env.upload_dir),
            )
            db.rollback()
        with Session(engine) as db:
            o2 = db.get(Observation, obs2)
            assert o2 is not None
            o2.measured_at = "2026-11-06T00:00:00Z"
            db.commit()
        with monkeypatch.context() as mp:
            mp.setattr(
                "app.services.demo_review.inspect_current_run_gate_locked",
                lambda *args, **kwargs: clean_gate,
            )
            with Session(engine, autoflush=False, expire_on_commit=False) as db:
                denied = demo_review_mod._evaluate_in_read_transaction(
                    db,
                    principal=principal,
                    run_id=run_id,
                    auth_clock=live_clock,
                    as_of_clock=PINNED,
                    upload_root=str(review_env.upload_dir),
                    evidence=conflict_evidence,
                    preview=clean_preview,
                    policy_view=ratified_demo_review_policy_view(),
                )
        with Session(engine) as db:
            o2 = db.get(Observation, obs2)
            assert o2 is not None
            o2.measured_at = "2026-11-07T00:00:00Z"
            db.commit()
        assert denied.execution_status == "denied"
        assert denied.denial_reason == "dr006_persistence_not_authorized"
        assert denied.items == []
        assert denied.counts_by_rule == {}
        assert _persistence_counts(review_env.app_url) == {
            "review_item": 0,
            "review_evaluation": 0,
            "evidence_link": 0,
        }

        # Layer 3 (graph T12 boundary): inject the genuine DR-006 denial at _review_rules.
        def _denied_adapter(*args: object, **kwargs: object) -> DemoReviewResultView:
            return denied

        monkeypatch.setattr(
            "app.services.demo_review.evaluate_demo_readonly_review", _denied_adapter
        )
        ctx = svc._context(principal=principal, now=live_clock, patient_alias="Demo Patient B")
        final = svc._execute_and_persist(initial, ctx)  # type: ignore[arg-type]
        assert final.status.value == "failed_terminal", [
            (e.code, e.node, e.message) for e in final.errors
        ]
        assert final.draft_summary is None
        assert final.approval is None
        assert final.created_task_ids == []
        assert any("dr006_persistence_not_authorized" in e.message for e in final.errors)

        snap = svc.store.get_snapshot(run_id)
        assert snap is not None
        view = svc._run_view(snap, replayed=False)
        assert view.demo_review == denied
        assert view.draft is None
        assert view.tasks == []
        assert view.allowed_actions == []
        with Session(engine) as db:
            wf = db.get(WorkflowRun, run_id)
            assert wf is not None and wf.status == "failed_terminal"
        assert svc.store.list_tasks(allowed_patient_ids=[review_env.cases["B"].patient_id]) == []
        with pytest.raises(ApiError) as exc_info:
            svc.decide_run(
                principal=principal,
                run_id=run_id,
                payload=DemoDecisionRequest(decision="approve"),
                now=parse_utc("2026-12-06T12:06:00Z"),
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.code.value == "E_RUN_NOT_PAUSED"
        assert _persistence_counts(review_env.app_url) == {
            "review_item": 0,
            "review_evaluation": 0,
            "evidence_link": 0,
        }
    finally:
        svc.store.dispose()
        engine.dispose()

    # Layer 1 (genuine end-to-end upstream): P3 R03 refuses promotion of a contradicting
    # same-day verified PDF (VI-006), and F0 refuses to create a run with that document.
    doc_conflict, _ = _upload_and_verify_glucose_pdf(
        review_env,
        case="B",
        report_date="2026-11-02",
        value=112,
        filename="report_b_glucose_conflict.pdf",
        expect_promoted=False,
    )
    clock.tick(1)
    ready = client.get(
        f"{BASE}/patients/{review_env.cases['B'].patient_id}/readiness", headers=doc_h
    ).json()
    clock.tick(1)
    blocked = client.post(
        f"{BASE}/runs",
        headers={**doc_h, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "patient_id": review_env.cases["B"].patient_id,
            "document_ids": [review_env.cases["B"].document_id, doc_conflict],
            "observation_ids": ready["default_observation_ids"],
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "E_UNVERIFIED_FACT"


def test_dr001_90_day_window_and_dr003_full_history_vs_stale_measurement(
    review_client: tuple[TestClient, MutableClock], review_env: DemoEnv
) -> None:
    client, clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")

    # 1) Case B: add a >90-day-old SBP row (June 1) and select ONLY Oct 2 SBP (138).
    _add_checkin(
        review_env,
        "B",
        measure="systolic_bp",
        value=130.0,
        unit="mmHg",
        measured_at="2026-06-01T08:00:00Z",
        tag="b-old-sbp-june",
    )
    engine = create_db_engine(review_env.app_url)
    try:
        with Session(engine) as db:
            oct2_sbp = db.scalar(
                select(Observation.id).where(
                    Observation.patient_id == review_env.cases["B"].patient_id,
                    Observation.measure_type == "systolic_bp",
                    Observation.measured_at == "2026-10-02T08:10:00Z",
                )
            )
    finally:
        engine.dispose()
    assert oct2_sbp is not None
    run_b = _create_run(
        client,
        review_env,
        doc_h,
        "B",
        str(uuid.uuid4()),
        clock,
        extra={"observation_ids": [oct2_sbp]},
    )
    assert run_b["status"] == "awaiting_decision", run_b["errors"]
    rules_b = {item["rule_id"]: item for item in run_b["demo_review"]["items"]}
    # June 1 is >90 days before Oct 2 -> still no 90-day baseline (DR-001).
    assert set(rules_b) == {"DR-001"}
    assert rules_b["DR-001"]["reason_code"] == "missing_baseline"
    assert rules_b["DR-001"]["evidence_observation_ids"] == [oct2_sbp]
    # Selected row is 43 days old (>30), yet DR-003 does NOT fire because the
    # newest SBP in full stored history is Nov 3 (11 days) — not a UI-truncated check.
    assert "DR-003" not in rules_b

    # 2) Case A: upload + verify a Glucose report dated 2026-09-15 (60 days old).
    doc_a, obs_a = _upload_and_verify_glucose_pdf(
        review_env,
        case="A",
        report_date="2026-09-15",
        value=105,
        filename="report_a_stale_glucose.pdf",
    )
    run_a = _create_run(
        client,
        review_env,
        doc_h,
        "A",
        str(uuid.uuid4()),
        clock,
        extra={"document_ids": [doc_a], "observation_ids": [obs_a]},
    )
    assert run_a["status"] == "awaiting_decision", run_a["errors"]
    rules_a = {item["rule_id"]: item for item in run_a["demo_review"]["items"]}
    assert set(rules_a) == {"DR-001", "DR-003"}
    assert rules_a["DR-003"]["reason_code"] == "measurement_stale"
    assert rules_a["DR-003"]["message"] == ("The most recent Glucose was recorded 60 days ago.")
    assert rules_a["DR-003"]["trust_basis"] == "doctor_verified"
    assert rules_a["DR-003"]["stored_lineage_proved"] is True
    assert rules_a["DR-001"]["stored_lineage_proved"] is True
    assert _persistence_counts(review_env.app_url) == {
        "review_item": 0,
        "review_evaluation": 0,
        "evidence_link": 0,
    }


def test_dr008_duplicate_and_dr009_implausible_checkin_over_real_producers(
    review_client: tuple[TestClient, MutableClock], review_env: DemoEnv
) -> None:
    client, clock = review_client
    doc_h = login_headers(client, review_env, "demo_doctor")

    # DR-008: exact duplicate timestamp + value as Case B Nov 3 SBP (158 mmHg).
    # P2 create_check_in blocks exact duplicates at ingestion (E_DUPLICATE_MEASUREMENT),
    # so insert a legacy/imported duplicate stored row directly as P4-RB3 tests do.
    dup_id = _insert_stored_observation(
        review_env,
        "B",
        measure="systolic_bp",
        value=158.0,
        unit="mmHg",
        measured_at="2026-11-03T08:25:00Z",
    )
    run_b = _create_run(client, review_env, doc_h, "B", str(uuid.uuid4()), clock)
    assert run_b["status"] == "awaiting_decision", run_b["errors"]
    dr008 = [item for item in run_b["demo_review"]["items"] if item["rule_id"] == "DR-008"]
    assert len(dr008) == 1
    assert dr008[0]["reason_code"] == "duplicate_or_out_of_order"
    assert dup_id in dr008[0]["evidence_observation_ids"]
    assert len(dr008[0]["evidence_observation_ids"]) == 2
    assert dr008[0]["trust_basis"] == "self_reported"

    # DR-009: out-of-plausibility-band typo value (450 > 300) admitted as warning.
    typo_id = _add_checkin(
        review_env,
        "A",
        measure="systolic_bp",
        value=450.0,
        unit="mmHg",
        measured_at="2026-11-10T08:00:00Z",
        tag="a-typo-sbp-450",
    )
    run_a = _create_run(client, review_env, doc_h, "A", str(uuid.uuid4()), clock)
    assert run_a["status"] == "awaiting_decision", run_a["errors"]
    dr009 = [item for item in run_a["demo_review"]["items"] if item["rule_id"] == "DR-009"]
    assert len(dr009) == 1
    assert dr009[0]["reason_code"] == "implausible_value"
    assert dr009[0]["evidence_observation_ids"] == [typo_id]
    assert dr009[0]["message"].endswith("(self-reported).")
    assert _persistence_counts(review_env.app_url) == {
        "review_item": 0,
        "review_evaluation": 0,
        "evidence_link": 0,
    }


def test_ollama_timeout_falls_back_and_preserves_demo_review(
    monkeypatch: pytest.MonkeyPatch, review_env: DemoEnv
) -> None:
    from app.api.v1.demo.router import live_clock
    from app.llm.ollama import ModelTimeoutError, OllamaProvider

    # Baseline in deterministic mode.
    _bind_env(monkeypatch, review_env)
    clock = MutableClock()
    app_det = create_app()
    app_det.dependency_overrides[current_time] = clock
    app_det.dependency_overrides[live_clock] = lambda: clock
    try:
        with TestClient(app_det) as det:
            doc_h = login_headers(det, review_env, "demo_doctor")
            base_run = _create_run(det, review_env, doc_h, "B", str(uuid.uuid4()), clock)
    finally:
        _teardown_app(app_det, review_env)

    # Ollama configured, transport times out on both bounded attempts -> honest fallback.
    _bind_env(monkeypatch, review_env)
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
    reset_settings_cache()
    calls = 0

    def _timeout(self: OllamaProvider, *args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        raise ModelTimeoutError("Simulated local Ollama timeout (no real model call).")

    monkeypatch.setattr(OllamaProvider, "_call", _timeout)
    app_to = create_app()
    app_to.dependency_overrides[current_time] = clock
    app_to.dependency_overrides[live_clock] = lambda: clock
    try:
        with TestClient(app_to) as to_client:
            doc_h2 = login_headers(to_client, review_env, "demo_doctor")
            run = _create_run(to_client, review_env, doc_h2, "B", str(uuid.uuid4()), clock)
            assert run["status"] == "awaiting_decision"
            draft = run["draft"]
            assert draft["provider"] == "deterministic_fallback"
            assert draft["execution_status"] == "model_timeout"
            assert draft["banner"] is not None
            assert calls == 2, "bounded single retry on timeout"
            # Read-only review output is identical across drafting provider modes
            # (identity hashes are run-bound by design, so check per-run stability).
            for key in (
                "execution_status",
                "counts_by_rule",
                "items",
                "scoped_observation_count",
                "eligible_history_observation_count",
                "exclusions",
            ):
                assert run["demo_review"][key] == base_run["demo_review"][key]
            reread = to_client.get(f"{BASE}/runs/{run['run_id']}", headers=doc_h2).json()
            assert reread["demo_review"] == run["demo_review"]
            for hash_key in ("input_identity_sha256", "output_identity_sha256"):
                assert len(run["demo_review"][hash_key]) == 64
    finally:
        _teardown_app(app_to, review_env)


def test_f1_halt_marks_review_not_executed_and_legacy_snapshots_default_honestly(
    review_client: tuple[TestClient, MutableClock], review_env: DemoEnv
) -> None:
    from test_demo_workflow_api import _f0_state_for_case, _isolated_service

    from app.agents.demo_graph import build_initial_state
    from app.core.enums import FactField, FactVerificationStatus
    from app.db.models import ExtractedFact, WorkflowRun
    from app.services.demo_workflow import DEMO_EVALUATION_AS_OF_UTC

    _client, _clock = review_client
    svc, principal = _isolated_service(review_env)
    engine = svc.app_engine
    try:
        run_id, _state = _f0_state_for_case(review_env, principal, "A", "halt-review-a")
        # Insert a real pending fact after F0 so genuine F1 halts.
        with Session(engine) as db:
            db.add(
                ExtractedFact(
                    document_id=review_env.cases["A"].document_id,
                    patient_id=review_env.cases["A"].patient_id,
                    field_name=FactField.REFERENCE_TEXT.value,
                    raw_text="12.0-15.5 g/dL",
                    normalized_value="12.0-15.5 g/dL",
                    page_index=0,
                    char_start=0,
                    char_end=13,
                    extractor="pypdf",
                    verification_status=FactVerificationStatus.PENDING.value,
                    created_at="2026-11-14T12:01:00Z",
                )
            )
            db.commit()
        with Session(engine) as db:
            run_row = db.get(WorkflowRun, run_id)
            assert run_row is not None
            initial = build_initial_state(db, run_row)
        ctx = svc._context(
            principal=principal,
            now=parse_utc("2026-12-06T12:05:00Z"),
            patient_alias="Demo Patient A",
        )
        final = svc._execute_and_persist(initial, ctx)  # type: ignore[arg-type]
        assert final.status.value == "needs_verification"
        snap = svc.store.get_snapshot(run_id)
        assert snap is not None
        view = svc._run_view(snap, replayed=False)
        assert view.demo_review.execution_status == "not_executed"
        assert view.demo_review.not_executed_reason == "fact_verification_gate_not_proceed"
        assert view.demo_review.items == []
        assert view.demo_review.counts_by_rule == {}
        assert view.demo_review.policy is None

        # Legacy pre-feature snapshot (no "demo_review" key in draft_extras_json)
        # stays readable and reports not_executed honestly, never fabricated execution.
        with Session(svc.store.engine) as demo_db:
            row = demo_db.get(DemoRunSnapshotRow, run_id)
            assert row is not None
            row.draft_extras_json = json.dumps(
                {"banner": None, "dropped_claim_count": 0}, separators=(",", ":")
            )
            demo_db.commit()
        legacy = svc.store.get_snapshot(run_id)
        assert legacy is not None and legacy.demo_review is None
        legacy_view = svc._run_view(legacy, replayed=False)
        assert legacy_view.demo_review.execution_status == "not_executed"
        assert (
            legacy_view.demo_review.not_executed_reason == "snapshot_precedes_demo_review_feature"
        )
        assert view.as_of_utc == DEMO_EVALUATION_AS_OF_UTC
    finally:
        svc.store.dispose()
        engine.dispose()
