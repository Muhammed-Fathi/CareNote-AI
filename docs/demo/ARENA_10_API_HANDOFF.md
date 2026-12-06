# Arena 10 Frontend Handoff — Academic Demo Backend API

| Field | Value |
|---|---|
| Audience | Arena 10 (React doctor & patient dashboards) |
| Backend lane | Arena 9 — branch `arena/206befbf-ai-doctor-followup-agent` |
| Base | `438108537891cd7f94cae8366d79751b59f0908d` (`main`) |
| Authority | `OWNER-AUTHORIZE-EMERGENCY-ACADEMIC-DEMO-DELIVERY` (PR #49 comment 7453560982) + `OWNER-AUTHORIZE-FUNCTIONAL-V1-FINAL-INTEGRATION` (PR #49 comment 7456002511) |
| Status | **Implemented and smoke-tested on this branch (Draft PR #58)** — existing P1–P3 routes unchanged; all 10 `/api/v1/demo/workflow/*` paths execute real F0/F1/F2 + LangGraph when enabled; Functional V1 adds additive, read-only `DEMO_ONLY` review prompts (`demo_review`, §3.9) while `SharedGraphState` `review_flags=[]` / `policy_status="unapproved"` / `rules_executed=false` remain unchanged |
| Notice | **EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE** |

> Do not invent endpoints or fields. Every route below either already exists on `main` (§2) or is the exact isolated demonstration contract Arena 9 is implementing (§3). If a response field is `null` or an array is empty, render the unavailable/empty state honestly — never synthesize placeholder clinical content.

---

## 1. Transport, proxy, authentication and errors

### 1.1 Browser → backend proxy (required one-line Vite change in Arena 10)
Browser code must call **relative URLs only** (`/api/v1/...`, `/health`, `/version`) — never `http://localhost:8000` or `127.0.0.1:8000` from React code.
`frontend/vite.config.ts` currently proxies only `/health`, `/version`, `/openapi.json`. Add `"/api"` to **both** `server.proxy` and `preview.proxy`:

```ts
proxy: {
  "/health": { target: BACKEND_ORIGIN, changeOrigin: true },
  "/version": { target: BACKEND_ORIGIN, changeOrigin: true },
  "/openapi.json": { target: BACKEND_ORIGIN, changeOrigin: true },
  "/api": { target: BACKEND_ORIGIN, changeOrigin: true },
},
```
(`BACKEND_ORIGIN` defaults to `http://127.0.0.1:8000`.)

### 1.2 Demo enablement (backend)
The `/api/v1/demo/workflow/*` router is mounted **only** when `DEMO_MODE=true` **and** `DEMO_WORKFLOW_ENABLED=true` (and `APP_ENV` is `local` or `test`). With default settings (`DEMO_WORKFLOW_ENABLED=false`) those routes do not exist (`404`), and the default OpenAPI surface remains the unchanged 17-path P1–P3 allowlist. Call `GET /api/v1/demo/workflow/status` first; if it returns `404`, show "Demonstration workflow API is disabled on this backend (`DEMO_WORKFLOW_ENABLED=true` required)."

### 1.3 Authentication
- Login: `POST /api/v1/auth/login` → returns `access_token` (opaque bearer token). Store in memory (React state/context; avoid persisting tokens beyond session if possible).
- Every other route: header `Authorization: Bearer <access_token>`.
- `doctor_id` / `patient_id` authorization always comes from the stored session and `patient.assigned_doctor_id`, never from request bodies.
- Synthetic accounts seeded by `python -m app.services.seed` (all share the local `DEMO_SEED_PASSWORD` chosen by the owner; never hard-code a password in the repo):
  - `demo_doctor` — assigned to Demo Patients A, B, C.
  - `demo_doctor_unassigned` — doctor with zero assigned patients (negative scope test).
  - `demo_admin` — `demo_admin` role (can call `POST /api/v1/demo/reset`).
  - `demo_patient_a` → patient `11111111-1111-4111-8111-111111111111` (`DEMO-A-001`)
  - `demo_patient_b` → patient `22222222-2222-4222-8222-222222222222` (`DEMO-B-001`)
  - `demo_patient_c` → patient `33333333-3333-4333-8333-333333333333` (`DEMO-C-001`)

### 1.4 Error envelope (`application/problem+json`)
Every error (including 400 body validation) has this shape:
```json
{
  "type": "https://demo.local/errors/E_VALIDATION",
  "title": "Request validation failed",
  "status": 400,
  "code": "E_VALIDATION",
  "detail": "Neutral message, never document text.",
  "instance": "/api/v1/...",
  "request_id": "uuid",
  "details": [{"field": "document_ids", "reason": "..."}]
}
```
Codes used by this handoff:
- `401 E_UNAUTHENTICATED` — missing/expired/revoked/unknown token (identical body for all). Clear local session and show login.
- `401 E_INVALID_CREDENTIALS` — bad login.
- `403 E_FORBIDDEN` — wrong role (e.g. patient or `demo_admin` calling a doctor-only route).
- `403 E_SCOPE_VIOLATION` — authenticated caller outside patient scope (unassigned doctor, or patient requesting/completing another patient's `patient_id` or `task_id`).
- `403 E_DEMO_MODE_REQUIRED` — demo reset called with `DEMO_MODE=false`.
- `404 E_NOT_FOUND` — absent resource, or resource outside caller's scope (existence is not disclosed).
- `409 E_DUPLICATE_DOCUMENT` — identical SHA-256 already uploaded for this patient (response details carry existing `document_id` where provided; re-fetch readiness).
- `409 E_FACT_ALREADY_DECIDED` — fact already has a doctor decision.
- `409 E_VI_004_UNRESOLVED` — document printed patient ref mismatches filing; fact verification cannot clear it.
- `409 E_DEMO_RESET_BLOCKED` — workflow history exists in `app.db` (accepted B5 guard; to start clean, stop servers and re-initialize local `data/runtime/`).
- `409 E_IDEMPOTENCY_CONFLICT` — same idempotency key reused with a different payload.
- `409 E_UNVERIFIED_FACT` — `POST /runs` preflight refusal **before** F0 (zero runs persisted); `details` carries per-document `reason` and any persisted `verification_issues`. Note: `POST /runs/{id}/revalidate` on an existing `needs_verification` run that is still blocked returns **`200`** with `status: "needs_verification"` and updated `gate`, not `409`.
- `409 E_RUN_NOT_PAUSED` — decision/revalidation attempted when run is not in the required paused status.
- `409 E_APPROVAL_CONFLICT` — a different decision was already recorded for this run.
- `503 E_DATABASE_BUSY` — verified SQLite lock contention (`Retry-After: 1`); safe to retry once.
- `503 E_DEPENDENCY_MISSING` — Tesseract OCR not configured on host.
- `503 E_MODEL_UNAVAILABLE` — Ollama explicitly requested/required but unreachable/timed out and fallback disabled.

---

## 2. Existing accepted routes on `main` (reuse unchanged)

### 2.1 System & auth
| Method & path | Auth | Request | Response |
|---|---|---|---|
| `GET /health` | public | — | `{status: "ok"\|"degraded", version, db, ollama, tesseract}` (`ollama`/`tesseract`: `"ok"\|"unavailable"\|"not_configured"`) |
| `GET /version` | public | — | `{app_version, api_version: "v1", workflow_version, policy_version, git_sha}` |
| `POST /api/v1/auth/login` | public | `{username: string, password: string}` | `200 {access_token, token_type: "Bearer", expires_at: ISO, user: UserRead}` |
| `GET /api/v1/auth/me` | bearer | — | `200 UserRead` |
| `POST /api/v1/auth/logout` | bearer | — | `204` (empty body); discard token client-side |

`UserRead = {id, username, display_name, role: "doctor"|"patient"|"demo_admin", patient_id: string|null, timezone}`.

### 2.2 Doctor patient reads
| Method & path | Auth | Query | Response |
|---|---|---|---|
| `GET /api/v1/doctor/patients` | doctor | `limit` (1..50, default 20), `cursor` | `200 {items: PatientRead[], next_cursor: string\|null}` |
| `GET /api/v1/doctor/patients/{patient_id}` | assigned doctor | — | `200 PatientRead` |
| `GET /api/v1/doctor/patients/{patient_id}/timeline` | assigned doctor | — | `200 {patient_id, observations: ObservationRead[], documents: [], review_items: [], tasks: []}` — **note:** `documents` is always `[]` in the accepted P2 service; use §3.2 readiness/documents instead |
| `GET /api/v1/doctor/patients/{patient_id}/observations` | assigned doctor | `measure_type?`, `from?`, `to?`, `limit?`, `cursor?` | `200 {items: ObservationRead[], next_cursor}` |

`PatientRead = {id, display_name, external_ref: "DEMO-...", data_source: "synthetic_fixture", date_of_birth: string|null, observation_count: int, document_count: int, open_review_item_count: int}`.
`ObservationRead = {id, patient_id, measure_type: "systolic_bp"|"diastolic_bp"|"heart_rate"|"glucose", value: number, unit: "mmHg"|"bpm"|"mg/dL", measured_at: ISO, source: "patient_checkin"|"verified_document"|"seed_fixture", validation: "ok"|"ok_with_warning"|"rejected", trust_level: "self_reported_validated"|"doctor_verified", verification: {verified_by, verified_at}|null, note: string|null}`.
**UI rule:** when `trust_level === "self_reported_validated"`, label the value `(self-reported)` — never "verified".

### 2.3 Patient check-ins
| Method & path | Auth | Request / Query | Response |
|---|---|---|---|
| `GET /api/v1/patient/check-ins` | patient (self only) | `limit`, `cursor` | `200 {items: ObservationRead[], next_cursor}` |
| `POST /api/v1/patient/check-ins` | patient (self only) | Header `Idempotency-Key` (recommended, **client-generated UUID string**) + body below | `201 ObservationRead` (replay `200`) |

`CheckInCreate = {measured_at: ISO-with-timezone, measure_type, value: number > 0, unit: string, note?: string <= 500, client_request_id?: string <= 100}`. Clock-skew guard rejects `measured_at` > ~5 min ahead of server time.

### 2.4 Documents (P3)
| Method & path | Auth | Request | Response |
|---|---|---|---|
| `POST /api/v1/documents/upload` | **patient (self) only** — doctor gets `403` | `multipart/form-data`: `file` (PDF/PNG/JPEG ≤10 MiB, required), `declared_type` (optional `"application/pdf"\|"image/png"\|"image/jpeg"`), `recovery_of` (optional terminal rejected doc UUID). **No `patient_id` field** — scope is always the session's own `patient_id` | `202 {document_id, status: "pending_extraction", sha256, page_count, duplicate_ignored}` |
| `GET /api/v1/documents/{document_id}` | patient-self or assigned doctor | — | `200 DocumentMeta` |
| `GET /api/v1/documents/{document_id}/file` | patient-self or assigned doctor | — | raw bytes (`application/pdf` / image); doctor must fetch before OCR verification |
| `GET /api/v1/documents/{document_id}/extraction` | assigned doctor only | — | `200 ExtractionResponse` (`409 E_EXTRACTION_PENDING` only while `pending_extraction`) |
| `GET /api/v1/documents/{document_id}/text` | assigned doctor only | — | `200 {document_id, document_status, source_truth_notice, disclaimer, pages: [{page_index, extractor, tool_version, text, text_length, non_whitespace_chars, text_sha256, created_at}]}` |
| `POST /api/v1/documents/{document_id}/verify` | assigned doctor only | `VerifyRequest` (below) | `200 {fact: ExtractedFact, verification: VerificationRecord, document_status}` |

`DocumentMeta = {id, patient_id, filename, mime_type, sha256, size_bytes, page_count, extraction_status: "pending_extraction"|"extracted"|"needs_review"|"verified"|"failed", uploaded_at, failure_code: string|null, recovery_eligible: bool, recovered_from_document_id: string|null}`.
`ExtractedFact = {fact_id, document_id, field_name: "report_date"|"test_name"|"value"|"unit"|"reference_text", raw_text, normalized_value: string|null, unit: string|null, page_index, char_start, char_end, quality_flags: string[], confidence: number|null, verification_status: "pending"|"verified"|"rejected", requires_source_confirmation: bool, evidence: EvidenceRef}`.
`ExtractionResponse = {document_id, document_status, facts: ExtractedFact[], attempts: [{path, succeeded, error_code, duration_ms, tool_version, created_at}], verification_issues: VerificationIssue[], disclaimer, failure_code: string|null, recovered_from_document_id: string|null}`.
`VerificationIssue = {issue_id, issue_type: "VI-001".."VI-006", reason_code, blocking: true, message, document_id: string|null, fact_ids: string[], evidence: EvidenceRef[], created_at}` — **pre-verification blockers; never render as DR review items.**
`VerifyRequest = {fact_id, decision: "verified"|"corrected"|"rejected", corrected_value?: string (required iff corrected), corrected_unit?: string, reason?: string <= 300, source_image_compared?: bool, confirmed_value?: string, confirmed_unit?: string}`.
- For text-layer (`pypdf`) clean facts, `{fact_id, decision: "verified"}` is sufficient.
- For corrections: `{fact_id, decision: "corrected", corrected_value, corrected_unit?, reason}`.
- For any OCR (`tesseract`) fact: `GET /file` first in the same session, then `source_image_compared: true`, `confirmed_value`, `confirmed_unit` (when unit applies), and non-blank `reason` on corrections or confusable-digit confirmations.

---

## 3. New isolated demonstration routes (Arena 9 — `/api/v1/demo/workflow`)

Mounted only when `DEMO_MODE=true` and `DEMO_WORKFLOW_ENABLED=true`. All require `Authorization: Bearer <token>`.
Every response includes `"disclaimer": "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"` and `"demo_only": true`.

### 3.1 `GET /api/v1/demo/workflow/status`
**Auth:** any authenticated demo user.
**Response `200`:**
```json
{
  "enabled": true,
  "lifecycle": "single_process_sequential",
  "workflow_version": "1.0.0",
  "state_schema_version": "1.0.0",
  "policy_version": "demo-policy-1.1.0",
  "policy_status": "unapproved",
  "rules_executed": false,
  "mapping_version": "map-1.0.0",
  "as_of_utc": "2026-11-14T12:00:00Z",
  "document_free_supported": false,
  "min_verified_documents_per_run": 1,
  "max_selected_observations": 6,
  "checkpoint_persistence": "in_process_memory_only",
  "durable_demo_store": "isolated_sqlite_decisions_tasks_and_snapshots",
  "restart_recovery_supported": false,
  "demo_review": {
    "policy_version": "demo-policy-1.1.0",
    "policy_reference_sha256": "f3bdad3f6a958b65b50598910cc91501dcc53ca210ff90d2e09b14695cb6bd36",
    "notice": "DEMO review prompts only — not clinical risk assessment. Not for clinical use.",
    "scope": "demo_only_ratified_synthetic",
    "general_runtime_policy_status": "unapproved",
    "demo_only": true,
    "evaluated_rule_ids": ["DR-001", "DR-003", "DR-005", "DR-008", "DR-009"],
    "gated_prohibited_rule_ids": ["DR-006"],
    "dr006_policy": "prohibited_denied",
    "review_items_persisted": false,
    "authorization_ref": "OWNER-AUTHORIZE-FUNCTIONAL-V1-FINAL-INTEGRATION (PR #49 issuecomment-7456002511)",
    "parameters": {
      "baseline_lookback_days": 90,
      "stale_measurement_days": 30,
      "demo_delta_systolic_mmHg": "10",
      "demo_delta_diastolic_mmHg": "8",
      "demo_delta_heart_rate_bpm": "15",
      "demo_delta_glucose_mgdl": "40",
      "ocr_confidence_floor": "0.7",
      "conflict_tolerance": "0",
      "max_items_per_type": 3,
      "demo_as_of_utc": "2026-11-14T12:00:00Z"
    }
  },
  "drafting": {
    "ollama_configured": false,
    "ollama_base_url": "http://127.0.0.1:11434",
    "configured_model": null,
    "supported_local_model": "qwen2.5:3b-instruct",
    "fallback_enabled": true,
    "active_mode": "deterministic_fallback"
  },
  "cases": [
    {"case_id": "A_stable", "external_ref": "DEMO-A-001", "patient_id": "11111111-1111-4111-8111-111111111111", "seeded": true},
    {"case_id": "B_changed", "external_ref": "DEMO-B-001", "patient_id": "22222222-2222-4222-8222-222222222222", "seeded": true},
    {"case_id": "C_ambiguous_ocr", "external_ref": "DEMO-C-001", "patient_id": "33333333-3333-4333-8333-333333333333", "seeded": true}
  ],
  "limitations": [
    "At least one doctor-verified document is required per run (accepted F0 refuses empty or unverified selections).",
    "Demo review prompts (DR-001/003/005/008/009) use owner-ratified arbitrary synthetic parameters (PR #49 comment 7456002511) read-only via the frozen RB2 evaluator over F2/RB1-scoped stored evidence; the general runtime policy stays unapproved, SharedGraphState.review_flags stays [], no review_item rows are written, and any DR-006 conflict denies the whole invocation.",
    "Single-process sequential lifecycle; no multi-worker concurrency. LangGraph checkpoints live in process memory only; awaiting_decision runs re-seed clinician_approval from the isolated SQLite snapshot rather than restoring durable LangGraph checkpoints.",
    "POST /api/v1/demo/reset returns 409 E_DEMO_RESET_BLOCKED once F0 workflow history exists (accepted B5 guard)."
  ],
  "demo_only": true,
  "disclaimer": "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"
}
```

### 3.2 `GET /api/v1/demo/workflow/documents?patient_id=<uuid>`
**Auth:** patient (own documents; `patient_id` optional, must equal self) or assigned doctor (`patient_id` required).
**Response `200`:** `{patient_id, items: DocumentMeta[], demo_only, disclaimer}`.
Use this to populate the patient's uploaded reports (the P2 `timeline.documents` array is always empty).

### 3.3 `GET /api/v1/demo/workflow/patients/{patient_id}/readiness`
**Auth:** assigned doctor only.
**Response `200`:**
```json
{
  "patient_id": "uuid",
  "as_of_utc": "2026-11-14T12:00:00Z",
  "documents": [
    {
      "meta": { "...DocumentMeta..." : "..." },
      "active_fact_count": 4,
      "verified_fact_count": 4,
      "selectable": true,
      "blocking_reasons": [],
      "verification_issues": []
    }
  ],
  "recent_observations": [ { "...ObservationRead..." : "..." } ],
  "default_observation_ids": ["uuid-of-latest-admissible-per-measure-type"],
  "document_free_supported": false,
  "demo_only": true,
  "disclaimer": "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"
}
```
- `recent_observations` contains admissible observations (`validation != "rejected"`) for the patient within 365 days before `as_of_utc`, newest first.
- `default_observation_ids` is the server-suggested current set (latest admissible per measure type, at most 6). The doctor may adjust it (0..6 items); 7+ selected observations fail closed at F2.
- A document is `selectable: true` only when F0's real preflight passes (`verified`, matching printed patient ref, no open P3 issues, all active facts verified with proven doctor decisions). For Case C before doctor verification, `selectable: false`; `blocking_reasons` (`active_fact_unverified`, `document_not_verified`) and any persisted P3 `verification_issues` explain why (`verification_issues` lists persisted P3 issue rows, so it is `[]` while facts are simply still pending a doctor decision).

### 3.4 `POST /api/v1/demo/workflow/runs`
**Auth:** assigned doctor only.
**Headers:** optional `Idempotency-Key: <1..64 [A-Za-z0-9_.-]>` (if omitted, uses `X-Request-ID` or a server-generated request id).
**Request:**
```json
{
  "patient_id": "uuid",
  "document_ids": ["verified-document-uuid"],
  "observation_ids": ["current-observation-uuid"],
  "omission_document_ids": [],
  "provider": "auto"
}
```
- `document_ids`: **1..5** unique UUIDs, all `selectable: true` for this patient. `[]` is rejected (document-free execution unsupported by F0).
- `observation_ids`: **0..6** unique UUIDs of this patient's admissible observations (server rejects >6 at F2).
- `omission_document_ids`: optional (0..28) terminal rejected recovery ancestors of selected documents, each recorded with `reason_code="selected_separate_recovery_source"`.
- `provider`: `"auto"` (default: Ollama if configured and healthy, else honest deterministic fallback) | `"deterministic_fallback"` (never calls Ollama) | `"ollama"` (requires Ollama; fails honestly if unavailable and fallback is not allowed).

**Success:** `201 Created` (first execution) or `200 OK` (idempotent replay of an already-created run) returning `DemoRunView` (§3.8).
- Typical verified run executes synchronously through intake → document readiness/triage → F1 gate → F2 evidence/monitoring comparisons → review evidence → grounded draft → draft validation → `clinician_approval`, returning `status: "awaiting_decision"`.
- If F1 returns `halt`, returns `201` with `status: "needs_verification"`, `halt_reason: "unverified_facts"`, and real `gate.issues`.
- If the selected document is not verified (Case C), returns **`409 E_UNVERIFIED_FACT`** with `details: [{field: "document_ids", reason: "active_fact_unverified", "document_id": "...", "verification_issues": [...]}]` and **no run is persisted**.
- If F1 is `unavailable` or overflows (>40 blocking facts), the run fails closed as `failed_retryable` (`halt_reason: "retry_exhausted"`, `errors[]` populated; owner decision D-01 forbids fabricating a `proceed`/`halt` trace decision for an `unavailable` evaluation). If F2/S0 cannot represent producer output or a draft fails mandatory validation, the run fails closed as `failed_terminal`. Neither path has a draft, approval, or task.

### 3.5 `GET /api/v1/demo/workflow/runs?patient_id=<uuid>&status=<status>`
**Auth:** assigned doctor (`patient_id` optional filter — lists runs for assigned patients). Patient callers receive `403 E_FORBIDDEN` (patients read their approved follow-ups via §3.7, never pre-approval drafts).
**Response `200`:** `{items: DemoRunSummary[], demo_only, disclaimer}` where `DemoRunSummary = {run_id, patient_id, doctor_id, status, halt_reason, as_of_utc, provider: string|null, decision: "approve"|"edit"|"reject"|null, task_count: int, demo_review_status: "executed"|"not_executed"|"unavailable"|"denied", demo_review_item_count: int, updated_at}`. Legacy snapshots without `demo_review` default to `"not_executed"` / `0`.

### 3.6 `GET /api/v1/demo/workflow/runs/{run_id}` and run actions
**Auth:** assigned doctor only (patient → `403 E_FORBIDDEN`).
- `GET /api/v1/demo/workflow/runs/{run_id}` → `200 DemoRunView`.
- `POST /api/v1/demo/workflow/runs/{run_id}/revalidate` → body `{}`. Only valid when `status == "needs_verification"` (otherwise `409 E_RUN_NOT_PAUSED`). Re-runs real F1 → F2 → draft if gate now proceeds; returns `200 DemoRunView`.
- `POST /api/v1/demo/workflow/runs/{run_id}/decision` → submit the genuine authenticated doctor decision:
```json
{
  "decision": "approve",
  "edited_summary": null,
  "reason": "Reviewed against synthetic source evidence.",
  "create_follow_up_task": true,
  "task_title": "In-app synthetic follow-up review",
  "task_due_date": "2026-11-21",
  "task_note": "Review the approved follow-up summary in the app (synthetic demo only)."
}
```
  - `decision`: `"approve"` | `"edit"` | `"reject"` (required).
  - `edited_summary`: required (1..4000 chars) iff `decision == "edit"`; must be `null`/omitted for `approve`/`reject`.
  - `reason`: optional, ≤500 chars.
  - `create_follow_up_task`: optional bool, default `true` for `approve`/`edit`. Must be `false`/omitted for `reject`.
  - `task_title`: optional ≤160 chars (default neutral synthetic follow-up title). `task_due_date`: optional `YYYY-MM-DD` valid calendar date. `task_note`: optional ≤500 chars.
  - **Preconditions:** run status must be `"awaiting_decision"`. Otherwise `409 E_RUN_NOT_PAUSED` (unless an identical decision is replayed on a completed run → `200` with stored result, zero duplicate tasks).
  - A conflicting second decision → `409 E_APPROVAL_CONFLICT`.
  - **Outcome:** `200 DemoRunView` with `status: "completed"`, `approval` populated. On `approve`/`edit` with task creation: `final_summary` non-null and `tasks` has exactly 1 row (derived UUIDv5 `task_id`, idempotent across double-clicks/retries). On `reject`: `final_summary: null`, `tasks: []`, zero notifications.

### 3.7 Follow-up task & patient follow-up surfaces
| Method & path | Auth | Query / Body | Response `200` |
|---|---|---|---|
| `GET /api/v1/demo/workflow/tasks` | assigned doctor (assigned patients) or patient (self only) | `patient_id?` (doctor filter; patient must match self), `status?` (`"open"\|"completed"`) | `{items: FollowUpTaskView[], demo_only, disclaimer}` |
| `POST /api/v1/demo/workflow/tasks/{task_id}/complete` | patient-self or assigned doctor | `{}` | `{task: FollowUpTaskView, demo_only, disclaimer}` (idempotent: already completed returns stored task) |
| `GET /api/v1/demo/workflow/follow-ups` | patient (self) or assigned doctor (`patient_id?`) | `patient_id?` | `{items: ApprovedFollowUpView[], demo_only, disclaimer}` |

`FollowUpTaskView = {task_id, action_key, workflow_run_id, decision_id, patient_id, doctor_id, title, due_date: string|null, note: string|null, notification_text: string|null, status: "open"|"completed", created_at: ISO, completed_at: ISO|null}`.
`ApprovedFollowUpView = {workflow_run_id, patient_id, decision_id, decision: "approve"|"edit", final_summary: string, summary_source: "approved_grounded_draft"|"doctor_edited", provider: "ollama"|"deterministic_fallback", model: string|null, execution_status: string, doctor_id, decided_at: ISO, tasks: FollowUpTaskView[], disclaimer}` — **only approved/edited runs appear here; drafts before approval and rejected runs never appear.**

### 3.8 `DemoRunView` (exact wire shape)
```json
{
  "run_id": "uuid",
  "thread_id": "uuid",
  "patient_id": "uuid",
  "doctor_id": "uuid",
  "status": "awaiting_decision",
  "current_node": "clinician_approval",
  "halt_reason": null,
  "workflow_version": "1.0.0",
  "state_schema_version": "1.0.0",
  "policy_version": "demo-policy-1.1.0",
  "policy_status": "unapproved",
  "rules_executed": false,
  "mapping_version": "map-1.0.0",
  "as_of_utc": "2026-11-14T12:00:00Z",
  "replayed": false,
  "selection": {
    "document_ids": ["uuid"],
    "observation_ids": ["uuid"],
    "omission_document_ids": [],
    "selection_fingerprint": "64-hex"
  },
  "gate": {
    "gate_evaluation_id": "uuid",
    "gate_version": "1.0.0",
    "decision": "proceed",
    "input_fingerprint_sha256": "64-hex",
    "blocking_fact_count": 0,
    "unavailable_reason": null,
    "issues": [],
    "historical_excluded_vi002_ids": []
  },
  "evidence": {
    "bridge_input_fingerprint_sha256": "64-hex",
    "history_policy": "f2-history-365d-v1",
    "verified_facts": [
      {
        "fact_id": "uuid", "document_id": "uuid",
        "field_name": "value", "normalized_value": "104", "unit": "mg/dL",
        "corrected_from_fact_id": null, "verification_status": "verified",
        "trust_basis": "doctor_verified", "patient_id": "uuid",
        "verified_by": "uuid", "verified_at": "ISO",
        "evidence": [{"kind": "document_span", "document_id": "uuid", "page_index": 0, "char_start": 10, "char_end": 13, "raw_text": "104", "extractor": "pypdf"}]
      }
    ],
    "observations": [
      {
        "observation_id": "uuid", "patient_id": "uuid",
        "role": "selected_current", "measure_type": "systolic_bp",
        "value": "158", "unit": "mmHg", "measured_at": "2026-11-03T08:00:00Z",
        "source": "patient_checkin", "validation": "ok",
        "trust_level": "self_reported_validated",
        "verified_by": null, "verified_at": null,
        "source_fact_id": null, "source_document_id": null
      }
    ],
    "comparisons": [
      {
        "current_observation_id": "uuid", "baseline_observation_id": "uuid",
        "measure_type": "systolic_bp", "unit": "mmHg", "comparable": true,
        "delta": "12", "incomparable_reason": null,
        "trust_basis": "self_reported", "history_policy": "f2-history-365d-v1",
        "current_value": "158", "baseline_value": "146",
        "evidence": [{"kind": "observation", "observation_id": "uuid"}]
      }
    ],
    "exclusions": [{"observation_id": "uuid", "reason_code": "validation_rejected"}],
    "no_current_reason": null
  },
  "review_flags": [],
  "demo_review": {
    "execution_status": "executed",
    "demo_only": true,
    "general_runtime_rules_executed": false,
    "review_items_persisted": false,
    "evaluator": "p4_rb2_deterministic_readonly_adapter",
    "not_executed_reason": null,
    "denial_reason": null,
    "policy": { "...": "DemoReviewPolicyView — identical object to GET /status .demo_review (null unless executed)" },
    "gate_evaluation_id": "uuid",
    "gate_input_fingerprint_sha256": "64-hex",
    "bridge_input_fingerprint_sha256": "64-hex",
    "input_identity_sha256": "64-hex",
    "output_identity_sha256": "64-hex",
    "history_window_days": 90,
    "selected_observation_count": 4,
    "eligible_history_observation_count": 7,
    "scoped_observation_count": 11,
    "active_fact_count": 5,
    "items": [
      {
        "display_order": 0,
        "rule_id": "DR-005",
        "reason_code": "change_exceeds_demo_parameter",
        "workflow_hint": "change_to_review",
        "message": "Systolic BP differs from the previous recorded value by 12 mmHg (self-reported).",
        "trust_basis": "self_reported",
        "evidence": ["observation:4db31c0e-dc9c-5695-ad2f-ed612f80e308", "observation:a86e3fd9-e88f-551a-8041-46405097df6c"],
        "evidence_observation_ids": ["4db31c0e-dc9c-5695-ad2f-ed612f80e308", "a86e3fd9-e88f-551a-8041-46405097df6c"],
        "stored_lineage_proved": false,
        "policy_version": "demo-policy-1.1.0",
        "dedupe_key": "d080cb4c3c97141299395935bb737d7a85c73d94c7d0d096d9fda1fec94fab75",
        "demo_only": true
      }
    ],
    "counts_by_rule": {"DR-001": 0, "DR-003": 0, "DR-005": 1, "DR-008": 0, "DR-009": 0},
    "exclusions": []
  },
  "draft": {
    "draft_id": "uuid",
    "provider": "deterministic_fallback",
    "model": null,
    "execution_status": "fallback_no_model",
    "prompt_version": "draft-v1",
    "latency_ms": 0,
    "claims": [{"text": "...", "evidence": [{"kind": "observation", "observation_id": "uuid"}]}],
    "uncertainties": ["..."],
    "not_asserted": ["No clinical interpretation, care instruction, or risk assessment is asserted."],
    "disclaimer": "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE",
    "created_at": "ISO",
    "banner": "Template summary — local model not used",
    "dropped_claim_count": 0
  },
  "approval": null,
  "final_summary": null,
  "tasks": [],
  "events": [
    {
      "node": "fact_verify_gate", "attempt": 1,
      "started_at": "ISO", "ended_at": "ISO", "outcome": "ok",
      "tools_called": [],
      "detail": {"kind": "gate", "decision": "proceed", "blocking_fact_count": 0, "issue_types": []}
    }
  ],
  "errors": [],
  "allowed_actions": ["decision"],
  "demo_only": true,
  "disclaimer": "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE"
}
```
Notes for UI rendering:
- `gate`, `evidence`, `draft` are `null` until their stage actually produces them (e.g. `gate: null` before F1; `draft: null` when halted at F1).
- `allowed_actions`: `["decision"]` when `awaiting_decision`; `["revalidate"]` when `needs_verification`; `[]` when `completed` or `failed_*`.
- Numeric values inside `evidence.observations[].value`, `comparisons[].{current_value,baseline_value,delta}` are **exact decimal strings** (matching S0's `ExactDecimal` JSON serialization), e.g. `"158"`, `"12"`, `"13.4"`. `ObservationRead.value` in §2 routes is a JSON number.
- Drafts never assert clinical conclusions; the fixed non-assertion entry is `"No clinical interpretation, care instruction, or risk assessment is asserted."`. Render whatever the server returns.
- Show `draft.banner` prominently whenever non-null (fallback or degraded model), plus `provider`, `model` (or "none — deterministic template"), `execution_status`, and `disclaimer`.
- **Honesty boundary (do not conflate):** top-level `policy_status` stays `"unapproved"`, `rules_executed` stays `false`, and `review_flags` stays `[]` because the *general runtime policy* remains unaccepted. Render the separate `demo_review` panel (§3.9) labelled **"Academic demo review prompts (synthetic parameters) — not clinical risk assessment; general runtime rules not activated"**.
- Render `demo_review` strictly by `demo_review.execution_status` (never infer execution from `review_flags` or from `status == "awaiting_decision"` alone):
  - `"executed"` → show `policy.notice`, per-rule `counts_by_rule`, `items[]` (or "No demo review prompts triggered" when `items` is empty, e.g. Case A), and `exclusions[]`.
  - `"not_executed"` → show "Demo review rules were not executed" + `not_executed_reason` (`"fact_verification_gate_not_proceed"`, `"review_rules_node_not_reached"`, or `"snapshot_precedes_demo_review_feature"`). Do **not** show "0 findings" — evaluation did not run.
  - `"denied"` → show `denial_reason` (`"dr006_persistence_not_authorized"`); run is `failed_terminal`, `items` is `[]`, `counts_by_rule` is `{}`, and no draft/approval/task can be created.
  - `"unavailable"` → reserved literal for fail-closed unavailability; never fabricate items.
- On `demo_review.items[]`, display `trust_basis` (`"self_reported"` must keep the self-reported badge/wording), `workflow_hint`, and link `evidence_observation_ids` to the evidence table. `stored_lineage_proved: false` on self-reported check-ins is expected and honest (check-ins have no verified document span); never render them as doctor-verified.

---

### 3.9 `demo_review` — Functional V1 read-only `DEMO_ONLY` review contract

**Authority:** `OWNER-AUTHORIZE-FUNCTIONAL-V1-FINAL-INTEGRATION` (PR #49 comment `7456002511`). Evaluates the **unchanged** frozen P4-RB2 deterministic evaluator (`evaluate_offline_rules`) read-only inside `_review_rules` over the actual F0/F1/F2 + P4-RB1-scoped stored evidence (selected current observations + full eligible stored history up to 365d, RB1 layered exclusions, stored-provenance checks). No parallel rule engine, no invented thresholds, no `review_item` / `review_evaluation` / `evidence_link` rows, and no audit rows are written.

**Rule reference (`demo-policy-1.1.0`, arbitrary synthetic parameters — not clinical thresholds):**

| Rule | `reason_code` | `workflow_hint` | Meaning under ratified synthetic parameters |
|---|---|---|---|
| `DR-001` | `missing_baseline` | `verification_needed` | Selected current reading has no admissible prior reading of the same measure within 90 days |
| `DR-003` | `measurement_stale` | `data_quality` | Newest admissible stored reading of that measure (full stored history, not just UI list) is >30 days before `demo_as_of_utc` |
| `DR-005` | `change_exceeds_demo_parameter` | `change_to_review` | Absolute change vs previous reading exceeds SBP 10 mmHg, DBP 8 mmHg, HR 15 bpm, or glucose 40 mg/dL |
| `DR-008` | `duplicate_or_out_of_order` | `data_quality` | Exact repeated `(measure, measured_at, value)` or `created_at` vs `measured_at` inversion |
| `DR-009` | `implausible_value` | `data_quality` | Outside fixed demo plausibility bands (SBP 50–300, DBP 20–200, HR 20–250, glucose 10–900) — typo prompt only |
| `DR-006` | `verified_source_conflict` | *(prohibited — denied)* | Two stored-proved verified sources at the same timestamp disagree. **Never emitted as an item**: denies the entire invocation (`execution_status="denied"`, `items=[]`) |

**Field notes:**
- `counts_by_rule` has all 5 keys (`DR-001`, `DR-003`, `DR-005`, `DR-008`, `DR-009`) only when `execution_status == "executed"`; otherwise `{}`.
- `input_identity_sha256` binds the run + exact canonical input set (so two runs on the same patient have distinct input hashes). `output_identity_sha256` is RB3's canonical output-set hash: Case A is always `43dd7a636b6264840d284bb396753cc87d5b73e9496dd405ff27305146c94cb8` (empty output set) and default Case B is `437a7e5c896b2de8d53b252dfd43ba5fc5e5fac9b6aecdeaf519efebdcc5001d`.
- `evidence_observation_ids` (and `evidence: ["observation:<id>", …]`) are **sorted lexicographically by UUID**, *not* current-first. To show current vs baseline values, look up each ID in `evidence.observations[]` (`role: "selected_current"` vs `"history"`) or `evidence.comparisons[]`.
- `exclusions[]` items are `{layer: "l0_lineage"|"l1_eligibility"|"l2_evaluator", observation_id: uuid, reason_code: string}` (merged L0–L2 RB3 layered exclusions).
- `scoped_observation_count` covers the **complete** RB1 stored scope (`selected_observation_count + eligible_history_observation_count`), which can exceed the UI-capped `evidence.observations` list — never infer complete rule inputs from the truncated UI list.
- `demo_review` survives `approve` / `edit` / `reject`, `GET /runs/{id}`, and single-process restarts (stored in isolated `demo_workflow.db` snapshot extras; zero `app.db` schema changes).

**Real captured Case A (`DEMO-A-001`, default selection — `policy` object abbreviated as `{…}`, identical to §3.1 `demo_review`):**
```json
{
  "execution_status": "executed",
  "demo_only": true,
  "general_runtime_rules_executed": false,
  "review_items_persisted": false,
  "evaluator": "p4_rb2_deterministic_readonly_adapter",
  "not_executed_reason": null,
  "denial_reason": null,
  "policy": {"policy_version": "demo-policy-1.1.0", "...": "see §3.1 demo_review"},
  "gate_evaluation_id": "86590454-04ac-4680-acd1-6918b68da5ee",
  "gate_input_fingerprint_sha256": "fb645501e80b2ffac2e3a3f14797a107dc6a3160df2108cc5a41d1fd7b28c037",
  "bridge_input_fingerprint_sha256": "eb122e7070019c1709c09eb98349b4f67ac4e3a8a83262d9af8d797e97c48f60",
  "input_identity_sha256": "d7d1c99068b36a6a6e8ff8f1fa1ca76aef5393f702aab0d8c5a10923cc203fa7",
  "output_identity_sha256": "43dd7a636b6264840d284bb396753cc87d5b73e9496dd405ff27305146c94cb8",
  "history_window_days": 90,
  "selected_observation_count": 3,
  "eligible_history_observation_count": 6,
  "scoped_observation_count": 9,
  "active_fact_count": 5,
  "items": [],
  "counts_by_rule": {"DR-001": 0, "DR-003": 0, "DR-005": 0, "DR-008": 0, "DR-009": 0},
  "exclusions": []
}
```

**Real captured Case B (`DEMO-B-001`, default selection — `items` / counts shown in §3.8; run-bound IDs from capture):**
- `selected_observation_count: 4`, `eligible_history_observation_count: 7`, `scoped_observation_count: 11`, `active_fact_count: 5`.
- Exactly **1** item: `DR-005` on systolic BP `146 → 158 mmHg` (delta `12 > 10`), `trust_basis: "self_reported"`, `stored_lineage_proved: false`. Diastolic (`+4 ≤ 8`), HR (`+4 ≤ 15`) and glucose (`98 → 104`, `+6 ≤ 40`, mixed trust) stay below the synthetic deltas; no exclusions.

**DR-006 defense-in-depth truth (verified against real producers):**
1. **P3 R03 + F0/F1 (normal reachable path):** verifying a second same-day verified PDF with a disagreeing value opens blocking `VI-006` (`source_conflict_at_intake`), refuses promotion of a contradicting `Observation`, and `POST /runs` returns `409 E_UNVERIFIED_FACT`; mutating stored observations after F0/F1 invalidates persisted F1 gate evidence (`No current persisted F1 gate evidence is available`) or halts F1 (`selected_observation_inadmissible`), where `demo_review.execution_status` is `"not_executed"`.
2. **T12 boundary (`_review_rules`):** if RB2 ever evaluates a stored-proved DR-006 conflict, `demo_review` returns `"denied"` (`denial_reason: "dr006_persistence_not_authorized"`, `items: []`, `counts_by_rule: {}`), the graph fails closed as `failed_terminal` with no draft/approval/task, and `POST /decision` returns `409 E_RUN_NOT_PAUSED`.

---

## 4. Three synthetic demo walkthroughs

| Case | Patient | Document fixture (generated by `scripts/python/generate_p3_fixtures.py` → PDF) | Flow |
|---|---|---|---|
| **A — Verified stable** | `DEMO-A-001` (`11111111-…-111111111111`) | `report_a_clean.txt` (Hemoglobin 13.4 g/dL — verified but outside `map-1.0.0`, so document-only) | Upload PDF as **patient** (`demo_patient_a`) → doctor verifies all 5 facts via `POST /verify` → `GET readiness` (`selectable: true`) → `POST /runs` with doc + `default_observation_ids` → `awaiting_decision` with exact deltas (systolic `120 → 121` `"+1"`, diastolic `79 → 80` `"+1"`, heart rate `74 → 73` `"-1"`, all `self_reported`) and `demo_review.execution_status: "executed"` with **0 items** (all deltas within synthetic parameters; newest readings 9 days old) → `POST /decision` (`approve`) → `completed` + 1 in-app task; patient sees task & approved summary |
| **B — Changed measurements** | `DEMO-B-001` (`22222222-…-222222222222`) | `report_b_glucose.txt` (Fasting glucose 104 mg/dL, 2026-11-02) | Verify document facts → creates 1 `doctor_verified` glucose observation → `POST /runs` selecting the verified doc + latest systolic/diastolic/HR/glucose observations → `evidence.comparisons` shows systolic `146 → 158` (`delta: "12"`, `trust_basis: "self_reported"`) and glucose `98 → 104` (`trust_basis: "mixed"`) → `demo_review.execution_status: "executed"` with **1× `DR-005`** (systolic +12 mmHg > 10, `self_reported`) → draft cites those exact observation IDs with `(self-reported)` wording → doctor approves or edits (or rejects → 0 tasks) |
| **C — Unclear / unverified document** | `DEMO-C-001` (`33333333-…-333333333333`) | `report_c_ambiguous.txt` (`Report date: 03/11/2026`, `Value: 1O5`, no unit on value) | Upload PDF → P3 `GET /extraction` shows pending facts with confusable/ambiguous `quality_flags`; `GET readiness` shows `selectable: false` + `blocking_reasons: ["active_fact_unverified", "document_not_verified"]` → `POST /runs` → **`409 E_UNVERIFIED_FACT`**, zero runs/drafts/tasks → optional correction demo: doctor corrects date `2026-11-03` and value `105` / unit `mg/dL` via `POST /verify`, verifies `test_name` → re-run `POST /runs` with a **new** `Idempotency-Key` → proceeds normally |

---

## 5. Exact backend startup, seed and local model steps (verified against source on this branch)

Requires Python 3.12 (`requires-python = ">=3.12,<3.13"`). Run from the repository root.
`DATABASE_URL` and `DEMO_WORKFLOW_DATABASE_URL` default to `<repo>/data/runtime/app.db` and `<repo>/data/runtime/demo_workflow.db` (`backend/app/core/config.py`). **Guards verified in source:**
- `app.services.seed` exits `2` unless `DEMO_MODE=true` and `DEMO_SEED_PASSWORD` are set (env or `.env`), and requires Alembic `upgrade head` first.
- `scripts/python/setup_demo_workflow.py` exits `2` unless `settings.demo_workflow_active` is true (`APP_ENV` in `{local, test}` **and** `DEMO_MODE=true` **and** `DEMO_WORKFLOW_ENABLED=true`), printing `Refusing: set DEMO_MODE=true, DEMO_WORKFLOW_ENABLED=true and APP_ENV=local (or APP_ENV=test in tests) before running demo setup.` It reads `--password`, else `DEMO_SEED_PASSWORD`, else prompts interactively via `getpass`.
- Verification provenance: the §5.2 CLI chain (migrate → seed → refusal without `DEMO_WORKFLOW_ENABLED` → full setup) was executed against disposable SQLite DBs in CI/Linux; §5.1 PowerShell commands were cross-checked line-by-line against `scripts/powershell/{_common,setup,start,stop}.ps1`, `backend/app/core/config.py`, `backend/app/services/seed.py` and `scripts/python/setup_demo_workflow.py` (not executed on a Windows host here).
- `Settings` reads `<repo>/.env` automatically; exporting the variables in your terminal as below works even without editing `.env` (and child processes such as `start.ps1` inherit them).

### 5.1 Windows PowerShell (copy-paste)

```powershell
# 1) Install locked backend dependencies (or run: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\setup.ps1 -SkipDatabase -SkipFrontend)
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --no-deps -r requirements\requirements-dev.lock
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .

# 2) Enable the isolated demo workflow for this session (also add these to .env if desired):
$env:APP_ENV = 'local'
$env:DEMO_MODE = 'true'
$env:DEMO_WORKFLOW_ENABLED = 'true'
$env:PYTHONPATH = 'backend'
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:LLM_FALLBACK_ENABLED = 'true'
$env:DEMO_SEED_PASSWORD = '<choose-a-local-demo-password>'   # never commit; replace before running

# 3) Migrate 0001..0008 + seed demo accounts + upload/extract/verify synthetic Cases A, B, C:
.\.venv\Scripts\python.exe -m alembic -c backend\migrations\alembic.ini upgrade head
.\.venv\Scripts\python.exe -m app.services.seed
.\.venv\Scripts\python.exe scripts\python\setup_demo_workflow.py

# 4) Optional local model (skip to use the honest deterministic template fallback):
ollama pull qwen2.5:3b-instruct
$env:OLLAMA_MODEL = 'qwen2.5:3b-instruct'   # leave unset/empty to force deterministic fallback

# 5a) Backend only on loopback (Arena 10 Vite proxies /api -> http://127.0.0.1:8000):
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 5b) OR start backend + frontend together from repo root (requires step 1-3 above + frontend npm install):
#     powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\start.ps1
#     Stop later with: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\stop.ps1
```

### 5.2 Linux / macOS bash (copy-paste)

```bash
# 1) Install locked backend dependencies:
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes --no-deps -r requirements/requirements-dev.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e .

# 2) Enable the isolated demo workflow (password is NEVER committed):
export APP_ENV=local DEMO_MODE=true DEMO_WORKFLOW_ENABLED=true PYTHONPATH=backend
export OLLAMA_BASE_URL=http://127.0.0.1:11434 LLM_FALLBACK_ENABLED=true
export DEMO_SEED_PASSWORD='<choose-a-local-demo-password>'

# 3) Migrate 0001..0008 + seed accounts + upload/extract/verify synthetic Cases A, B, C:
.venv/bin/python -m alembic -c backend/migrations/alembic.ini upgrade head
.venv/bin/python -m app.services.seed
.venv/bin/python scripts/python/setup_demo_workflow.py

# 4) Optional local model (skip to use the honest deterministic template fallback):
ollama pull qwen2.5:3b-instruct
export OLLAMA_MODEL=qwen2.5:3b-instruct

# 5) Single-process backend on loopback (Arena 10 Vite proxies /api -> 127.0.0.1:8000):
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- `setup_demo_workflow.py` is idempotent: re-running reuses identical uploads (`duplicate_reused: true`), creates zero duplicate facts or check-ins, and leaves Case C unverified.
- Run uvicorn as **one process** (`--workers 1`, default). LangGraph checkpoints live in process memory; `awaiting_decision` runs re-seed `clinician_approval` from `data/runtime/demo_workflow.db` if the process restarts, but multi-worker concurrency is not supported.
- `POST /api/v1/demo/reset` refuses with `409 E_DEMO_RESET_BLOCKED` once any run exists (accepted B5 guard). To start completely fresh, stop the server, remove `data/runtime/app.db`, `data/runtime/demo_workflow.db` and `data/runtime/uploads/`, and repeat step 3.
- `GET /health` reports `ollama: "not_configured"` when `OLLAMA_MODEL` is unset, `"ok"` when `/api/tags` lists the exact tag, and `"unavailable"` otherwise — liveness stays `"ok"` as long as `app.db` is reachable.
