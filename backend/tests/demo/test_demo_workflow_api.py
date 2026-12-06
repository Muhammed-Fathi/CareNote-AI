"""End-to-end HTTP + real LangGraph tests for ``/api/v1/demo/workflow/*``.

Runs against real Alembic migrations, real P2/P3 seed + setup, real F0/F1/F2
producers and the real in-process LangGraph checkpointer. Completely offline:
``OLLAMA_MODEL`` is unset so ``auto`` uses the deterministic grounded fallback.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from demo_test_support import (
    DemoEnv,
    MutableClock,
    build_demo_env,
    login_headers,
    observation_count,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.demo_graph import DemoGraphRunner, build_initial_state
from app.agents.state import RunStatus
from app.core.clock import parse_utc
from app.core.config import reset_settings_cache
from app.core.enums import FactField, FactVerificationStatus, VerificationDecision
from app.core.policies import Principal
from app.db.models import Document, ExtractedFact, WorkflowRun
from app.db.session import create_db_engine, dispose_engines
from app.llm.contracts import DraftRequest
from app.main import create_app
from app.services.demo_setup import prepare_demo_cases
from app.services.demo_store import DEMO_TASK_NAMESPACE, DemoStore
from app.services.demo_workflow import DemoWorkflowService
from app.services.documents import storage
from app.services.documents.verification import record_decision
from app.services.p5_run_foundation import create_run_foundation

BASE = "/api/v1/demo/workflow"
TOKEN_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
NOTICE = "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"


def _service(client: TestClient, env: DemoEnv) -> DemoWorkflowService:
    cache = getattr(client.app.state, "_demo_workflow_runtime", {})
    service = cache.get((env.app_url, env.demo_url))
    assert service is not None, "call an authenticated demo route first to bind the service"
    return service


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
    clock.tick(1)  # forces a real last_used_at UPDATE before F0 BEGIN IMMEDIATE
    response = client.post(f"{BASE}/runs", headers={**doc_h, "Idempotency-Key": key}, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# -- conditional mounting & auth --------------------------------------------#


@pytest.mark.parametrize(
    "overrides",
    [
        {"DEMO_WORKFLOW_ENABLED": "false"},
        {"DEMO_MODE": "false"},
        {"APP_ENV": "ci"},
    ],
)
def test_routes_are_absent_unless_demo_workflow_is_active(
    monkeypatch: pytest.MonkeyPatch, demo_env: DemoEnv, overrides: dict[str, str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", demo_env.app_url)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_WORKFLOW_ENABLED", "true")
    for key, value in overrides.items():
        monkeypatch.setenv(key, value)
    reset_settings_cache()
    try:
        app = create_app()
        spec = app.openapi()
        assert not any(path.startswith(BASE) for path in spec["paths"])
        assert len(spec["paths"]) == 17
        assert len(spec["components"]["schemas"]) == 43
        with TestClient(app) as client:
            doc_h = login_headers(client, demo_env, "demo_doctor")
            assert client.get(f"{BASE}/status", headers=doc_h).status_code == 404

        # Even if a caller force-mounts the router, the dependency refuses 404.
        from app.api.v1.demo_workflow import router as demo_router

        forced = create_app()
        forced.include_router(demo_router, prefix="/api/v1")
        with TestClient(forced) as client:
            doc_h = login_headers(client, demo_env, "demo_doctor")
            refused = client.get(f"{BASE}/status", headers=doc_h)
            assert refused.status_code == 404
            assert refused.json()["code"] == "E_NOT_FOUND"
    finally:
        dispose_engines(demo_env.app_url)
        reset_settings_cache()


def test_demo_openapi_and_status_envelope(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    paths = [p for p in client.app.openapi()["paths"] if p.startswith(BASE)]
    assert len(paths) == 10

    unauth = client.get(f"{BASE}/status")
    assert unauth.status_code == 401
    assert unauth.json()["code"] == "E_UNAUTHENTICATED"
    assert unauth.headers.get("www-authenticate") == "Bearer"

    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    res = client.get(f"{BASE}/status", headers=doc_h)
    assert res.status_code == 200
    body = res.json()
    assert body["demo_only"] is True
    assert body["disclaimer"] == NOTICE
    assert body["policy_status"] == "unapproved"
    assert body["rules_executed"] is False
    assert body["document_free_supported"] is False
    assert body["as_of_utc"] == "2026-11-14T12:00:00Z"
    assert body["drafting"]["active_mode"] == "deterministic_fallback"
    assert body["drafting"]["configured_model"] is None
    assert {c["case_id"]: c["seeded"] for c in body["cases"]} == {
        "A_stable": True,
        "B_changed": True,
        "C_ambiguous_ocr": True,
    }

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["ollama"] == "not_configured"


# -- RBAC, scope & preflight -------------------------------------------------#


def test_role_and_patient_scope_guards(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    pa_h = login_headers(client, demo_env, "demo_patient_a", clock)
    un_h = login_headers(client, demo_env, "demo_doctor_unassigned", clock)
    adm_h = login_headers(client, demo_env, "demo_admin", clock)
    case_a = demo_env.cases["A"]
    case_b = demo_env.cases["B"]

    assert client.get(f"{BASE}/runs", headers=pa_h).status_code == 403
    assert client.get(f"{BASE}/runs", headers=adm_h).status_code == 403
    assert (
        client.post(
            f"{BASE}/runs",
            headers=pa_h,
            json={"patient_id": case_a.patient_id, "document_ids": [case_a.document_id]},
        ).status_code
        == 403
    )
    other_docs = client.get(f"{BASE}/documents?patient_id={case_b.patient_id}", headers=pa_h)
    assert other_docs.status_code == 403
    assert other_docs.json()["code"] == "E_SCOPE_VIOLATION"

    own_docs = client.get(f"{BASE}/documents", headers=pa_h)
    assert own_docs.status_code == 200
    assert own_docs.json()["patient_id"] == case_a.patient_id
    assert [d["id"] for d in own_docs.json()["items"]] == [case_a.document_id]

    unassigned = client.get(f"{BASE}/patients/{case_a.patient_id}/readiness", headers=un_h)
    assert unassigned.status_code == 403
    assert unassigned.json()["code"] == "E_SCOPE_VIOLATION"

    missing_filter = client.get(f"{BASE}/documents", headers=doc_h)
    assert missing_filter.status_code == 400


def test_case_c_readiness_blocks_run_before_f0(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    case_c = demo_env.cases["C"]

    ready = client.get(f"{BASE}/patients/{case_c.patient_id}/readiness", headers=doc_h)
    assert ready.status_code == 200
    docs = ready.json()["documents"]
    assert len(docs) == 1
    assert docs[0]["selectable"] is False
    assert docs[0]["verified_fact_count"] == 0
    assert "active_fact_unverified" in docs[0]["blocking_reasons"]
    assert "document_not_verified" in docs[0]["blocking_reasons"]
    assert docs[0]["active_fact_count"] >= 4

    clock.tick(1)
    blocked = client.post(
        f"{BASE}/runs",
        headers={**doc_h, "Idempotency-Key": "case-c-blocked"},
        json={"patient_id": case_c.patient_id, "document_ids": [case_c.document_id]},
    )
    assert blocked.status_code == 409
    body = blocked.json()
    assert body["code"] == "E_UNVERIFIED_FACT"
    assert body["details"][0]["document_id"] == case_c.document_id

    engine = create_db_engine(demo_env.app_url)
    try:
        with Session(engine) as db:
            runs_for_c = db.scalar(
                select(func.count())
                .select_from(WorkflowRun)
                .where(WorkflowRun.patient_id == case_c.patient_id)
            )
            assert runs_for_c == 0
    finally:
        engine.dispose()


# -- request validation ------------------------------------------------------#


def test_run_request_validation_rejects_bad_keys_duplicates_and_document_free(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    case_a = demo_env.cases["A"]
    valid_doc = case_a.document_id

    bad_key = client.post(
        f"{BASE}/runs",
        headers={**doc_h, "Idempotency-Key": "has spaces"},
        json={"patient_id": case_a.patient_id, "document_ids": [valid_doc]},
    )
    assert bad_key.status_code == 400

    no_docs = client.post(
        f"{BASE}/runs", headers=doc_h, json={"patient_id": case_a.patient_id, "document_ids": []}
    )
    assert no_docs.status_code == 400

    dup_docs = client.post(
        f"{BASE}/runs",
        headers=doc_h,
        json={"patient_id": case_a.patient_id, "document_ids": [valid_doc, valid_doc]},
    )
    assert dup_docs.status_code == 400

    overlap_omission = client.post(
        f"{BASE}/runs",
        headers=doc_h,
        json={
            "patient_id": case_a.patient_id,
            "document_ids": [valid_doc],
            "omission_document_ids": [valid_doc],
        },
    )
    assert overlap_omission.status_code == 400

    too_many_obs = client.post(
        f"{BASE}/runs",
        headers=doc_h,
        json={
            "patient_id": case_a.patient_id,
            "document_ids": [valid_doc],
            "observation_ids": [str(uuid.uuid4()) for _ in range(7)],
        },
    )
    assert too_many_obs.status_code == 400


# -- real Case A & B execution ----------------------------------------------#


@pytest.mark.parametrize(
    ("case", "measure", "baseline", "current", "delta", "trust"),
    [
        ("A", "systolic_bp", "120", "121", "1", "self_reported"),
        ("A", "diastolic_bp", "79", "80", "1", "self_reported"),
        ("A", "heart_rate", "74", "73", "-1", "self_reported"),
        ("B", "systolic_bp", "146", "158", "12", "self_reported"),
        ("B", "glucose", "98", "104", "6", "mixed"),
    ],
)
def test_cases_a_and_b_execute_real_f1_f2_and_grounded_draft(
    demo_client: tuple[TestClient, MutableClock],
    demo_env: DemoEnv,
    case: str,
    measure: str,
    baseline: str,
    current: str,
    delta: str,
    trust: str,
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    pa_h = login_headers(client, demo_env, f"demo_patient_{case.lower()}", clock)
    key = f"verify-{case}-{measure}"

    view = _create_run(client, demo_env, doc_h, case, key, clock)
    assert view["status"] == "awaiting_decision"
    assert view["current_node"] == "clinician_approval"
    assert view["halt_reason"] is None
    assert view["demo_only"] is True and view["disclaimer"] == NOTICE
    assert view["policy_status"] == "unapproved"
    assert view["rules_executed"] is False
    assert view["review_flags"] == []
    assert view["allowed_actions"] == ["decision"]
    assert view["approval"] is None and view["final_summary"] is None and view["tasks"] == []
    assert view["gate"]["decision"] == "proceed"
    assert view["gate"]["blocking_fact_count"] == 0
    assert view["gate"]["gate_evaluation_id"] is not None
    assert view["draft"]["provider"] == "deterministic_fallback"
    assert view["draft"]["model"] is None
    assert view["draft"]["execution_status"] == "fallback_no_model"
    assert view["draft"]["banner"]

    comparisons = {c["measure_type"]: c for c in view["evidence"]["comparisons"]}
    comp = comparisons[measure]
    assert (comp["baseline_value"], comp["current_value"], comp["delta"]) == (
        baseline,
        current,
        delta,
    )
    assert comp["trust_basis"] == trust
    assert all(
        isinstance(c["delta"], str) and isinstance(c["current_value"], str)
        for c in comparisons.values()
    )

    # Every verified fact in the workflow view carries stored document-span provenance
    # (never empty evidence=[]), and document-grounded claims preserve span/excerpt refs.
    assert view["evidence"]["verified_facts"]
    for fact_item in view["evidence"]["verified_facts"]:
        assert fact_item["evidence"], f"expected document provenance on fact {fact_item['fact_id']}"
        doc_ref = fact_item["evidence"][0]
        assert doc_ref["kind"] == "document_span"
        assert doc_ref["document_id"] == demo_env.cases[case].document_id
        assert doc_ref["page_index"] is not None
        assert doc_ref["char_start"] is not None
        assert doc_ref["char_end"] is not None
        assert doc_ref["char_end"] > doc_ref["char_start"]
        assert doc_ref["raw_text"]

    doc_claim_refs = [
        ref
        for claim_item in view["draft"]["claims"]
        for ref in claim_item["evidence"]
        if ref["kind"] == "document_span"
    ]
    assert doc_claim_refs
    assert all(
        ref["document_id"] == demo_env.cases[case].document_id
        and ref["page_index"] is not None
        and ref["char_end"] > ref["char_start"]
        and ref["raw_text"]
        for ref in doc_claim_refs
    )

    # Every emitted claim re-passes the standalone deterministic grounding validator.
    snap = _service(client, demo_env).store.get_snapshot(view["run_id"])
    assert snap is not None
    typed = snap.state
    request = DraftRequest(
        patient_alias=f"Demo Patient {case}",
        as_of_utc=typed.identity.as_of_utc,
        verified_facts=typed.verified_facts,
        observations=typed.observations,
        comparisons=typed.comparisons,
        exclusions_count=len(typed.evidence_exclusions),
    )
    assert typed.draft_summary is not None
    from app.llm.fallback import DeterministicFallbackProvider

    # ``DeterministicFallbackProvider.draft`` runs ``validate_model_claims`` against
    # ``EvidenceCatalog.build(request)`` and raises if any claim drops or none survive.
    redrafted = DeterministicFallbackProvider().draft(
        request,
        draft_id=typed.draft_summary.draft_id,
        created_at=typed.draft_summary.created_at,
    )
    assert redrafted.dropped_claim_count == 0
    assert [c.text for c in redrafted.summary.claims] == [
        c.text for c in typed.draft_summary.claims
    ]
    assert len(redrafted.summary.claims) == len(view["draft"]["claims"])

    # Checkpoint ref mirrors S0 Token + LangGraph's UUIDv6 checkpoint id.
    assert snap.state.checkpoint is not None
    assert snap.state.checkpoint.thread_id == view["run_id"]
    assert TOKEN_RE.fullmatch(snap.state.checkpoint.checkpoint_id)

    # App DB mirrors paused status while preserving the immutable F0 row.
    engine = create_db_engine(demo_env.app_url)
    try:
        with Session(engine) as db:
            row = db.get(WorkflowRun, view["run_id"])
            assert row is not None
            assert row.status == "awaiting_decision"
            assert row.current_node == "clinician_approval"
            assert row.ended_at is None
    finally:
        engine.dispose()

    # Patients never see drafts or tasks before approval; revalidate is refused.
    assert client.get(f"{BASE}/follow-ups", headers=pa_h).json()["items"] == []
    assert client.get(f"{BASE}/runs/{view['run_id']}", headers=pa_h).status_code == 403
    not_paused = client.post(f"{BASE}/runs/{view['run_id']}/revalidate", headers=doc_h, json={})
    assert not_paused.status_code == 409
    assert not_paused.json()["code"] == "E_RUN_NOT_PAUSED"


def test_run_idempotency_replay_and_selection_conflict(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    case_a = demo_env.cases["A"]
    ready = client.get(f"{BASE}/patients/{case_a.patient_id}/readiness", headers=doc_h).json()
    obs = ready["default_observation_ids"]
    payload = {
        "patient_id": case_a.patient_id,
        "document_ids": [case_a.document_id],
        "observation_ids": obs,
    }
    headers = {**doc_h, "Idempotency-Key": "idem-run-1"}
    first = client.post(f"{BASE}/runs", headers=headers, json=payload)
    assert first.status_code == 201
    clock.tick(1)
    replay = client.post(f"{BASE}/runs", headers=headers, json=payload)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["run_id"] == first.json()["run_id"]

    conflict = client.post(
        f"{BASE}/runs",
        headers=headers,
        json={**payload, "observation_ids": obs[:1]},
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "E_IDEMPOTENCY_CONFLICT"

    # Different key creates a genuinely distinct run.
    second = client.post(
        f"{BASE}/runs", headers={**doc_h, "Idempotency-Key": "idem-run-2"}, json=payload
    )
    assert second.status_code == 201
    assert second.json()["run_id"] != first.json()["run_id"]

    listed = client.get(
        f"{BASE}/runs?patient_id={case_a.patient_id}&status=awaiting_decision", headers=doc_h
    )
    assert listed.status_code == 200
    run_ids = {item["run_id"] for item in listed.json()["items"]}
    assert {first.json()["run_id"], second.json()["run_id"]} <= run_ids
    assert client.get(f"{BASE}/runs?status=not_a_status", headers=doc_h).status_code == 400


# -- approve / edit / reject / tasks ----------------------------------------#


def test_approve_cold_resume_decision_replay_conflict_and_task_completion(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    pa_h = login_headers(client, demo_env, "demo_patient_a", clock)
    pb_h = login_headers(client, demo_env, "demo_patient_b", clock)
    un_h = login_headers(client, demo_env, "demo_doctor_unassigned", clock)

    view = _create_run(client, demo_env, doc_h, "A", "approve-cold-1", clock)
    run_id = str(view["run_id"])
    assert client.get(f"{BASE}/runs/{run_id}", headers=un_h).status_code == 403

    # Simulate a process restart: brand-new runner with an empty MemorySaver.
    service = _service(client, demo_env)
    service.runner = DemoGraphRunner(settings=demo_env.settings(), store=service.store)

    decision = {
        "decision": "approve",
        "reason": "Reviewed synthetic evidence.",
        "task_due_date": "2026-11-21",
        "task_note": "Synthetic academic task note.",
    }
    clock.tick(1)  # forces last_used_at UPDATE on the request session before Phase A
    approved = client.post(f"{BASE}/runs/{run_id}/decision", headers=doc_h, json=decision)
    assert approved.status_code == 200, approved.text
    done = approved.json()
    assert done["status"] == "completed"
    assert done["allowed_actions"] == []
    assert done["approval"]["decision"] == "approve"
    assert done["final_summary"]
    assert len(done["tasks"]) == 1
    task = done["tasks"][0]
    expected_task_id = str(uuid.uuid5(DEMO_TASK_NAMESPACE, task["action_key"]))
    assert task["task_id"] == expected_task_id
    assert [e["node"] for e in done["events"]][-2:] == ["clinician_approval", "finalize_actions"]

    clock.tick(1)
    replay = client.post(f"{BASE}/runs/{run_id}/decision", headers=doc_h, json=decision)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert [t["task_id"] for t in replay.json()["tasks"]] == [task["task_id"]]

    conflict = client.post(
        f"{BASE}/runs/{run_id}/decision", headers=doc_h, json={"decision": "reject"}
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "E_APPROVAL_CONFLICT"

    # Patient visibility & cross-patient task isolation.
    patient_fus = client.get(f"{BASE}/follow-ups", headers=pa_h).json()["items"]
    matching = [item for item in patient_fus if item["workflow_run_id"] == run_id]
    assert len(matching) == 1
    assert matching[0]["summary_source"] == "approved_grounded_draft"
    assert matching[0]["tasks"][0]["task_id"] == task["task_id"]
    assert all(
        t["task_id"] != task["task_id"]
        for t in client.get(f"{BASE}/tasks", headers=pb_h).json()["items"]
    )
    cross_complete = client.post(f"{BASE}/tasks/{task['task_id']}/complete", headers=pb_h, json={})
    assert cross_complete.status_code == 403
    assert cross_complete.json()["code"] == "E_SCOPE_VIOLATION"
    unknown_task = client.post(f"{BASE}/tasks/{uuid.uuid4()}/complete", headers=pb_h, json={})
    assert unknown_task.status_code == 404
    wrong_filter = client.get(
        f"{BASE}/tasks?patient_id={demo_env.cases['B'].patient_id}", headers=pa_h
    )
    assert wrong_filter.status_code == 403

    # EmptyBody enforcement: missing body and extra fields are 400; {} succeeds.
    assert client.post(f"{BASE}/tasks/{task['task_id']}/complete", headers=pa_h).status_code == 400
    assert (
        client.post(
            f"{BASE}/tasks/{task['task_id']}/complete", headers=pa_h, json={"x": 1}
        ).status_code
        == 400
    )
    clock.tick(1)
    completed = client.post(f"{BASE}/tasks/{task['task_id']}/complete", headers=pa_h, json={})
    assert completed.status_code == 200
    first_completed_at = completed.json()["task"]["completed_at"]
    assert completed.json()["task"]["status"] == "completed"
    clock.tick(5)
    completed_again = client.post(
        f"{BASE}/tasks/{task['task_id']}/complete", headers=doc_h, json={}
    )
    assert completed_again.status_code == 200
    assert completed_again.json()["task"]["completed_at"] == first_completed_at

    # Accepted B5 reset guard: F0 history blocks dataset reset.
    adm_h = login_headers(client, demo_env, "demo_admin", clock)
    reset = client.post(f"{BASE.rsplit('/', 1)[0]}/reset", headers=adm_h, json={})
    assert reset.status_code == 409
    assert reset.json()["code"] == "E_DEMO_RESET_BLOCKED"

    # App DB mirrors terminal completion with ended_at set.
    engine = create_db_engine(demo_env.app_url)
    try:
        with Session(engine) as db:
            row = db.get(WorkflowRun, run_id)
            assert row is not None and row.status == "completed" and row.ended_at is not None
    finally:
        engine.dispose()


def test_edit_and_reject_decisions_and_edit_content_guard(
    demo_client: tuple[TestClient, MutableClock], demo_env: DemoEnv
) -> None:
    client, clock = demo_client
    doc_h = login_headers(client, demo_env, "demo_doctor", clock)
    pb_h = login_headers(client, demo_env, "demo_patient_b", clock)

    bad_edit = client.post(
        f"{BASE}/runs/{uuid.uuid4()}/decision", headers=doc_h, json={"decision": "edit"}
    )
    assert bad_edit.status_code == 400
    bad_reject = client.post(
        f"{BASE}/runs/{uuid.uuid4()}/decision",
        headers=doc_h,
        json={"decision": "reject", "create_follow_up_task": True},
    )
    assert bad_reject.status_code == 400

    # Edit without task creation: patient sees doctor_edited summary with 0 tasks.
    edit_run = _create_run(client, demo_env, doc_h, "B", "edit-b-1", clock)
    edit_id = str(edit_run["run_id"])
    prohibited = client.post(
        f"{BASE}/runs/{edit_id}/decision",
        headers=doc_h,
        json={"decision": "edit", "edited_summary": "You should take medication."},
    )
    assert prohibited.status_code == 400
    edited_text = (
        "Doctor-edited synthetic note: glucose 98 mg/dL on 2026-10-02 and 104 mg/dL "
        "on 2026-11-02; signed difference +6 mg/dL (includes self-reported values)."
    )
    edited = client.post(
        f"{BASE}/runs/{edit_id}/decision",
        headers=doc_h,
        json={"decision": "edit", "edited_summary": edited_text, "create_follow_up_task": False},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["final_summary"] == edited_text
    assert edited.json()["tasks"] == []
    fu_items = client.get(f"{BASE}/follow-ups", headers=pb_h).json()["items"]
    edited_fu = next(item for item in fu_items if item["workflow_run_id"] == edit_id)
    assert edited_fu["summary_source"] == "doctor_edited"
    assert edited_fu["final_summary"] == edited_text
    assert edited_fu["tasks"] == []

    # Reject: completed with no summary, no tasks, invisible to patient follow-ups.
    reject_run = _create_run(client, demo_env, doc_h, "B", "reject-b-1", clock)
    reject_id = str(reject_run["run_id"])
    rejected = client.post(
        f"{BASE}/runs/{reject_id}/decision",
        headers=doc_h,
        json={"decision": "reject", "reason": "Insufficient synthetic context."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "completed"
    assert rejected.json()["final_summary"] is None
    assert rejected.json()["tasks"] == []
    fu_after = client.get(f"{BASE}/follow-ups", headers=pb_h).json()["items"]
    assert all(item["workflow_run_id"] != reject_id for item in fu_after)
    still_completed = client.post(f"{BASE}/runs/{reject_id}/revalidate", headers=doc_h, json={})
    assert still_completed.status_code == 409


# -- F1 halt / revalidate / unavailable on an isolated environment -----------#


def _isolated_service(env: DemoEnv) -> tuple[DemoWorkflowService, Principal]:
    settings = env.settings()
    engine = create_db_engine(env.app_url)
    store = DemoStore(settings)
    runner = DemoGraphRunner(settings=settings, store=store)
    service = DemoWorkflowService(settings=settings, app_engine=engine, store=store, runner=runner)
    from app.core.security import LoginRateLimiter
    from app.services.accounts import build_principal, login

    at = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    with Session(engine) as db:
        _raw, sess_row, user = login(
            db,
            username="demo_doctor",
            password=env.password,
            limiter=LoginRateLimiter(),
            now=at,
            ttl_minutes=60,
            request_id="isolated-login",
        )
        db.commit()
        principal = build_principal(user, sess_row)
    return service, principal


def _f0_state_for_case(
    env: DemoEnv, principal: Principal, case: str, key: str, *, max_obs: int = 6
) -> tuple[str, object]:
    case_info = env.cases[case]
    engine = create_db_engine(env.app_url)
    try:
        with Session(engine) as query:
            ready_ids = list(
                query.execute(
                    select(Document.id).where(Document.id == case_info.document_id)
                ).scalars()
            )
            assert ready_ids == [case_info.document_id]
            from app.db.models import Observation

            obs_ids = tuple(
                query.execute(
                    select(Observation.id)
                    .where(Observation.patient_id == case_info.patient_id)
                    .order_by(Observation.measured_at.desc(), Observation.id)
                ).scalars()
            )[:max_obs]
        with Session(engine) as db:
            at = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
            receipt = create_run_foundation(
                db,
                principal=principal,
                patient_id=case_info.patient_id,
                document_ids=(case_info.document_id,),
                observation_ids=obs_ids,
                omissions=(),
                client_request_id=key,
                as_of_utc=at,
                auth_clock=lambda: datetime(2026, 12, 6, 12, 0, tzinfo=UTC),
            )
            run = db.get(WorkflowRun, receipt.run_id)
            assert run is not None
            initial = build_initial_state(db, run)
            db.commit()
            return receipt.run_id, initial
    finally:
        engine.dispose()


def test_f1_halt_then_revalidate_rechecks_live_truth_until_verified(tmp_path: Path) -> None:
    env = build_demo_env(tmp_path / "revalidate")
    service, principal = _isolated_service(env)
    try:
        run_id, initial = _f0_state_for_case(env, principal, "A", "f1-halt-1")
        case_a = env.cases["A"]
        assert hasattr(initial, "identity")

        # After F0 (and bypassing HTTP preflight), an unverified active fact appears.
        with Session(service.app_engine) as db:
            pending = ExtractedFact(
                document_id=case_a.document_id,
                patient_id=case_a.patient_id,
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
            db.add(pending)
            db.commit()
            pending_id = pending.id

        ctx = service._context(
            principal=principal,
            now=parse_utc("2026-12-06T12:00:00Z"),
            provider_mode="auto",
            patient_alias="Demo Patient A",
        )
        halted = service._execute_and_persist(
            initial,  # type: ignore[arg-type]
            ctx,
            client_request_id="f1-halt-1",
        )
        assert halted.status is RunStatus.NEEDS_VERIFICATION
        assert halted.draft_summary is None

        # Revalidate while still unverified: F1 runs again and stays halted.
        still = service.revalidate_run(
            principal=principal, run_id=run_id, now=parse_utc("2026-12-06T12:01:00Z")
        )
        assert still.status == "needs_verification"
        assert still.allowed_actions == ["revalidate"]
        assert still.draft is None
        gate_outcomes = [e.outcome for e in still.events if e.node == "fact_verify_gate"]
        assert gate_outcomes == ["halted", "halted"]

        # Doctor verifies the blocking fact through the real P3 service; revalidate proceeds.
        with Session(service.app_engine) as db:
            document = db.get(Document, case_a.document_id)
            fact = db.get(ExtractedFact, pending_id)
            assert document is not None and fact is not None
            record_decision(
                db,
                document=document,
                fact=fact,
                decision=VerificationDecision.VERIFIED,
                doctor_user_id=principal.user_id,
                upload_dir=str(env.upload_dir),
                now=parse_utc("2026-12-06T12:02:00Z"),
            )
            db.commit()

        # Cold checkpointer on revalidate too: replace runner with empty MemorySaver.
        service.runner = DemoGraphRunner(settings=env.settings(), store=service.store)
        resumed = service.revalidate_run(
            principal=principal, run_id=run_id, now=parse_utc("2026-12-06T12:03:00Z")
        )
        assert resumed.status == "awaiting_decision"
        assert resumed.gate is not None and resumed.gate.decision == "proceed"
        assert resumed.draft is not None
        assert resumed.allowed_actions == ["decision"]
        # Re-entered at fact_verify_gate, never duplicating intake_validate.
        assert [e.node for e in resumed.events].count("intake_validate") == 1
    finally:
        service.store.dispose()
        service.app_engine.dispose()


def test_f1_unavailable_never_fabricates_gate_trace_or_draft(tmp_path: Path) -> None:
    env = build_demo_env(tmp_path / "unavailable")
    service, principal = _isolated_service(env)
    try:
        run_id, initial = _f0_state_for_case(env, principal, "A", "f1-unavail-1")
        case_a = env.cases["A"]
        with Session(service.app_engine) as db:
            doc = db.get(Document, case_a.document_id)
            assert doc is not None
            stored_name = doc.stored_path
        source_file = storage.resolve_for_read(stored_name, upload_dir=str(env.upload_dir))
        assert source_file.exists(), f"expected uploaded PDF at {source_file}"
        source_file.unlink()

        ctx = service._context(
            principal=principal,
            now=parse_utc("2026-12-06T12:00:00Z"),
            provider_mode="auto",
            patient_alias="Demo Patient A",
        )
        failed = service._execute_and_persist(
            initial,  # type: ignore[arg-type]
            ctx,
            client_request_id="f1-unavail-1",
        )
        assert failed.status is RunStatus.FAILED_RETRYABLE
        assert failed.verification_gate is not None
        assert failed.verification_gate.decision.value == "unavailable"
        assert failed.verification_gate.unavailable_reason is not None
        # D-01: zero fabricated GateDetail events for an unavailable evaluation.
        assert [e for e in failed.events if e.node.value == "fact_verify_gate"] == []
        assert failed.draft_summary is None
        assert failed.errors and failed.errors[-1].retryable is True
        view = service.get_run(principal=principal, run_id=run_id)
        assert view.allowed_actions == []
        assert view.tasks == []
    finally:
        service.store.dispose()
        service.app_engine.dispose()


def test_f2_boundary_refusal_fails_closed_without_draft_or_task(tmp_path: Path) -> None:
    env = build_demo_env(tmp_path / "f2-overflow")
    service, principal = _isolated_service(env)
    try:
        # Bypass the HTTP schema's 6-item cap via direct F0 (F0 allows up to 20).
        run_id, initial = _f0_state_for_case(env, principal, "A", "f2-overflow-1", max_obs=20)
        assert len(initial.selection.observation_ids) > 6  # type: ignore[union-attr]
        ctx = service._context(
            principal=principal,
            now=parse_utc("2026-12-06T12:00:00Z"),
            provider_mode="auto",
            patient_alias="Demo Patient A",
        )
        failed = service._execute_and_persist(
            initial,  # type: ignore[arg-type]
            ctx,
            client_request_id="f2-overflow-1",
        )
        assert failed.status is RunStatus.FAILED_TERMINAL
        assert failed.draft_summary is None
        assert failed.approval is None
        assert failed.errors
        view = service.get_run(principal=principal, run_id=run_id)
        assert view.tasks == []
        assert view.allowed_actions == []
        assert any("F2 evidence boundary" in e.message for e in view.errors)
    finally:
        service.store.dispose()
        service.app_engine.dispose()


def test_prepare_demo_cases_is_idempotent_across_runs(tmp_path: Path) -> None:
    env = build_demo_env(tmp_path / "setup-idem")
    engine = create_db_engine(env.app_url)
    try:
        before_counts = {
            letter: observation_count(env.app_url, env.cases[letter].patient_id)
            for letter in ("A", "B", "C")
        }
        second = prepare_demo_cases(
            env.settings(),
            app_engine=engine,
            password=env.password,
            now=datetime(2026, 12, 6, 13, 0, tzinfo=UTC),
        )
        by_case = {item.case: item for item in second}
        for letter in ("A", "B", "C"):
            assert by_case[letter].duplicate_reused is True
            assert by_case[letter].document_id == env.cases[letter].document_id
            assert by_case[letter].facts_decided == 0
            assert by_case[letter].checkins_created == 0
            assert (
                observation_count(env.app_url, env.cases[letter].patient_id)
                == before_counts[letter]
            )
    finally:
        engine.dispose()


def test_setup_cli_refuses_when_inactive_and_succeeds_when_active(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[3] / "scripts" / "python" / "setup_demo_workflow.py"
    spec = importlib.util.spec_from_file_location("setup_demo_workflow_cli", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    env = build_demo_env(tmp_path / "cli")
    monkeypatch.setenv("DATABASE_URL", env.app_url)
    monkeypatch.setenv("DEMO_WORKFLOW_DATABASE_URL", env.demo_url)
    monkeypatch.setenv("UPLOAD_DIR", str(env.upload_dir))
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_WORKFLOW_ENABLED", "false")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_SEED_PASSWORD", env.password)
    monkeypatch.setenv("PASSWORD_ITERATIONS", "1000")
    monkeypatch.setenv("TESSERACT_CMD", "")
    reset_settings_cache()
    try:
        assert module.main(["--cases", "A,B,C"]) == 2
        assert "Refusing:" in capsys.readouterr().err
        with pytest.raises(SystemExit) as bad_cases:
            module.main(["--cases", "A,D"])
        assert bad_cases.value.code == 2
        capsys.readouterr()

        monkeypatch.setenv("DEMO_WORKFLOW_ENABLED", "true")
        reset_settings_cache()
        assert module.main(["--cases", "A,B"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["demo_only"] is True
        assert [c["case"] for c in payload["cases"]] == ["A", "B"]
        assert all(c["duplicate_reused"] for c in payload["cases"])
        cache = getattr(module, "__dict__", {})
        assert cache
    finally:
        from app.db.session import cached_engine_urls

        for url in cached_engine_urls():
            dispose_engines(url)
        reset_settings_cache()

    # Also verify structured Ollama workflow execution and zero-length span
    # provenance safety on an isolated DemoWorkflowService instance.
    structured_env = build_demo_env(tmp_path / "structured-ollama")
    service, principal = _isolated_service(structured_env)
    try:
        case_a = structured_env.cases["A"]
        with Session(service.app_engine) as db:
            facts = list(
                db.execute(
                    select(ExtractedFact).where(ExtractedFact.document_id == case_a.document_id)
                ).scalars()
            )
            assert facts
            zero_fact = facts[0]
            zero_fact.char_start = 0
            zero_fact.char_end = 0
            db.commit()
            zero_fact_id = zero_fact.id

        def structured_transport(
            url: str, method: str, body: bytes | None, timeout: float
        ) -> tuple[int, bytes]:
            req_payload = json.loads((body or b"{}").decode())
            prompt = str(req_payload.get("prompt", ""))
            found_ids: list[str] = []
            for line in prompt.splitlines():
                stripped = line.strip()
                if stripped.startswith("CL-"):
                    cid = stripped.split(":", 1)[0].strip()
                    if cid not in found_ids:
                        found_ids.append(cid)
            inner = {
                "selected_candidate_ids": list(reversed(found_ids)),
                "uncertainties": ["Single verified report in comparison window."],
            }
            return 200, json.dumps(
                {"model": "qwen2.5:3b-instruct", "response": json.dumps(inner)}
            ).encode()

        from app.llm.ollama import GroundedDraftingService, OllamaProvider
        from app.schemas.demo_workflow import DemoRunCreateRequest

        settings = structured_env.settings(ollama_model="qwen2.5:3b-instruct", ollama_cpu_only=True)
        provider = OllamaProvider(
            base_url="http://127.0.0.1:11434",
            model="qwen2.5:3b-instruct",
            cpu_only=True,
            transport=structured_transport,
        )
        service.runner.drafting = GroundedDraftingService(
            settings=settings,
            ollama=provider,
            prefer_structured_selection=True,
        )

        with Session(service.app_engine) as db:
            readiness = service.readiness(db, principal=principal, patient_id=case_a.patient_id)
        now_dt = parse_utc("2026-12-06T12:00:00Z")
        view, replayed = service.create_run(
            principal=principal,
            payload=DemoRunCreateRequest(
                patient_id=case_a.patient_id,
                document_ids=[case_a.document_id],
                observation_ids=readiness.default_observation_ids[:6],
                provider="ollama",
            ),
            client_request_id="structured-ollama-run-1",
            now=now_dt,
            auth_clock=lambda: now_dt,
        )
        assert replayed is False
        assert view.status == "awaiting_decision"
        assert view.draft is not None
        assert view.draft.provider.value == "ollama"
        assert view.draft.model == "qwen2.5:3b-instruct"
        assert view.draft.execution_status.value == "model_ok"
        assert (
            view.draft.banner
            == "Local model structured selection — deterministic evidence rendering."
        )
        snap = service.store.get_snapshot(view.run_id)
        assert snap is not None
        assert snap.state.model_metadata.get("drafting_strategy") == "structured_selection"

        facts_by_id = {f.fact_id: f for f in view.evidence.verified_facts}
        assert zero_fact_id in facts_by_id
        zero_ref = facts_by_id[zero_fact_id].evidence[0]
        assert zero_ref.kind.value == "document_span"
        assert zero_ref.document_id == case_a.document_id
        assert zero_ref.page_index is None
        assert zero_ref.char_start is None
        assert zero_ref.char_end is None
        assert zero_ref.raw_text is not None
    finally:
        service.store.dispose()
        service.app_engine.dispose()
