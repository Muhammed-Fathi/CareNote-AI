# Phase 5 — Agent Workflow (LangGraph)

**Status:** IN_REVIEW — P5-S0 contract reconciliation and typed shared state only; **NOT ACCEPTED**  
**Owner kickoff / tracking:** [Issue #14](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/issues/14) — **OPEN**  
**Start date:** 2026-11-23  
**Baseline:** `main` at `121e1dbe8580d3d3da19c4c66d2391096d59bc52` (owner-merged PR #46; merged-main CI [#45268774759](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45268774759) SUCCESS)  
**Safety:** ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.

## 1. Phase contract and planned stages

This is **P5 only**, and inside P5 only **S0** is authorized so far. Primary sources: `MASTER_PLAN.md` §5 P5, `MVP_SPEC.md` REQ-AGENT-*, `STATE_AND_GRAPH_CONTRACT.md`, `TOOL_CONTRACTS.md` §3.4–§3.7, `LLM_ADAPTER.md`, `ADR-0006`. P4 is `CONDITIONALLY_ACCEPTED_SYNTHETIC`; that acceptance does **not** authorize P5 execution, runtime policy activation or any merge.

- **P5-S0 (this PR):** contract reconciliation (§4 A–F) plus executable typed shared-state models with schema tests. Pure data. No graph, no checkpoint, no LLM, no API, no task, no notification.
- **P5-S1 (later):** tool adapters over the S0 types. No new free-text fields, no trust promotion, no widening of the state.
- **P5-S2 (later):** orchestrator + N2 verification gate + checkpoint *wiring*. App DB authoritative; checkpoint is replay material only.
- **P5-S3 (later):** LLM adapter, fallback, validation and grounding.
- **P5-S4 (later):** N6 interrupt/resume + restart reconciliation. Corrected source identity ⇒ **new run**, never an in-place resume over a sealed evaluation.
- **P5-S5 (later):** gold summaries + benchmark.

Each later slice requires its own branch, its own exact path allowlist, exact-head CI, the owner's Windows gate and the owner's merge. **P5-S1 is NOT started.**

## 2. This PR — exact scope

| File | Change |
|---|---|
| `backend/app/agents/__init__.py` | **New.** Package docstring; `__all__ = ["state"]`. No imports beyond `state`. |
| `backend/app/agents/state.py` | **New.** Pydantic v2 typed shared state: strict base, primitive aliases, 26 closed enums, 32 models, pure helpers, cross-field invariants. No I/O, no side effects, no service/graph/LLM/API import. |
| `backend/tests/p5/test_p5_state.py` | **New.** 124 collected tests across matrix M01–M20. |
| `docs/phase-reports/P5_S0_TYPED_STATE_IMPLEMENTATION_REVIEW_20261123.md` | **New.** Full §4 A–F reconciliation matrix, invariants, verification log, 14 owner decisions, S1/S2/S4/S5 requirements, safety-boundary review. |
| `docs/phase-reports/PHASE_5_REPORT.md` | **New.** This staged scope and honest test/remaining-work record. |
| `docs/roadmap/PHASE_PROGRESS.md` | **Existing, append-only.** One new section; zero deletions. |

**No other path changes.** No dependency change (no `langgraph` install), no migration, no F0/F1/F2/P4 service or schema change, no route, no UI, no CI change, no P3 handoff edit.

## 3. Verification — label evidence correctly

Local interpreter: **CPython 3.11.2** (disclosed deviation from the CI baseline of 3.12; no retry attempted). Libraries: pydantic 2.14.3, pytest 9.2.0, sqlalchemy 2.1.8, alembic 1.20.1, PyYAML 6.0.3, ruff 0.17.5.

- **Executed locally:** focused P5-S0 **124 passed / 0 failed / 0 skipped** (0.77 s). P5 + safety + OpenAPI **206 passed**. P5 + P4 + API regression **604 passed**. Ruff lint **All checks passed**; Ruff format **149 files already formatted**. Alembic smoke **PASS** (upgrade → downgrade base → upgrade; head `0008_p4_rb3_review_persistence`). OpenAPI **PASS (17 paths / 18 operations, 43 schemas)**.
- **Executed locally, with expected failures:** full backend **2 failed, 1418 passed** in 268.65 s. Both failures are *guards colliding with the authorized scope*, and **neither was weakened**:
  1. `backend/tests/p2/test_p2_scope_guards.py::test_no_later_phase_module_exists` — the P2 guard asserts `backend/app/agents/` must not exist, while P5-S0 was authorized to create exactly that package. **New conflict, blocking owner decision D-14.**
  2. `backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` — the collection guard; the collection moved **1294 → 1420** with P3 unchanged at **443**. The handoff note is not an authorized path. **Owner decision D-09.**
- **Executed locally:** collection measurement. Current **1420** total / **443** P3 / **183** P5. Base, re-measured in a detached worktree at `121e1dbe…`: **1294** / **443** / **59**. Delta = **+126** = 124 new P5-S0 tests + 2 new parametrized `test_application_modules_are_typed` cases (which pass).
- **Exact-head GitHub Actions at `e70d2ea9b5cc6446e06f336b40e83bdc3df73052`** (push [#45277330559](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45277330559), pull_request [#45277408623](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45277408623)): both COMPLETED / **FAILURE**, confined to one step. **Frontend (Node 22) SUCCESS** in both. Backend (Python 3.12): Ruff lint **SUCCESS**, Ruff format check **SUCCESS**, **Backend tests FAILURE**; Alembic smoke, OpenAPI and scanner **SKIPPED — not reached**. The failing-test identity was **not read from the CI log** (the logs endpoint redirects to a blob host outside the sandbox egress allowlist); it is **inferred** from the byte-identical local run at the same clean tree, where exactly those two guard tests fail and nothing else does. **This is not a green run and is not presented as one.** A green exact-head run requires an owner decision on D-14 and D-09.
- **Not executed locally:** Windows PowerShell / `test_all.ps1` (owner laptop only — **no Windows claim is made**); any LangGraph, Ollama, LLM, GPU or browser check (not applicable to this slice); frontend build (read from CI only).
- **Not run by design:** no graph, checkpoint, interrupt, resume, tool adapter or model execution exists in this slice, so none was exercised.

## 4. Safety, correctness and residual risks

- **No runtime capability.** `state.py` is imported by tests only. No service, route, migration, task, notification or model runtime imports it; nothing outside the test suite constructs `SharedGraphState`.
- **Serialized state authorizes nothing.** Honesty literals are `Literal` types: `policy_status="unapproved"`, `runtime_policy_activated=False`, `runtime_evaluable=False`, `demo_only=True`, `not_for_clinical_use=True`. No JSON or Python input can set them otherwise (asserted by M17).
- **Strictness is real but not a security boundary.** `extra="forbid"`, `strict=True`, `frozen=True` reject unknown fields and unsafe coercions in every input path *except* `model_copy(update=...)`, which bypasses validation by Pydantic design. This is documented and covered by two tests that re-validate and catch the forgery. **Frozen/private does not establish authority** — see D-08.
- **Known residual risks:** (i) D-14 blocks a green suite; (ii) D-09 blocks the collection guard; (iii) D-01/D-02/D-03/D-04/D-05/D-06 are contract ambiguities resolved provisionally and reversible; (iv) D-07 means a JSON *number* is accepted for an exact decimal field; (v) no runtime authorization check exists yet — the schema only *represents* one.

## 5. Owner review checklist

- [ ] Decide **D-14** (P2 scope guard vs the authorized `backend/app/agents/` package) — blocking.
- [ ] Decide **D-09** (append-only collection note `1420 / 443` to `PHASE_3_WINDOWS_ACCEPTANCE.md`) — separate authorization required.
- [ ] Confirm or revise **D-01 … D-13** in the S0 review §6.
- [ ] Independent engineering review of `state.py` and the test matrix.
- [ ] Exact-head CI green (except the two documented guard collisions, if D-14/D-09 are not yet decided).
- [ ] Owner Windows verification of this slice.
- [ ] Only then: owner merge decision. **No agent merge, no auto-merge, no direct `main` edit, no self-approval.**

## 6. Open questions

See S0 review §6 (D-01 … D-14) and §7 (requirements recorded for S1/S2/S4/S5). Issue #14 stays **OPEN**.

---

## 7. Round 2 — independent-review closure recorded (2026-11-24)

- **Authorization.** Owner comment [`7122838674`](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/47#issuecomment-7122838674) (`OWNER`, `2026-11-24T05:19:23Z`, reviewed HEAD `f6394f1c6e670562dae74bafef5190c396c629d2`) authorized exactly two bounded compatibility exceptions: **D-14** (P2 scope guard, exact-path allowlist for `backend/app/agents/__init__.py` and `backend/app/agents/state.py`) and **D-09** (append-only collection pairing in `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md`). Both were recorded in `PHASE_PROGRESS.md` **before** the exceptional paths were edited, as the comment requires. No P3/P4 authorization was reused, and no other path was touched.
- **D-09 pairing changed, so fresh authorization was obtained first.** The verified comment authorizes `**1420 collected**, of which **443** are the P3 suite`, but the Round-2 rewrite moved the whole-backend collection to **1447** (S0 tests 124 → 150, plus the D-14 rejection test and the parametrized typing cases now covering the two authorized agent modules; P3 unchanged at 443, nothing deleted). Per the comment's own condition, the handoff was not edited until the owner authorized the new pairing **1447 / 443** in session; that authorization is recorded with its channel disclosed (working-session reply, not a new signed comment).
- **R01–R07 closed in the two S0 source paths** and evidenced by named tests in the S0 review §10.1: field-specific UUID primitives and documented projection sources (R01); RB3 first-call/replay arithmetic, durable bounds and deduplicated merged exclusions (R02); issue-decided HALT, precedence and exact semantic issue binding across three distinct id spaces (R03); `as_tuple()` serialization with an explicit local decimal context and `InvalidOperation` converted to a validation error (R04); re-derived `trust_basis`, typed window labels and full comparison binding (R05); lifecycle/approval invariants with sealed-evaluation and denied-persistence kept separate from completion (R06); producer-aligned bounds, unknown-member rejection and JSON-text revalidation (R07).
- **Producer compatibility is executed, not asserted.** `test_r01_genuine_stored_run_projects_every_accepted_producer` drives the real F0 → F1 → F2 → RB3 services and projects every genuine receipt into the S0 models, pinning the facts that contradicted earlier assumptions (no `gate_evaluation_id` on the F1 receipt, no `history_policy` or values on `ComparisonV2`, no validation/verifier on `ObservationV2`, ids only on the F0 receipt, UUIDv5 observations with a UUIDv4 run, and a genuine replay returning zero persisted items with unchanged evaluation and audit identity).
- **Executed (Linux CPython 3.11.2 — disclosed deviation from CI 3.12; no Windows execution and no Windows claim):** focused S0 **150 passed**; P5 **209**; P2 guards **282**; P3 **443**; P4 green; **full backend 1447 passed / 0 failed** in 258 s; Ruff lint and format PASS (149 files); Alembic smoke PASS at head `0008_p4_rb3_review_persistence`; OpenAPI PASS (17/18/43); repository scan PASS (303 tracked files). Collection **1447 / 443 / 209**.
- **Changed paths (five, all inside the authorized set):** `backend/app/agents/state.py`, `backend/tests/p5/test_p5_state.py`, `backend/tests/p2/test_p2_scope_guards.py` (D-14), `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` (D-09, append-only), `docs/roadmap/PHASE_PROGRESS.md` (append-only), plus the append-only Round-2 sections in this report and in the S0 review.
- **Status preserved:** P5 **IN_REVIEW / NOT ACCEPTED**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. No P5-S1 work. PR #47 stays **OPEN / DRAFT / NOT MERGED**; no agent merge, auto-merge, direct main edit or self-approval. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

---

## 8. Round 3 — targeted independent-review corrections recorded (2026-11-24)

- **Scope:** targeted corrections on top of `bf16bf3b07189b7311de363bf26d88082c928d59`, not a rewrite. `backend/app/agents/state.py` edited in place, existing tests strengthened, new tests added; no accepted Round-2 behaviour removed and no case deleted to preserve a count. No F0/F1/F2/RB* service, schema, migration, policy, fixture, OpenAPI route or CI change.
- **R2-01 (Windows portability + D-14 preservation):** `_stray_agent_modules()` reports canonical POSIX relative paths, so a Windows run reports `agents/state.py` and never a backslash path; the extraction-module scope assertion was restored to `test_no_later_phase_module_exists` where it originally lived; the exact two-file allowlist is unchanged and no directory-wide exception exists. Rejection of top-level and nested agent modules is proven with a platform-independent assertion.
- **R2-02 (admissibility):** `ObservationView.admissible` mirrors `monitoring.admissibility_reason` — `OK` and `OK_WITH_WARNING` are admissible, `REJECTED` is not. A warning is neither promoted nor hidden: `validation` and `trust_level` keep their stored values.
- **R2-03 (comparison binding):** a comparable delta is always validated against the **resolved** rows, so omitted optional projections cannot hide a wrong delta; selected-current roles are bound to the immutable manifest even without an F2 reference; a baseline must lie inside its **labelled** window (F2 365 days, RB1 90 days); a no-baseline row cannot claim `comparable`. The validator deliberately does **not** claim latest-prior correctness — that selection belongs to the authoritative service.
- **R2-04 (typed trace):** new `TraceGateIssue` carries blocker identity only and has no message field; `GateDetail.from_gate_evaluation()` derives the trace from a gate outcome and refuses to fabricate `proceed`/`halt` for `unavailable`; `GateIssueRef` keeps the canonical rendered message as the gate/evidence reference; the latest gate event mirrors the current evaluation while earlier events remain historical, with the association recorded as an S2 obligation. Free text is rejected by a **recursive** walk over every serialized nested payload, with a negative control.
- **R2-05 (layered exclusions):** `l3_merged` must equal the canonical deduplicated union of l1 and l2, `excluded_evidence` must equal `l3_merged` exactly, l1/l2 must be canonically ordered, and l0 stays outside the merge. Equal-length contradictory lists are now rejected, while first-write and zero-total replay arithmetic are preserved.
- **R2-06 (structural consistency):** extracted and verified projections must agree on normalized value, unit, patient scope, verifier and decision time; contradictory provenance document identities are rejected; F1 and F2 historical VI-002 identities are bound; the sealed evaluation's gate identity is checked directly against the F2 identity while an **absent** F1 row id stays absent rather than becoming a contradiction.
- **R2-07 (producer compatibility):** the integration test now loads genuine F0 manifest rows, resolves real comparison baselines, projects the actual comparisons and history exclusions, assembles the complete state, round-trips and fully revalidates it, assembles the exact replay state, and asserts the projected collections equal the producer outputs. It exercises eligible `ok_with_warning` behaviour using genuine accepted synthetic producer evidence (baseline `delta = -29.0`), and explicitly does **not** claim that RB3 review items or evidence links are represented.
- **Authorization:** D-14 under comment [`7122838674`](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/47#issuecomment-7122838674); D-09 re-authorized in session for the changed pairing `**1466 collected**, of which **443** are the P3 suite` (was 1447/443; +19 P5-S0 tests, P3 and P2 unchanged, nothing deleted), recorded in `PHASE_PROGRESS.md` before the append-only handoff edit.
- **Executed (Linux CPython 3.11.2 — disclosed deviation from CI 3.12; no Windows execution and no Windows claim):** focused S0 **169 passed**; P5 **228**; P2 **282**; P3 **443**; P4 green; **full backend 1466 passed / 0 failed** in 237 s; Ruff lint+format PASS (149 files); Alembic PASS at `0008`; OpenAPI PASS (17/18/43); scan PASS (303 tracked files). Collection **1466 / 443 / 228**.
- **Changed paths (six, all inside the authorized set):** `backend/app/agents/state.py`, `backend/tests/p5/test_p5_state.py`, `backend/tests/p2/test_p2_scope_guards.py` (D-14 only), `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` (D-09, append-only), `docs/roadmap/PHASE_PROGRESS.md` (append-only), plus the append-only Round-3 sections in this report and in the S0 review.
- **Status preserved:** P5 **IN_REVIEW / NOT ACCEPTED**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. No graph, tool adapter, checkpoint, LLM, API, UI, approval execution, task or notification; no P5-S1 work. PR #47 stays **OPEN / DRAFT / NOT MERGED**; no agent merge, auto-merge, direct main edit or self-approval. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

---

## 9. Final narrow contract correction recorded (2026-11-24)

- **Scope:** two narrow corrections on top of `af11965f4a3c11ea709866e9c9a94d9e6400ced8`, inside the same authorized paths. No state-module rewrite, no P4 service reopened, no OpenAPI, database or F1 change.
- **Normative `GateDetail` restored (supersedes §8 R2-04):** the trace carries exactly `kind`, `decision`, `blocking_fact_count` and `issue_types`, matching `GateEventDetail` in `docs/contracts/openapi.phase0.yaml` and `GateDetail` in `STATE_AND_GRAPH_CONTRACT.md`. The non-normative `TraceGateIssue` payload was **removed**; `issue_types` is the closed `VI-001…VI-006` enum, unique and canonically ordered, derived from the actual `GateEvaluationRef`. Full blocker identities and rendered messages stay on `GateEvaluationRef`, and no arbitrary reason-code text is serialized in the trace. A document-only HALT with zero blocking facts is preserved, `from_gate_evaluation()` never fabricates `proceed`/`halt` for `unavailable`, and the historical-event association plus `unavailable` routing remain explicitly assigned to S2.
- **Closed vocabulary, not a token regex:** `issue_types` is an enum list, so a string that merely matches a machine-token pattern is rejected. The recursive trace test now asserts membership in the **actual** closed vocabularies rather than a regex, and a separate test rejects eight unexpected nested payloads (including `issues`, nested objects, `message`, `reason_code`, `VI-999`, duplicates and non-canonical order).
- **Temporal structural eligibility finished:** selected-current and comparison current/baseline rows must not be measured beyond `as_of_utc + MAX_FUTURE_SKEW_MINUTES`, mirroring `monitoring.admissibility_reason`. The allowance is pinned at 5 minutes and drift-checked against `app.core.clock`, so it is the accepted boundary and not a new policy parameter. Only the upper bound is enforced; the baseline rule is defence in depth because a baseline must precede its current; and structural eligibility selects nothing and authorizes nothing.
- **Reporting fidelity:** §8's genuine Round-3 integration evidence and its explicitly limited projection scope are preserved unchanged. RB3 review items and evidence links remain counted by the sealed receipt but are **not** projected as state collections, and the integration test asserts that rather than implying completeness. The stale Round-3 description of `GateDetail` is corrected in the S0 review §12 and here, append-only.
- **D-09:** collection moved 1466 → **1470** (+4 tests, P3 unchanged at 443, nothing deleted); fresh owner authorization was obtained in session and recorded in `PHASE_PROGRESS.md` before the append-only handoff edit. The legacy guard was not modified and is green afterwards.
- **Executed (Linux CPython 3.11.2 — disclosed deviation from CI 3.12; no Windows execution and no Windows claim):** focused S0 **173 passed**; P5 **232**; P2 **282**; P3 **443**; P4 green; **full backend 1470 passed / 0 failed**; Ruff lint+format PASS (149 files); Alembic PASS at `0008`; OpenAPI PASS (17/18/43); scan PASS (303 tracked files). Collection **1470 / 443 / 232**.
- **Changed paths (six, all inside the authorized set):** `backend/app/agents/state.py`, `backend/tests/p5/test_p5_state.py`, `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` (D-09, append-only), `docs/roadmap/PHASE_PROGRESS.md` (append-only), plus the append-only sections in this report and in the S0 review.
- **Status preserved:** P5-S0 **IN_REVIEW pending independent verification and actual owner Windows acceptance**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. No P5-S1 implementation, runtime activation, graph, tools, checkpoint, LLM, API, task or notification work. PR #47 stays **OPEN / DRAFT / NOT MERGED**; no agent merge, auto-merge, direct main edit or self-approval. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

---

## 10. Windows UTF-8 portability fix recorded (2026-11-24)

- **Owner Windows verification at exact HEAD `5831c44557a48d7e03781fe3871f2241b4aa2f89` — failed run, recorded honestly:** setup exit code 0; quality gate **PASS 11 / FAIL 1 / SKIPPED 1**; duration **774.5 s**; **backend pytest failed** while all other mandatory gates passed; optional Playwright smoke skipped; frontend **13 tests passed**; scanner **PASS** over 303 tracked files. Failing test: `backend/tests/p5/test_p5_state.py::test_m20_state_source_has_no_runtime_or_io_imports_or_calls`, with `UnicodeDecodeError: 'charmap' codec can't decode byte 0x90 in position 37394`. **No Windows acceptance is claimed.**
- **Root cause:** `Path.read_text()` without an `encoding` argument decodes with the platform default, which is **cp1252** on the owner's Windows environment instead of UTF-8. `state.py` is UTF-8 source with non-ASCII punctuation, and cp1252 cannot decode byte `0x90`.
- **Correction (test file only):** all six implicit reads now use `read_text(encoding="utf-8")` at lines 1359, 1562, 1991, 2301, 3158 and 3171. The audit of the rest of the S0 test file found one equivalent assumption — `subprocess.run(..., text=True)` at lines 1979–1984 — which now passes `encoding="utf-8"`; its child prints ASCII only, so behaviour is unchanged. Every assertion and test case is preserved; no Unicode character was removed, no decoding error is suppressed, no test is skipped, and `PYTHONUTF8` / `PYTHONIOENCODING` are not used.
- **Encoding evidence:** explicit cp1252 decoding of `state.py` reproduces `UnicodeDecodeError ... byte 0x90 in position 36506`; the byte is the tail of the UTF-8 sequence for `←` (U+2190). With the owner's CRLF checkout, `36506 + 888 = 37394`, the exact reported position, so the reproduction is byte-for-byte the owner's failure. All six reads succeed with UTF-8, and the other three non-ASCII files show that cp1252 would otherwise produce silent mojibake rather than an error (54,609 / 5,882 / 50,132 differing characters).
- **Re-verification (Linux CPython 3.11.2 — disclosed deviation from CI 3.12; no Windows execution):** focused S0 **173 passed**; P5 **232**; P2 **282**; P3 **443**; **full backend 1470 passed / 0 failed** (242 s); Ruff lint+format PASS (149 files); Alembic PASS at `0008`; OpenAPI PASS (17/18/43); scan PASS (303 tracked files). **Collection unchanged: 1470 / 443 / 232, focused S0 173**, so no handoff edit was needed or made.
- **Scope and status:** only `backend/tests/p5/test_p5_state.py` and these append-only reports changed. No production code, dependency, architecture or feature change. P5-S0 remains **IN_REVIEW pending independent verification and actual owner Windows re-verification**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. PR #47 stays **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, direct main edit or self-approval. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

---

## 11. Owner Windows verification PASS and bounded acceptance recorded (2026-11-24)

- **Owner comment verified live:** marker `OWNER-ACCEPT-P5-S0-BOUNDED-TYPED-STATE`, comment id `7141020839`, author `Muhammed-Fathi` with `author_association` **OWNER**, created `2026-11-24T18:41:53Z` and never edited, naming exact SHA `34336512ce299d468d058bd10d928d1541541dab` — equal to the PR head at verification time.
- **Owner Windows verification — PASS at exact HEAD `3433651`:** Windows PowerShell **5.1.22621.4249**, Python **3.12.9**, Node.js **v24.15.0**, npm **11.17.0**; expected HEAD = final HEAD (exact match); UTF-8 regression test **PASS**; `test_all.ps1` exit code **0**; mandatory gates **12 PASS / 0 FAIL**; optional Playwright **1 SKIPPED**; duration **833.9 seconds**; working tree changes **0**. This is the owner's own run; the agent did not execute it and makes no independent Windows claim beyond recording the owner's report.
- **Earlier failed run preserved:** §10 is unchanged. The first Windows run at `5831c44557a48d7e03781fe3871f2241b4aa2f89` failed with PASS 11 / FAIL 1 / SKIPPED 1 in 774.5 s on `UnicodeDecodeError ... byte 0x90 in position 37394`, caused by platform-default cp1252 decoding of UTF-8 source. The root-cause evidence and the six-call `read_text(encoding="utf-8")` correction are preserved verbatim; the passing run above is the re-verification of that correction.
- **Bounded acceptance:** the owner accepts the bounded P5-S0 typed-state implementation and its associated test evidence, subject to final append-only closure documentation, exact-head CI verification and owner-controlled merge. The acceptance does **not** authorize runtime policy activation, graph execution, tool adapters, checkpoints, LLM integration, clinical use, medical authorization, API/UI work, tasks, notifications or P5-S1 implementation, and none of those is claimed.
- **Closure scope:** documentation-only, append-only, in this report, the S0 review and the roadmap. No code, test, dependency, migration, policy, workflow or P3-handoff change. All application and test blobs remain identical to the Windows-tested HEAD `3433651`.
- **Status:** P5-S0 **owner-accepted within the bounded scope**; PR #47 **OPEN / DRAFT / NOT MERGED** pending independent verification and owner-controlled merge. Issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

---

## 12. P5-S1 bounded read-only tool adapters delivered (2026-11-24)

- **Owner authorization (in-session, 2026-11-24):** exactly three narrowed read-only adapters — `read_verified_facts`, `read_observations`, `compare_observations` — plus the D-15 scope-guard decision. The authorization records that this covers narrowed S1 internal projection semantics, **not** the broader `TOOL_CONTRACTS.md` §3.4–3.5 signatures. Seven tools are deferred with **no stubs**: `validate_structured_fields`, `get_document_pages`, `extract_document`, `evaluate_demo_review_rules`, `draft_grounded_summary`, `create_in_app_task`, `list_due_tasks`.
- **New module `backend/app/agents/tools.py` (ASCII-only):** frozen `ToolContext` with six trusted fields only (`db`, `principal`, `run_id`, `node`, `validation_clock`, `upload_root`); structural `assert_tool_allowed` over the frozen S0 `NODE_TOOLS`; discriminated `ToolResult[T]` envelope; closed 5-code / 13-reason error vocabulary; bounded `ToolAuditMetadata`. No caller can supply a patient id, document id, baseline, lookback, trust label or fact list — the context type has no such field and each adapter accepts only `ctx`.
- **Bridge contract honoured:** the accepted F2 bridge needs a fresh clean session and performs its own `BEGIN IMMEDIATE` + rollback. The adapter checks `in_transaction / new / dirty / deleted` **before** calling it and returns `session_not_clean` rather than calling; its own read-only `Session.get` reconciliation happens only after the bridge has rolled back.
- **Fail-closed reconciliation:** every projected fact and observation is re-checked against its stored row for patient scope, document scope, selection membership and field equality; a pending fact is refused as `unverified_fact`; a stale or ineligible F1 gate yields `producer_not_evaluable` with no evidence; no partial payload is ever returned.
- **`read_observations` is labelled `f2_selected_only`** and returns the producer's exclusions one for one (asserted against the bridge's own `history_exclusions`); no full-history claim is made and no exclusion is dropped. `compare_observations` passes the F2 delta through unchanged, re-derives only `current_value` / `baseline_value` from bound stored rows, and never reselects, recalculates or converts units.
- **D-15 recorded (new, not retroactive):** `AUTHORIZED_AGENT_MODULE_PATHS == ("__init__.py", "state.py", "tools.py")` exactly, with an added test pinning the tuple. The rejection test now also proves that `tool_adapters.py`, `agent_tools.py`, `tools_v2.py`, `tools_extra.py`, `checkpoints.py`, `runtime.py` and a nested `tools/adapters.py` package are all still violations. No directory-wide exemption; no other P2 guard touched. Channel: owner statement in this Arena session on 2026-11-24.
- **Tests:** `backend/tests/p5/test_p5_s1_tools.py` (new, ASCII-only, **35 collected**) covers every node×tool pair, unauthorized direct calls, forged run identity and another doctor, cross-patient fact/observation, unselected document, empty and unverified facts, selected-only plus explicit exclusions, self-reported trust preservation, exact F2 delta (`-29`) and the `no_baseline` incomparable case, rejection of caller baselines/lookbacks, missing/stale/drifted producer evidence, dirty and invalid context, envelope and audit invariants, no DB writes, no socket, no runtime/egress import, and the absence of the seven deferred tools. The integration path drives the genuine F0 foundation → F1 gate → F2 bridge.
- **Executed (Linux CPython 3.11.2 — disclosed deviation from CI 3.12; Windows `test_all.ps1` not run, no Windows claim):** focused S1 **35 passed / 0 failed**; P5 **267**; P2 **284**; P3 **443**; **full backend 1506 passed / 1 failed** in ~234 s; Ruff lint+format PASS (151 files); Alembic smoke PASS at head `0008_p4_rb3_review_persistence`; OpenAPI PASS (17/18/43); repository scan PASS (305 tracked files).
- **The single failure is the collection guard, held for D-09:** collection moved **1470 → 1507** (+35 S1, +1 D-15 test, +1 parametrized typing case for `agents/tools.py`); P3 unchanged at **443**, P2 **282 → 284**, P5 **232 → 267**. `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` was **not** edited and the guard was not weakened; a fresh D-09 authorization for `**1507 collected**, of which **443** are the P3 suite` is required before that append-only note.
- **Changed paths (five, all inside the authorized set):** `backend/app/agents/tools.py` (new), `backend/tests/p5/test_p5_s1_tools.py` (new), `backend/tests/p2/test_p2_scope_guards.py` (D-15 only), `docs/phase-reports/P5_S1_TOOL_ADAPTERS_IMPLEMENTATION_REVIEW_20261124.md` (new), plus append-only sections in this report and `docs/roadmap/PHASE_PROGRESS.md`.
- **Status preserved:** P5 **IN_REVIEW / NOT ACCEPTED**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. No graph, checkpoint, LLM, runtime policy, HTTP route, DB write, audit row, trust promotion, medical decision, review-item persistence or task execution. No S2 work started. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

- **D-09 closure (2026-11-24, after §12 was written):** fresh owner authorization for `**1507 collected**, of which **443** are the P3 suite` was obtained in the working session, recorded in `docs/roadmap/PHASE_PROGRESS.md` before the edit, and the append-only collection note was added to `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md`. The guard was not modified and is **green** afterwards; the whole backend re-ran **1507 passed / 0 failed** in 243 s. This supersedes the "held for D-09" wording above.
- **Changed paths after closure (six, all inside the authorized set):** the five listed in §12 plus `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` (D-09, append-only).
- **Exact-head CI (2026-11-24):** draft PR [#48](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/48) at `08b457fb80bbf1c1150c3552444f52e4af49e7b7`, run [#45480318202](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45480318202) — **COMPLETED / SUCCESS**: Frontend (Node 22), Ruff lint, Ruff format, Backend tests, Alembic smoke, OpenAPI contract and repository scan all green. Read from the Actions API. No Windows execution; owner Windows acceptance outstanding. PR #48 **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, self-approval or S2 work.

---

## 13. P5-S1 targeted corrections recorded (2026-11-24)

- **Scope:** two targeted corrections at reviewed HEAD `1d4b0410fea43718a13f44a23f6eea8dbe4914cb`, inside the authorized paths only. No module rewrite, no S0 state, F0/F1/F2 service, schema, dependency, migration, OpenAPI, CI or P2-guard change. `state.py` and `agents/__init__.py` untouched.
- **S1-R1 (post-bridge transaction lifecycle):** the adapters ended the read transaction they opened with `ROLLBACK` in a `finally` — on success and on every error path. `COMMIT` is never used, the caller-owned session is never closed, and a session that was already dirty on entry is left untouched. `_evidence` now takes the single pre-computed cleanliness value instead of re-reading session state. Proven by a sequential same-context test over both `monitor_compare` adapters, an early-error test, a denied-call test, a `commit`-spy test, and a strengthened dirty-session test that proves the caller's pending write survives.
- **S1-R2 (complete stored-row reconciliation):** `compare_observations` now reconciles the stored current row's value, measure type, unit, timestamp, source, trust label and fact lineage against the F2 projection and takes both values from the same stored read; the baseline is checked for patient scope, identical measure/unit, strict temporal precedence, admissibility and the producer's trust-label derivation. `read_observations` re-applies the accepted `monitoring.admissibility_reason` predicate, so a selected row that became `rejected` or now exceeds the accepted 5-minute future-skew boundary is not returned as eligible. The F2 `delta` stays the output and is only cross-checked; the `f2-history-365d-v1` label and `no_baseline` semantics are preserved. Drift is produced by a real second session committing after the genuine bridge rolls back, not by a fabricated envelope. The residual authority limit (two independent reads; detectable drift fails closed) is documented rather than claimed away.
- **D-09:** collection moved 1507 → **1524** (+17 S1 tests; P3 unchanged at 443, P2 unchanged at 284, P5 267 → 284). Fresh owner authorization was obtained in session and recorded before the append-only handoff edit; the guard was not modified and is green afterwards.
- **Changed paths (five, all inside the authorized set):** `backend/app/agents/tools.py`, `backend/tests/p5/test_p5_s1_tools.py`, `docs/phase-reports/P5_S1_TOOL_ADAPTERS_IMPLEMENTATION_REVIEW_20261124.md`, `docs/phase-reports/PHASE_5_REPORT.md`, `docs/roadmap/PHASE_PROGRESS.md`, plus `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` (D-09, append-only).
- **Status preserved:** P5 **IN_REVIEW / NOT ACCEPTED**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. No S2 work, no runtime activation, no Windows acceptance claim. PR #48 **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, self-approval or main change. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**
- **Exact-head CI for the corrections (2026-11-24):** `8cb05d0` — push [#45649051373](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45649051373) and PR [#45649044112](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45649044112) both **SUCCESS** (Frontend, Ruff lint/format, Backend tests, Alembic smoke, OpenAPI, scanner). No Windows execution or Windows claim. PR #48 **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, self-approval, main change or S2 work.

---

## 14. P5-S1 S1-R3 baseline-window drift recorded (2026-11-24)

- **Scope:** one bounded correction at reviewed HEAD `567543186aab3ceed8b3b108001628b74d599c1d`, in `backend/app/agents/tools.py` and its test module only, plus append-only documentation. No F2 producer, S0 state, P2 guard, contract, dependency or migration change.
- **Correction:** `compare_observations` now re-validates the accepted F2 baseline window against the reconciled stored timestamps — `current - HISTORY_LOOKBACK_DAYS <= baseline < current` — importing the accepted `HISTORY_LOOKBACK_DAYS` (365) rather than introducing a new period. An out-of-window baseline fails closed with the existing `producer_evidence_inconsistent` error and no payload; the F2 delta, baseline identity, trust basis and `no_baseline` semantics are preserved, and the transaction-cleanup rollback still runs on the rejection path.
- **Proof:** the genuine F2 bridge runs, then a separate committed session moves the baseline to `2025-06-01` (earlier than the current, outside 365 days) → rejected with no open transaction; a baseline committed at exactly `current - 365 days` (`2025-11-01T09:00:00Z`) is still accepted with `delta == -29 == exact_delta(121, 150)` and the `f2-history-365d-v1` label intact; the exclusive upper bound is still rejected through the same window check.
- **D-09:** collection moved 1524 → **1526** (+2 S1 tests; P3 unchanged at 443, P2 unchanged at 284, P5 284 → 286). Fresh owner authorization obtained in session and recorded before the append-only handoff edit; the guard was not modified and is green afterwards.
- **Status preserved:** P5 **IN_REVIEW / NOT ACCEPTED**; issue #14 **OPEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; GOLD-EX-11 **FAIL / NOT PROVEN**; RB3-75..77 **deferred / NOT EXECUTED**; DR-006 persistence **prohibited**; runtime demo policy **not activated / unapproved**. No S2 work, no runtime activation, no Windows acceptance claim. PR #48 **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, self-approval or main change. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**
- **Exact-head CI for S1-R3 (2026-11-24):** `c2e5949` — push [#45663656115](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45663656115) and PR [#45663636268](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/45663636268) both **SUCCESS** (Frontend, Ruff lint/format, Backend tests, Alembic smoke, OpenAPI, scanner). No Windows execution or Windows claim. PR #48 **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, self-approval, main change or S2 work.

---

## 15. Owner Windows quality gate recorded for the bounded P5-S1 slice (2026-11-24)

- **Tested head:** `0bbd715640afe931d4b726e42738f0590580a96b` — PR #48 re-verified **OPEN / DRAFT** at exactly this SHA before the record was written. Evidence is the repository owner's report in the working session (no transcript file was present in the workspace; the agent did not execute Windows).
- **Environment:** Windows PowerShell 5.1, Python 3.12.9. **Result:** `P5-S1 WINDOWS QUALITY GATE: PASS` — **12 PASS, 0 FAIL, 1 SKIP**, 805.6 seconds. Setup, full `test_all.ps1`, backend pytest, frontend tests (13 passed), Ruff lint/format, Alembic smoke, OpenAPI, frontend typecheck/lint/build and the security scan all PASS; Playwright E2E **SKIPPED** (optional, not executed).
- **Collected vs executed:** the tree collects **1526** backend tests; on Windows backend pytest passed with **four skipped test cases** and no failures — **1522 passed, 4 skipped on Windows, not all 1526**. The skipped cases' identities were not specified in the report. The Linux 1526/0 result remains a separate agent-executed measurement.
- **Bounded scope:** this records the owner Windows gate for the **bounded P5-S1 slice only**; it does not authorize merging and does not accept the entire Phase 5. P5 **IN_REVIEW / NOT ACCEPTED**; issue #14 **OPEN**; PR #48 **OPEN / DRAFT / NOT MERGED**; no merge, auto-merge, self-approval, main change, S2 work, runtime activation or clinical use. All historical P3/Windows/OCR evidence is preserved; GOLD-EX-11 **FAIL / NOT PROVEN**; P4 **`CONDITIONALLY_ACCEPTED_SYNTHETIC`**; RB3-75..77 **deferred**; DR-006 **prohibited**; runtime demo policy **not activated**. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 16. P5-S1 Windows evidence provenance correction (2026-11-26)

This entry supersedes the Windows date and clarifies the count provenance in section 15.

The actual owner Windows quality-gate execution occurred on
**2026-11-25**, from **23:10:13 to 23:25:30 local Windows time**,
as recorded in the owner-supplied PowerShell transcript.

Windows-tested HEAD: `0bbd715640afe931d4b726e42738f0590580a96b`.

The earlier November 24 Windows execution date is superseded.
No separate owner-report timestamp is inferred.

The owner Windows result remains PASS: 12 mandatory gates passed,
zero failed gates and one optional Playwright gate skipped.

Independent review of the owner-supplied pytest progress output
counted 1522 success-dot markers and four skip markers, with no
failure or error markers. The count of 1522 passed and four skipped
is derived from those progress markers, not from a separately
printed pytest final summary. The skipped-test identities were
not established.

The whole-backend collection remains 1526, including 443 P3
tests. The historical Linux result of 1526 passed and zero failed
is a separate execution result. Neither the reviewer nor Arena
executed the owner Windows run.

Owner authorization: [comment 7185369709](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/48#issuecomment-7185369709).

This is an append-only evidence correction for the bounded
P5-S1 slice. No application or test change is authorized.
P5 remains IN_REVIEW / NOT ACCEPTED; issue #14 remains OPEN.
P4 remains CONDITIONALLY_ACCEPTED_SYNTHETIC.
GOLD-EX-11 remains FAIL / NOT PROVEN.
RB3-75 through RB3-77 remain DEFERRED / NOT EXECUTED.
DR-006 persistence remains PROHIBITED.
The runtime demo policy remains unapproved and inactive.
PR #48 remains OPEN / DRAFT / NOT MERGED.
No owner acceptance, merge or P5-S2 work is authorized.
ACADEMIC / SYNTHETIC DATA ONLY - NOT FOR CLINICAL USE.

## 17. P5-S2-A1 bounded dependency adoption implemented (2026-11-27)

- **Scope (exact five paths only):** `pyproject.toml`, `requirements/requirements.lock`, `requirements/requirements-dev.lock`, `docs/phase-reports/PHASE_5_REPORT.md` (this section, append-only), `docs/roadmap/PHASE_PROGRESS.md` (append-only authorization record). No application source, test, migration, CI, or other path changed. No LangGraph runtime import, graph implementation, runtime activation, LLM execution, task, notification, clinical rule, or external communication was added or executed.
- **Baseline identity (verified before any change):** repository `Muhammed-Fathi/AI-Doctor-FollowUp-Agent`; `origin/main` = `96589dd35df7e8b9ecc690f19f51105a570e1b69`; root tree `c27ae9c1574b96b149db839abf5d5b4c430dd8a7`; working tree clean with no staged or unexpected untracked files. Implementation branch is the Arena-assigned session branch `arena/14e106e4-ai-doctor-followup-agent` (branched from the exact baseline above), **not** the suggested `feat/p5-s2-a1-dependencies` name — Arena session tracking requires all work to stay on the assigned branch, so the separate-branch requirement is met in substance (separate from `main` and from PR #49's `feat/p5-s2-independent-proof-register` branch) but the branch name differs; this deviation is disclosed for owner/reviewer disposition. No existing branch or PR was overwritten; PR #49 was not modified.
- **Input artifact identity:** `P5_S2_A1_Exact_Candidate_B_Artifacts.txt`, 189156 bytes, SHA-256 `1b958fe1f2974eba57ce2617620adf5b035ca81c9a01e792be5b0da9782d62dc` (verified before use). `git apply --check` exit 0 against the exact attachment path; applied with `git apply` (exit 0). No manual copy, line-ending normalization, reconstruction, or re-resolution.
- **Resulting file identities (verified after apply):** `pyproject.toml` `4ef491232430a1910c3ed87f67fe127f9be7d32469d276fdca389f73a0875976`; `requirements/requirements.lock` `bf28103ffcc633bc5f20ca406639519376c2f37984bebe1d2fc8a511a90a7fd1`; `requirements/requirements-dev.lock` `bd77ba37b61fa37bf3c2d624f73aaa1c714ff384bbc5dd51d7bfe7c919efdc68`. All three match the reviewer-specified targets exactly.
- **Candidate B direct dependencies adopted (exact pins, rationale = independently reviewed A0 feasibility evidence):** `langgraph==1.2.24`, `langgraph-checkpoint==4.3.2`, `langgraph-checkpoint-sqlite==3.1.3`, `langchain-core==1.5.6`, `langsmith==0.11.2`, `urllib3==2.8.0`. These are dependency declarations only; no application code imports them (verified by grep: the only `langgraph` mentions under `backend/` are forbidden-import guard strings in tests). All 17 baseline direct pins are preserved with zero missing and zero version changes; runtime lock 26 → 55 pins and dev lock 39 → 67 pins with zero missing and zero version-changed baseline entries; hash lines and platform markers preserved. No re-resolution, upgrade, downgrade, or manual lockfile edit was performed.
- **Tested package-discovery correction (preserved exactly from the artifact):** `[tool.setuptools]` `packages = ["app"]` replaced with `[tool.setuptools.packages.find]` `where = ["backend"]`, `include = ["app*"]`, `namespaces = true`. This is the independently tested correction from A0 (corrected wheel package discovery and non-editable imports); the original uncorrected manifest is not the adoption target.
- **Previous owner/reviewer evidence (not re-executed here, referenced only):** Windows CPython 3.12.9 1522 passed / 4 skipped; Linux WSL2 CPython 3.12.16 1526 passed / 0 failed / 0 skipped; hash-required installs; installed-inventory verification (55/65 applicable pins); wheel discovery and non-editable imports; bounded LangGraph feasibility probes; Ruff lint/format; Alembic upgrade/downgrade/reupgrade; migration smoke; OpenAPI; repository scanner; OSV advisory review (67 candidate pins, zero affected, positive control 10 records). Sources: proof register §§16–18 on PR #49 (reviewer HEAD `88f3e01a7d367da1ea8591b024f4eff8928adf27`). The implementer did not personally execute those runs and makes no claim to have done so.
- **Actual checks executed in this session (Linux sandbox, CPython 3.11.2 — supplementary only, NOT Python 3.12 acceptance evidence):** exact file-hash verification PASS (all three match); changed-file allowlist PASS (exactly the three implementation files before docs); baseline pin/marker preservation PASS (17/17 direct pins, zero missing/changed in both locks); hash-required install `pip install --require-hashes --no-deps -r requirements/requirements-dev.lock` exit 0 (67 pins); `pip check` exit 0 (no broken requirements); Ruff lint exit 0 (all checks passed); Ruff format check exit 0 (151 files already formatted); test collection exit 0 — **1526 total / P2 284 / P3 443 / P4 379 / P5 286 / other 134** (exact match); full backend regression `pytest backend/tests` exit 0 — **1526 passed / 0 failed / 0 skipped in 186.66 s** (strict markers and warnings-as-errors per `pyproject.toml`); focused safety/scope guards exit 0; Alembic upgrade/downgrade/reupgrade all exit 0; migration smoke PASS (head `0008_p4_rb3_review_persistence`, 24 tables); OpenAPI PASS (17 paths / 18 operations / 43 schemas); repository scanner PASS (306 tracked files, 7 secret patterns, 4 claim patterns). No test was disabled, skipped, weakened, or modified.
- **Environment and platform limitations:** the sandbox provides only CPython 3.11.2; no Python 3.12 interpreter is installed and none could be obtained (GitHub release-asset egress blocked, apt unreachable, no build headers for a source build). `requires-python = ">=3.12,<3.13"` therefore blocks the wheel build on 3.11 (`pip wheel` exit 1: requires a different Python) — **wheel build and non-editable import verification were NOT executed in this session** and remain covered by the previously reviewed A0 3.12 evidence plus exact-head CI. Windows PowerShell, Ollama, Tesseract, GPU, and Playwright were not executed (owner-laptop only). The 3.11.2 results above are supplementary regression evidence only and must not be cited as 3.12 acceptance.
- **Advisory review limitations:** no new OSV/advisory query was executed in this session. The A0 OSV result (67 pins, zero affected, control 10 records) is owner-executed API evidence independently parsed by the reviewer, not a live query, not a malware audit, and not a guarantee against unknown vulnerabilities. OSV does not certify the application or runtime.
- **Safety boundaries (confirmed):** no application source change; no new runtime package or module; no LangGraph runtime import or graph implementation; no new test or guard modification; no migration change; no CI workflow change; no collection-pairing change; no runtime activation, LLM execution, clinical rule activation, task creation, notification, real patient data, or external communication; no merge, auto-merge, direct `main` change, history rewrite, or Phase 5 acceptance. The c1-prime correction remains REJECTED. All unresolved F1 overflow, S0 representability, reset transaction ownership, N2/N3 authority, audit persistence, lease fencing, checkpoint integrity, and runtime guard obligations remain open. Historical restrictions preserved: GOLD-EX-11 FAIL / NOT PROVEN; RB3-75..77 deferred; DR-006 persistence prohibited; runtime demo policy unapproved/inactive.
- **Rollback procedure:** revert the single S2-A1 commit (`git revert <head>` on the implementation branch) or delete the implementation branch and close the draft PR without merging; `main` is untouched. The three implementation files restore to baseline hashes by reverting; the two docs restore by removing the appended sections. No migration or data rollback is needed (no migration ran against any persistent database; smoke used a disposable `/dev/shm` database).
- **Remaining S2-B/C/D obligations (NOT started):** S2-B, S2-C, and S2-D remain NOT_STARTED and unapproved. Phase 5 remains IN_REVIEW / NOT ACCEPTED; issue #14 remains OPEN; P4 remains CONDITIONALLY_ACCEPTED_SYNTHETIC. Exact-head CI on Python 3.12 plus independent engineering review and owner Windows verification are still required before any owner merge consideration. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 18. Final documentation reconciliation — evidence wording corrections (2026-11-27)

- **Correction 1 (pin counts):** the dev lock contains **67 universal pins**, not 67 installed on Linux. `colorama==0.4.6` (`sys_platform == 'win32'`) and `httpx2-jsfetch==1.0` (`sys_platform == 'emscripten'`) are platform-excluded on ordinary Linux, leaving **65 Linux-applicable pins**. The preserved verification venv (`/tmp/verify311`, CPython 3.11.2) inventory was re-read for this correction (no new install or campaign): `pip list --format=freeze` shows **65 lock pins installed** (66 lines including `pip==23.0.1` itself), with `colorama` and `httpx2-jsfetch` correctly absent. The runtime lock (55 pins, no platform markers) is fully applicable. Earlier §17 wording implying 67 installed is superseded by this paragraph; the 65 count is both marker-derived and confirmed against the preserved inventory.
- **Correction 2 (wheel verification):** hosted CI verifies **editable installation**, not a non-editable wheel build/import check. The previously reviewed A0 evidence covers the tested wheel and non-editable imports for these exact three blobs with unchanged application source. **No fresh A1 non-editable wheel verification was executed.** The local `pip wheel` attempt exited 1 on unsupported Python 3.11 (`requires-python >=3.12`); that is an environment blocker, not a regression assertion failure and not a successful check. Earlier §17 wording listing wheel coverage as A0-plus-CI is clarified accordingly.
- **Owner-decision boundary (unchanged):** reuse of the previous Windows A0 evidence for bounded A1 acceptance remains an **explicit owner decision**, not an agent decision. Owner Windows verification remains **pending** as recorded in §17; it is not waived by this correction. No A0 campaign was repeated and no new experiment was run for this correction.
- **Scope and status:** documentation-only, append-only; no dependency artifact, application source, test, guard, migration, or CI workflow changed. P5-S2-A1 remains IMPLEMENTED_REVIEW_REQUIRED; P5-S2-B/C/D NOT_STARTED; P5 IN_REVIEW / NOT ACCEPTED; PR #50 OPEN / DRAFT / NOT MERGED. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 19. Explicit owner acceptance of bounded P5-S2-A1 (2026-11-27)

- **Explicit owner decision:** [OWNER-ACCEPT-P5-S2-A1, comment 7207340642](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/50#issuecomment-7207340642), posted by `Muhammed-Fathi` at 2026-11-27T01:30:22Z, accepts the bounded dependency adoption and package-discovery correction reviewed at `2cf593d370008e3023e4a6c8f81e075c2620edb0`. This records the owner's decision; it is not agent self-approval.
- **Evidence reuse:** owner explicitly authorizes reuse of the reviewed A0 Windows and non-editable wheel evidence for the unchanged exact implementation artifacts, application source and tests. Windows A0: 1522 passed, 4 skipped; skip identities not recorded. No fresh A1 Windows or non-editable wheel execution is claimed. Hosted CI uses editable installation. Prior exact-head push and PR runs 45920018408 and 45920025737 succeeded on the reviewed head; new documentation-head CI must be verified before merge.
- **Boundary:** S2-A1 only; owner acceptance recorded, final integration pending owner-controlled merge after verification of this record and final exact-head CI. S2-B/C/D remain NOT_STARTED and unauthorized; P5 remains IN_REVIEW / NOT_ACCEPTED. No runtime activation, application source change, dependency change, migration, test or guard change, or agent-controlled merge. Issue #14 and all remaining proof obligations stay open. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 20. P5-S2-B1-A-prime bounded implementation candidate (2026-12-05)

### 20.1 Authority, identity and exact scope

Owner [comment 7435151250](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/49#issuecomment-7435151250), marker `OWNER-AUTHORIZE-P5-S2-B1-A-PRIME`, was verified live through GitHub: `Muhammed-Fathi`, author association OWNER, created/updated `2026-12-05T08:47:27Z`. Authorization was appended to `PHASE_PROGRESS.md` **before service implementation**. Entry main, local HEAD and clean worktree were verified at `91bbca728273b676f9669e3c39c597c44257849b`, tree `7f6fc8c5952e6030d0cfea3fbf246843b48c97ec`. Live reviewer PR #49 and its separate branch remain at `35548aab889de6b17c3b3528f3d960ac03cfaf9a`; proof-register §§22–24 were read. AGENTS, master plan, progress and this report were consulted; historical phase statements do not override the subsequent explicit bounded authorization.

Arena branch mapping: requested `feat/p5-s2-b1-overflow` → required session branch **`arena/f6dfab48-ai-doctor-followup-agent`**, branched from the exact accepted main above. No reviewer branch reuse, branch switch, main modification or history rewrite. Candidate commit/tree and exact-head CI links are published in the separate draft PR and final handoff rather than attempting a self-referential commit hash in this file.

Exact changed paths (only these four):

1. `backend/app/services/p5_run_gate.py`
2. `backend/tests/p5/test_p5_run_gate.py`
3. `docs/phase-reports/PHASE_5_REPORT.md` — append-only
4. `docs/roadmap/PHASE_PROGRESS.md` — append-only

### 20.2 Implementation and preserved boundaries

- Added frozen, slotted, distinct **`RunGateOverflowRefusal`**, not a receipt subclass. Only bounded metadata: persisted run identity, existing input fingerprint, truthful distinct blocking-fact count, unchanged gate version, fixed refusal reason `too_many_blocking_facts`, fixed maximum 40, and `persistable=False`. No source text, blocker list, patient/doctor payload, new evaluation ID, gate decision, replay flag, gate-evaluated claim or runtime token.
- Fresh count >40 refuses **after** the complete original replay comparison (including semantic collision priority) and **after** `require_existing` rejection, **before** constructing any evaluation/blocker/audit row. The existing count computation and unavailable-reason precedence are unchanged. Selected-fact overflow is not equated with blocking-fact overflow.
- Public F1 now returns receipt-or-refusal and explicitly **rolls back**, never commits, a refusal. Exception rollback behavior is unchanged. No IntegrityError catch was added.
- Locked inspection remains annotated receipt-only with explicit defensive narrowing. `require_existing=True` cannot reach the fresh-refusal branch: a matching historical row returns its original receipt or raises conflict; absent matching evidence raises the existing typed 409 first. Inspection neither commits nor rolls back its caller's transaction. The outer F2 service still rolls back only its own fresh transaction in its existing `finally` block.
- `GATE_VERSION=1.0.0`, snapshot construction/fingerprint, stable key, replay equality, sorted blocker semantics, historical omissions, database constraints and F2 service are unchanged. Legitimate historical unavailable receipts at counts 37 and 40 replay with full receipt equality except `replayed=True`. No legal persisted count=41 is asserted.

### 20.3 Real call graph and regression evidence

Source inspection (`rg`/`sed` over actual application entry points) confirms:

- Public F1 `evaluate_run_verification_gate` → `_evaluate_locked` (fresh transaction ownership); no application runtime caller of public F1 currently exists. Test entry points are not runtime activation.
- `build_run_evaluable_review_evidence` → `_projection` → `inspect_current_run_gate_locked` (initial and final recheck) → `_evaluate_locked(require_existing=True)`.
- `build_p4_run_bound_review_input_preview` → public F2, plus `_policy_projection_locked` → locked gate, then public F2 recheck.
- `persist_run_review_items` → `_persist_run_review_items_pinned` → public F2 and preview, plus its locked initial/final/replay gate rechecks. RB4 is the unchanged genuine run-backed acceptance suite over F0/F1/F2/RB1/RB3, not a new production service.

Twenty new collected cases are confined to the authorized F1 test module. All use actual service entry points and the existing `engine` fixture migrated through revision `0008_p4_rb3_review_persistence`; no mocked count, limit, evaluator or service result. Synthetic valid two-document F0 manifests are created first, followed by disclosed source drift: 36/39/40 pending first-document facts, with shared-fact quality blockers, and a genuine second-document same-day conflict. This reaches actual distinct blocking counts 37/40/41 through the unchanged second conflict pass even when the first pass's selected-fact limit stops earlier. UUID generation order is not assumed: documents are sorted by their actual persisted IDs before selecting the drift target. These fixtures are scripted synthetic evidence, not ingestion/OCR or human verification.

| Requirement | Executable evidence in `test_p5_run_gate.py` |
|---|---|
| Exactly 40; no clamping or blocker truncation | `test_b1_exact_40_persists_without_clamping_or_blocker_truncation` |
| Fresh 41; repeated equality; frozen type and bounded metadata; F1 rollback, no commit or DML | `test_b1_fresh_41_refuses_repeatably_and_f1_rolls_back` (real SQL statement spy, transaction events, fresh-session table counts) |
| Concurrent invocation; truthful count and no durable effects | `test_b1_concurrent_41_refusals_leave_no_persistence` (two sessions/threads, barrier, equal refusals) |
| Legal historical 37/40 replay; shared-fact cardinality, ordering, unchanged reasons | `test_b1_legal_historical_unavailable_replay[37/40]`; also executed successfully against the unchanged accepted service before implementation |
| Document-only blockers contribute zero facts | `test_b1_document_only_blocker_does_not_count_as_a_fact` |
| Unchanged unavailable precedence; selected overflow without blocking overflow remains a receipt | Historical reasons `invalid_quality_flags` / `too_many_selected_facts`; `test_b1_selected_fact_overflow_without_blocking_overflow_keeps_receipt`; original missing-source/quality/scope tests unchanged |
| Historical semantic collision before refusal or F2 rejection | `test_b1_semantic_collision_has_priority_over_fresh_refusal[False/True]`: extra blocker on legal 40 receipt, or schema-legal inconsistent count-40 row at overflow's exact stable key; public F1 and locked inspection both raise existing IDEMPOTENCY_CONFLICT |
| `require_existing` never returns refusal, no caller-owned rollback | `test_b1_require_existing_rejects_without_refusal_or_caller_rollback[False/True]`: real caller DML sentinel, unchanged total_changes, transaction events, retained lock and explicit caller rollback |
| F2/preview/RB3 no proceed or writes on missing, overflow or stale prior proceed | Nine `test_b1_downstream_cannot_proceed_or_write_without_receipt` cases across three actual entry points and three scenarios; exact existing 409 asserted |
| Downstream RB3/RB4 compatibility | Entire unchanged P4 suite, including RB3, migration guards and RB4 genuine-run GOLD cases, executed with P5 (685 passed) |

Refusal, rejection and collision tests compare **all 24 table row counts**, including `run_gate_evaluation`, `run_gate_blocker`, `audit_event` and downstream review persistence, before/after. This proves zero persistence deltas; the F1 SQL spy also verifies no INSERT/UPDATE/DELETE/REPLACE attempt. The locked inspection test verifies no extra DML through SQLite total_changes. No required regression needed another path. No test was skipped, deleted, disabled, weakened or excluded from the full run; all original test bodies remain unchanged.

### 20.4 Executed commands and actual results

**Environment:** Linux CPython **3.11.2**, not the supported 3.12 baseline. All local results below are **supplementary only**, not 3.12 acceptance evidence. `command -v` and `/usr/bin/python*` found no 3.12. Attempted `curl -L --fail --max-time 45 https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.12.16%2B20261201-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz -o /tmp/python312.tar.gz` failed with curl exit **35**, SSL connection to blocked `release-assets.githubusercontent.com`. No dependency declaration or lock was changed.

| Exact command (repository root) | Actual exit / result |
|---|---|
| `python -m venv .venv` | 0 |
| `.venv/bin/python -m pip install --require-hashes --no-deps -r requirements/requirements-dev.lock` | 0; 65 Linux-applicable pins installed; 2 platform-excluded markers ignored |
| `.venv/bin/python -m pip check` | 0; no broken requirements |
| `.venv/bin/python -m pytest -o addopts='' --collect-only -q` | 0 both before and after; 1526 → 1546, exact counts below |
| `.venv/bin/python -m pytest backend/tests/p5/test_p5_run_gate.py -k 'b1_legal or b1_exact or b1_document' -rA` | **Before service edits:** 0, 4 passed / 36 deselected; both legal historical unavailable cases passed against accepted service |
| `.venv/bin/python -m pytest backend/tests/p5/test_p5_run_gate.py -k b1_fresh_41 --tb=short` | **Before service edits:** 1, reproduced original CHECK failure `ck_run_gate_evaluation_block_count` on attempted count=41 INSERT |
| `.venv/bin/python -m pytest backend/tests/p5/test_p5_run_gate.py -k b1 --tb=short` | After initial test-code corrections: 0, 16 passed / 24 deselected (before the final four cases were added) |
| `.venv/bin/python -m pytest backend/tests/p5/test_p5_run_gate.py --tb=short` | Final source/test tree: 0, **44 passed / 0 failed / 0 skipped**, 13.61 s |
| `.venv/bin/python -m pytest backend/tests/p4 backend/tests/p5 --tb=short` | 0, **685 passed / 0 failed / 0 skipped**, 79.76 s; all P4 tests unchanged |
| `.venv/bin/python -m pytest backend/tests --tb=short` | **1**, **1545 passed / 1 failed / 0 skipped**, 215.93 s; exact D-09 failure below, NOT a green backend run |
| `.venv/bin/python -m ruff check .` | 0, all checks passed |
| `.venv/bin/python -m ruff format --check .` | 0, 151 files already formatted |
| `.venv/bin/python -m alembic -c backend/migrations/alembic.ini -x database_url=sqlite:////tmp/b1-migration-smoke.db upgrade head` | 0 (initial and reupgrade) |
| `.venv/bin/python -m alembic -c backend/migrations/alembic.ini -x database_url=sqlite:////tmp/b1-migration-smoke.db downgrade base` | 0 |
| `.venv/bin/python scripts/python/check_alembic_smoke.py /tmp/b1-migration-smoke.db` | 0; head `0008_p4_rb3_review_persistence`, 24 tables including Alembic bookkeeping |
| `.venv/bin/python scripts/python/check_openapi.py` | 0; 17 paths / 18 operations / 43 schemas |
| `.venv/bin/python scripts/python/scan_repository.py` | 0; 306 tracked files, 7 secret patterns, 4 claim patterns |
| `.venv/bin/python -m pytest backend/tests/test_safety_guards.py backend/tests/test_openapi.py backend/tests/p2/test_p2_scope_guards.py --tb=short` | 0; 117 passed |
| `git diff --check` | 0 |

Development failures are not acceptance evidence: the first baseline four-case run had 1 failed / 3 passed because the new test fixture overwrote the same shared-fact quality flags it intended to assert; moving the invalid flag to a different fact fixed the fixture before the recorded 4-pass baseline run. First implementation B1 run had 10 failed / 6 passed because new tests used nonexistent `ApiError.message`; corrected to the actual `detail` attribute without weakening assertions. Initial Ruff check found unsorted `__all__`; corrected with Ruff. Subsequent checks above passed except the explicitly retained D-09 failure.

### 20.5 Measured collection, preserved nodes and unresolved D-09

| Suite | Accepted / remeasured baseline | Candidate |
|---|---:|---:|
| Whole backend | 1526 | **1546** |
| P2 | 284 | 284 |
| P3 | 443 | 443 |
| P4 | 379 | 379 |
| P5 | 286 | **306** |
| Other | 134 | 134 |

Node-by-node comparison of the two real `--collect-only` outputs: **zero removed original node IDs**, 20 added, all in the authorized F1 module. SHA-256 of lexically sorted node IDs joined with newline and final newline: baseline `50f00edb9a2fa74606611af40b636c33161c6b0693f6c9976072f6522e8a00be`; candidate `7c8ea1ae852a82682d13e31ca3f7e1cb592544847a565be68424a2b15bbb2031`.

Full-backend sole failure, exit 1:

```text
FAILED backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes
AssertionError: handoff should quote the whole-backend collection 1546
1 failed, 1545 passed in 215.93s
```

**D-09 decision required:** separately authorize append-only modification of **`docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md`** to record the actual measured literal pairing **`**1546 collected**, of which **443** are the P3 suite`**. This fifth path is NOT changed or implicitly authorized here. No collection guard was modified or suppressed. If supported-platform collection differs, remeasure and obtain authorization for that actual pairing instead. This draft is blocked, not accepted.

### 20.6 Publication, limitations, safety and rollback

- Publish on a separate **draft** PR targeting main; exact-head GitHub Actions Python 3.12 and Node 22 checks are tracked on that PR. CI had not yet run when this local evidence section was written; its later status must not be inferred from local tests. A supported Python 3.12 run, independent Central Engineering review and owner Windows verification remain required. No Windows PowerShell, live OCR/Tesseract, Ollama/LLM, GPU, browser or non-editable wheel verification was executed here. No A0/A1 campaign or design review was repeated. Frontend files are untouched; local frontend checks were not run.
- This change does not close B2–B5, C, D, issue-cardinality bounds, reset/transaction-authority or durable-audit obligations. No new graph/runtime/LLM/API capability, migration, dependency, clinical threshold, task, notification, real-data processing or external communication. Synthetic source drift is deliberately allowed only in disposable fixtures to exercise refusal. No diagnosis, prescribing, clinical interpretation, real messaging, autonomous approval or claim of clinical validation is introduced.
- Rollback: do not merge this draft. If an owner later integrates the candidate, revert its implementation commit through a separately reviewed PR; the old overflow CHECK failure would return. No migration or persistent-data rollback is needed. Disposable smoke/pytest databases are not tracked. Do not rewrite history, modify main directly or delete audit/receipt rows.
- Owner/reviewer checklist: [ ] independently review source and real migrated regressions; [ ] explicitly decide D-09 **1546 / 443** and the fifth-path authorization; [ ] verify supported Python 3.12 exact-head CI; [ ] owner Windows verification; [ ] Central Engineering review before any subsequent implementation. Issue [#14](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/issues/14) remains OPEN. No merge, auto-merge, self-approval or phase acceptance.
- **P5-S2-B1-A-prime = IMPLEMENTED_REVIEW_REQUIRED; `P5=IN_REVIEW_NOT_ACCEPTED`.** B2–B5/C/D remain unimplemented. P4 remains CONDITIONALLY_ACCEPTED_SYNTHETIC; GOLD-EX-11 FAIL / NOT PROVEN; RB3-75..77 deferred; DR-006 persistence prohibited; runtime demo policy unapproved/inactive. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 21. P5-S2-B1-R1 owner-authorized D-09 correction and verification (2026-12-05)

### 21.1 Entry, authority and independent finding

Verified before edits: live main `91bbca728273b676f9669e3c39c597c44257849b`; assigned branch `arena/f6dfab48-ai-doctor-followup-agent`; local and remote PR #51 HEAD `94f27c729a61f8916c96dacd9f51aee566c4ed24`, tree `c6cc9d97c82d2dde9d92edc0e2f8cb269fce7d1f`; clean worktree; PR OPEN / DRAFT. Live [owner comment 7438848749](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/51#issuecomment-7438848749), marker `OWNER-AUTHORIZE-P5-S2-B1-D09-1546-443`, author `Muhammed-Fathi` (repository owner; OWNER association), created/updated `2026-12-05T13:34:17Z`, authorizes this correction and precisely the **1546 / 443** collection pairing. Authorization was appended to `PHASE_PROGRESS.md` **before** editing the Windows handoff.

Central Engineering independently reviewed the actual published implementation and supplied its technically acceptable bounded disposition; no redesign or application-code change was requested or performed. Central Engineering also independently retrieved both original hosted Python 3.12 logs: [push backend job 145683628721](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47523127209/job/145683628721) and [PR backend job 145683844425](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47523196214/job/145683844425). Per that supplied verification, both logs identify the sole reported failing test `backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes`, assertion `AssertionError: handoff should quote the whole-backend collection 1546`. This is **Central Engineering's independent log finding**, not a claim that Arena retrieved those raw logs. Earlier Arena log-access limitations and the old red run conclusions remain historical facts.

### 21.2 Exact continuation scope and preservation proof

Only these three paths change relative to entry `94f27c7`, each **append-only**:

- `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md`: current measured pairing and suite breakdown, explicitly collection-only, preserving all earlier Windows and acceptance statements.
- `docs/phase-reports/PHASE_5_REPORT.md`: this evidence and owner verification procedure.
- `docs/roadmap/PHASE_PROGRESS.md`: authorization-first record and verification results.

No executable file changed. `git diff --exit-code 94f27c729a61f8916c96dacd9f51aee566c4ed24 -- . ':(exclude)docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md' ':(exclude)docs/phase-reports/PHASE_5_REPORT.md' ':(exclude)docs/roadmap/PHASE_PROGRESS.md'` returned **0**, with empty output. Final publication checks also compare all Git entries (mode, object ID, path) outside this exact three-path allowlist and verify that every changed file begins with its complete entry-commit byte content. This proves complete executable-tree equality, not merely selected source-file similarity. Original guard, tests, CI configuration, dependency artifacts, migrations and safety boundaries are unchanged.

Fresh collection compared against the preserved entry and accepted-baseline node lists: all **1546 entry node IDs identical**, all **1526 baseline node IDs preserved**, with the same 20 authorized P5 additions. Sorted newline-delimited node SHA-256 remains `7c8ea1ae852a82682d13e31ca3f7e1cb592544847a565be68424a2b15bbb2031`; baseline remains `50f00edb9a2fa74606611af40b636c33161c6b0693f6c9976072f6522e8a00be`.

Current **collection**, unchanged from entry: **1546 collected**, of which **443** are the P3 suite; P2 284 / P4 379 / P5 306 / other 134. These counts are not passed-test counts. The separate executed pytest results below must not be substituted for Windows evidence.

### 21.3 Executed locally on the surviving environment

Linux **CPython 3.11.2**, unsupported/supplementary only; same surviving hash-locked `.venv`, **no dependency install, upgrade or artifact change** in this continuation. Supported Python 3.12 hosted CI is a separate gate.

| Exact command | Actual exit / observed result |
|---|---|
| `.venv/bin/python -V` | 0; Python 3.11.2 |
| `.venv/bin/python -m pip check` | 0; no broken requirements |
| `.venv/bin/python -m pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes --tb=short` | **0; 1 passed**, 3.12 s |
| `.venv/bin/python -m pytest -o addopts='' --collect-only -q` | **0; 1546 collected**, 0.45 s; exact node sets/counts unchanged as above |
| `.venv/bin/python -m pytest backend/tests --tb=short` | **0; 1546 passed / 0 failed / 0 skipped**, 215.89 s |
| `.venv/bin/python -m ruff check .` | 0; all checks passed |
| `.venv/bin/python -m ruff format --check .` | 0; 151 files already formatted |
| `.venv/bin/python scripts/python/scan_repository.py` | 0; 306 tracked files, 7 secret patterns, 4 claim patterns |
| `git diff --check` | 0 |

D-09's authorized note corrects the local guard failure; no guard was modified or bypassed. No Windows, PowerShell, live OCR, browser, model, GPU or runtime activation was executed here. No fresh local migration/OpenAPI campaign was needed for a documentation-only tree; their final exact-head CI steps must be verified, not inferred from earlier results. The full local regression includes the existing migration/OpenAPI tests but remains supplementary on 3.11.

### 21.4 Owner Windows verification — procedure, NOT executed here

Run in a **new Windows PowerShell 5.1 session**, with Git, Python Launcher `py -3.12` and Node 22 (at least 22.12). Use a fresh isolated clone of the existing PR branch; do not operate in main, copy an existing `.env`, reuse its venv/database, or start the app/model. The approved final SHA is supplied in the final R1 PR #51 evidence comment (a commit cannot name its own hash here). Stop if the cloned branch has moved from that approved SHA; do not silently test a different tip. None of the steps below grants merge or Phase 5 acceptance.

```powershell
$ErrorActionPreference = 'Stop'
$ApprovedSha = Read-Host 'Paste the exact final R1 HEAD from the PR #51 handoff'
if ($ApprovedSha -notmatch '^[0-9a-f]{40}$') { throw 'A full reviewed SHA is required' }
$Accept = Join-Path $env:TEMP ('P5-B1-R1-' + [guid]::NewGuid().ToString('N'))
git clone --single-branch --branch arena/f6dfab48-ai-doctor-followup-agent https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent.git $Accept
if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
Set-Location -LiteralPath $Accept
$ActualSha = (git rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $ActualSha -ne $ApprovedSha) { throw 'Candidate identity differs; stop' }
git rev-parse HEAD 'HEAD^{tree}'
git status --porcelain
if (git status --porcelain) { throw 'Fresh acceptance tree must be clean' }
$env:APP_VENV_DIR = Join-Path $Accept '.venv'
# Do not inherit a main-checkout database/migration/upload override.
foreach ($Name in @('DATABASE_URL', 'ALEMBIC_DATABASE_URL', 'UPLOAD_DIR', 'PYTHONPATH', 'APP_GIT_SHA')) {
    Remove-Item -LiteralPath ('Env:' + $Name) -ErrorAction SilentlyContinue
}
$Evidence = Join-Path $env:TEMP ('P5-B1-R1-evidence-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Evidence | Out-Null
Start-Transcript -Path (Join-Path $Evidence 'windows-verification.txt')
py -3.12 --version
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 required' }
node --version
if ($LASTEXITCODE -ne 0) { throw 'Node required' }
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\setup.ps1 -SkipDatabase
if ($LASTEXITCODE -ne 0) { throw 'setup.ps1 failed' }
$Py = Join-Path $env:APP_VENV_DIR 'Scripts\python.exe'
& $Py -V
& $Py -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed' }
& $Py -m pytest -o addopts='' --collect-only -q
if ($LASTEXITCODE -ne 0) { throw 'Collection failed' }
& $Py -m pytest backend/tests/p3 -o addopts='' --collect-only -q
if ($LASTEXITCODE -ne 0) { throw 'P3 collection failed' }
& $Py -m pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes -o addopts='' -q -ra
if ($LASTEXITCODE -ne 0) { throw 'D-09 guard failed' }
& $Py -m pytest backend/tests/p5/test_p5_run_gate.py -o addopts='' -q -ra
if ($LASTEXITCODE -ne 0) { throw 'F1 regression failed' }
# Explicit summary and all skipped identities/reasons, in addition to test_all.
& $Py -m pytest backend/tests -o addopts='' -q -ra
if ($LASTEXITCODE -ne 0) { throw 'Full backend regression failed' }
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\test_all.ps1
$QualityExit = $LASTEXITCODE
Write-Host ('test_all.ps1 exit=' + $QualityExit)
git rev-parse HEAD 'HEAD^{tree}'
git status --porcelain
Stop-Transcript
if ($QualityExit -ne 0) { throw 'Quality gate failed; preserve evidence and stop' }
```

`setup.ps1 -SkipDatabase` installs exact locked dependencies and frontend packages in the disposable clone without migrating an application DB. Existing `test_all.ps1` runs wrapper/shutdown self-tests, Ruff, backend pytest, temporary Alembic upgrade/downgrade/reupgrade, OpenAPI, frontend typecheck/lint/tests/build and scanner. Do not supply `-BackendOnly`. Optional Playwright is intentionally not requested; report it **SKIPPED, not PASS**. No server, seed, reset or model is required. Retain the transcript even on failure (call `Stop-Transcript` manually if an earlier step throws). Confirm actual 1546 whole-backend and 443 P3 collection; record actual passed/failed/skipped totals and every skipped node/reason. Do not assume the local Linux 1546-pass outcome applies to Windows. Include Python/Node versions, final HEAD/tree, script/native exit statuses, quality summary and final clean tracked worktree in the owner evidence. Preserve original main and its data untouched; do not upload `.env`, credentials, databases or any real data.

### 21.5 Publication, remaining gates and rollback

Publish one documentation-only continuation commit on the existing PR #51 branch; no duplicate PR. Final commit/tree and push/PR CI run/job IDs are recorded in the final R1 PR comment and handoff. This section is written before that publication, so **does not claim future CI results**. Both new exact-head jobs must be checked for backend tests, migration smoke, OpenAPI and scanner (not merely overall lint or frontend). If raw logs remain inaccessible, report job IDs and exact candidate identity for Central Engineering; do not invent per-test totals from metadata. Owner Windows verification and independent final Central Engineering disposition remain required, even if hosted CI is green.

D-09 pairing authorization is now explicit and its correction is implemented; earlier statements that this authorization was pending describe the pre-R1 checkpoint. This is not B1 acceptance, Windows acceptance, Phase 5 acceptance or authorization for B2–B5/C/D. No source/test/dependency/migration/guard/CI edits, redesign, further B implementation, merge, self-approval or runtime activation. All historical safety restrictions remain. Issue #14 stays OPEN. Rollback of this R1 commit would remove only the appended documentation and restore the D-09 guard failure; no migration or data rollback is needed. Use a reviewed revert, not a history rewrite or direct main change. **Stop for Central Engineering. `P5=IN_REVIEW_NOT_ACCEPTED`. ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 22. Bounded B1 owner acceptance and Windows evidence record (2026-12-05)

### 22.1 Verified explicit owner decision

Live [owner comment 7440535827](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/51#issuecomment-7440535827), marker **`OWNER-ACCEPT-P5-S2-B1-R1`**, author **`Muhammed-Fathi`** (repository owner; author association **OWNER**), created/updated **`2026-12-05T15:33:51Z`**, explicitly accepts the bounded B1-A-prime implementation and D-09 correction at:

- Reviewed/Windows-tested HEAD: **`a0e25f9c1ed830eaedd10fd4ffca78843129a05a`**.
- Reviewed/Windows-tested tree: **`f86872771beefc3b3bb7ab9ad119a5be33f552f4`**.

The owner authorizes only append-only records in `docs/phase-reports/PHASE_5_REPORT.md` and `docs/roadmap/PHASE_PROGRESS.md`, with executable equality and final exact-head CI required before **owner-controlled integration**. This section records that explicit decision; it is not agent self-approval or a Phase 5 PASS. Prior pending-owner/pending-Windows statements are preserved as historical checkpoints, superseded only for this bounded increment by this later decision.

Live PR #51 and remote branch matched the required candidate; live main remained `91bbca728273b676f9669e3c39c597c44257849b`. The restored local checkout initially exposed a base-commit branch pointer with all previously published changes materialized as working changes. Before any edits, `git diff --exit-code a0e25f9c1ed830eaedd10fd4ffca78843129a05a --` was empty; after staging these identical published blobs, `git write-tree` equalled the required tree. `git merge --ff-only origin/arena/f6dfab48-ai-doctor-followup-agent` restored the same assigned branch pointer to the required reviewed HEAD, leaving every working-file byte unchanged and establishing a clean worktree. No branch switch, implementation change, new reconstruction commit or history rewrite was performed. Required HEAD/tree were then reverified before this documentation continuation.

### 22.2 Owner-executed Windows results — independently reviewed, not Arena execution

Central Engineering reviewed the uploaded owner Windows output and published candidate. The following are **owner-executed evidence**, confirmed in the written owner acceptance and supplied Central Engineering review; **Arena did not execute these Windows commands or retrieve an independent Windows transcript in this continuation**. Runtime **824.11 s** is from the Central Engineering-supplied evidence summary; the owner comment separately confirms the test counts and quality-gate result.

| Evidence | Actual owner Windows result |
|---|---|
| Python | **3.12.9** |
| Node | **v24.15.0**, not local Node 22 |
| Whole-backend collection | **1546 collected**, not 1546 passed |
| P3 collection | **443 collected** |
| D-09 guard | **1 passed** |
| F1 regression module | **44 passed** |
| Full backend | **1542 passed / 0 failed / 4 skipped**, **824.11 s** |
| Skipped cases | POSIX fake-OCR-engine cases at `backend/tests/p3/test_p3_ocr_integration.py` lines **382, 425, 458, 932** on the reviewed executable tree |
| Full quality gate | **12 PASS / 0 FAIL**, optional Playwright **SKIPPED** |
| `test_all.ps1` | **Exit 0** |
| Final owner verification identity | HEAD/tree matched the reviewed `a0e25f9` / `f8687277` candidate above |

No skipped case or optional Playwright gate is counted as a pass. This record does not change real `GOLD-EX-11=FAIL / NOT PROVEN` or claim new live OCR correctness. The skipped POSIX fake-engine cases are platform-specific test skips, not evidence of a successful Windows fake-engine or real OCR run.

**Explicit bounded platform decision:** the owner accepts the actual Windows **Node 24** outcome together with the successful exact-head hosted **Node 22** frontend evidence for **this bounded B1 increment only**. Prior exact-candidate hosted evidence is [push CI 47526478995](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47526478995) and [PR CI 47526482588](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47526482588), both previously verified SUCCESS on `a0e25f9`. This does **not** claim local Windows Node 22 execution, Playwright execution, general Node 24 platform compatibility or a waiver for later increments.

### 22.3 Preservation, final CI and integration boundary

Only this report and `docs/roadmap/PHASE_PROGRESS.md` receive append-only changes relative to `a0e25f9`; the D-09 handoff, every prior document byte and every executable file remain unchanged. Publication verification compares full Git tree entries (mode, blob ID and path) for all **304** other tracked paths and verifies each changed blob begins with its complete reviewed-candidate content. This is complete executable-tree equality, not a selected-file review. Source, test node IDs, constraints, migrations, dependency artifacts, scripts, frontend and CI configuration remain intact. No redesign, further B1 implementation, test campaign, dependency installation or runtime activation is needed for this evidence-only continuation.

This section is prepared before its final documentation commit, so makes **no claim of future exact-head CI success**. The final PR #51 acceptance-record comment will provide final HEAD/tree, executable-preservation proof and new push/PR run/job IDs and conclusions. Verify both exact-head hosted jobs, including backend tests, migration smoke, OpenAPI and scanner; do not infer their outcomes from the older runs or from the owner's Windows result. If raw logs remain inaccessible to Arena, state that limitation and provide precise job IDs for Central Engineering. No fresh local Windows, Node 22, Playwright, model, GPU or OCR execution is claimed here.

**`P5_S2_B1=OWNER_ACCEPTED_PENDING_INTEGRATION`; `P5=IN_REVIEW_NOT_ACCEPTED`.** After final executable equality and exact-head CI verification, stop ready for the **owner-controlled merge**; do not merge, enable auto-merge, self-approve or declare the entire phase accepted. B2–B5/C/D obligations remain separately controlled and unimplemented; issue #14 stays OPEN. All prior safety restrictions remain, including DR-006 persistence prohibited, RB3-75..77 deferred and runtime demo policy unapproved/inactive. Rollback of this documentation-only continuation is a reviewed revert of its appended records; no data or migration rollback. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 20. P5-S2-B2 capacity-only correction (2026-12-05)

- **Authorization and entry:** [OWNER-AUTHORIZE-P5-S2-B2-CAPACITY](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/49#issuecomment-7439348167), posted by `Muhammed-Fathi` at 2026-12-05T14:10:16Z, was verified before editing. Assigned branch `arena/53b379d5-ai-doctor-followup-agent` was clean at exact base `91bbca728273b676f9669e3c39c597c44257849b`, tree `7f6fc8c5952e6030d0cfea3fbf246843b48c97ec`; authorization was first recorded in `PHASE_PROGRESS.md`. B1 candidate `a0e25f9c1ed830eaedd10fd4ffca78843129a05a` was fetched for source inspection only, not merged or integrated.
- **Exact scope:** `backend/app/agents/state.py`, `backend/tests/p5/test_p5_state.py`, `docs/contracts/STATE_AND_GRAPH_CONTRACT.md`, `docs/phase-reports/PHASE_5_REPORT.md`, `docs/roadmap/PHASE_PROGRESS.md`. State now exports `MAX_GATE_ISSUES=220` and applies it only to `GateEvaluationRef.issues`. F1 fact count and other state bounds, reason-code shape, message order and multiplicity are unchanged. The capacity is conservative, not an exact reachable maximum. The owner explicitly retained `state_schema_version=1.0.0` for this pre-runtime correction; older readers may reject expanded lists and no checkpoint or runtime compatibility is claimed.
- **Witness:** `test_b2_migrated_f0_f1_119_issue_witness` uses the baseline F0/F1 against migrated disposable SQLite with scripted synthetic source drift, not real ingestion, OCR, or human verification. The genuine F1 receipt contains 119 ordered issues and 40 distinct blocking fact IDs; all issue fields/messages round-trip through S0, with 119 persisted blocker rows and exact replay. A second migrated witness preserves two message-distinct VI-006 issues with the same four-field persisted key and duplicate blocker rows. Boundary tests cover 40/41 and 220/221 issues, shared fact IDs, document-only halt, reason shape, unchanged bounds and existing valid shapes. No original test node was modified or removed.
- **Environment:** Linux CPython 3.11.2 is supplementary only; supported Python 3.12 was not available locally. Existing `requirements/requirements-dev.lock` was installed outside the repository with `/usr/bin/python -m pip install --no-deps --require-hashes --only-binary=:all: --index-url https://pypi.org/simple --target /tmp/p5-b2-a-deps -r requirements/requirements-dev.lock` (exit 0), with no dependency re-resolution or new pins. An external 3.11 venv received those packages for tests whose subprocesses deliberately reset `PYTHONPATH`.
- **Measured collection, not approval:** baseline collection via `/usr/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-a-baseline-cache --collect-only -q backend/tests` in a disposable exact-baseline export exited 0: whole 1526, P2 284, P3 443, P4 379, P5 286, other 134. Current collection via `PYTHONPATH=/tmp/p5-b2-a-deps:backend /usr/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-a-cache --collect-only -q backend/tests` exited 0: whole 1532, P2 284, P3 443, P4 379, P5 292, other 134. Set comparison: all 1526 baseline node IDs retained; 6 added, zero removed. Current whole/P3 pairing is 1532/443; a separate owner decision is required for the D-09 handoff, which was not edited.
- **Actual focused verification:** `PYTHONPATH=/tmp/p5-b2-a-deps:backend /usr/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-a-cache -q backend/tests/p5/test_p5_state.py backend/tests/p5/test_p5_s1_tools.py backend/tests/p5/test_p5_run_foundation.py backend/tests/p5/test_p5_run_gate.py backend/tests/p5/test_p5_evidence_bridge.py` exited 0, `292 passed in 44.22s`. `/tmp/p5-b2-a-venv/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-a-venv-cache -q backend/tests/p5/test_p5_state.py -k 'test_b2_'` exited 0, `6 passed, 173 deselected in 1.26s`.
- **Actual full regression—NOT GREEN:** `/tmp/p5-b2-a-venv/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-a-venv-cache -q backend/tests` exited 1: `1 failed, 1531 passed in 264.10s`. The sole failure is `backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes`, which requires the unchanged handoff to contain `**1532 collected**` and the correctly paired P3 count. This is the expected unresolved D-09 authorization boundary, not waived or suppressed. An earlier system-Python/PYTHONPATH full run exited 1 with 2 failures and 1530 passes: the same D-09 failure plus `test_cleanup_releases_every_pool_not_just_the_file`, whose isolated subprocess could not import `sqlalchemy`; the latter passed when rerun using the external venv. Neither run is Python 3.12 evidence.
- **Other actual checks:** `/tmp/p5-b2-a-venv/bin/python -m ruff check .` exited 0 (`All checks passed!`); `/tmp/p5-b2-a-venv/bin/python -m ruff format --check .` exited 0 (`151 files already formatted`). `PYTHONPATH=/tmp/p5-b2-a-deps:backend /usr/bin/python scripts/python/check_openapi.py` exited 0 (17 paths, 18 operations, 43 schemas); `/usr/bin/python scripts/python/scan_repository.py` exited 0 (306 tracked files, 7 secret and 4 claim patterns). Alembic upgrade head, downgrade base, upgrade head and `check_alembic_smoke.py /tmp/p5-b2-a-migration-smoke.db` all exited 0 against a disposable `/tmp` database, with revision `0008_p4_rb3_review_persistence` and 24 tables. No persistent database was migrated.
- **Outstanding:** exact-head hosted Python 3.12 CI and independent review are required; the D-09 failure remains until separate owner authorization of a handoff correction. Typed producer projection refusal, omission/P3 representability and checkpoint compatibility remain separately gated. B1 acceptance remains pending; this correction does not claim B1 integration or closure. No guard, dependency, migration, runtime graph, clinical rules, LLM, task, notification or external communication changed. P5 remains IN_REVIEW / NOT ACCEPTED; issue #14 remains open; GOLD-EX-11 remains FAIL / NOT PROVEN; RB3-75..77 remain deferred; DR-006 persistence prohibited; runtime demo policy unapproved/inactive. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-S2-B2 integration with owner-merged B1 (2026-12-05)

- **Authority and entry:** [OWNER-AUTHORIZE-P5-S2-B2-INTEGRATION](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/52#issuecomment-7440547386), posted by `Muhammed-Fathi` at 2026-12-05T15:34:37Z, authorizes an integration-only normal merge into the existing feature branch. PR #51 was independently verified MERGED, accepted B1 HEAD `5744a6c39059d10fc1e27baacc01fd6964c6fc70` is an ancestor of live owner-merged main `0c9bb18f87e320f27b4ab9e4a39ac869a8dab2d5` (tree `8afef08b804a69fb04921a0febdeabf44edb5250`). PR #52 entry HEAD is `b12a15cb340f840a0eca58790016be5fc4ef7c95`, tree `265df341cac9e3a0726a8026eb9cc53c94c432cd`. The sandbox restored the B2 working contents over an older local HEAD; full byte-equivalence was verified before advancing the local branch/index to the already-published entry HEAD without changing file contents. The shallow checkout was unshallowed to verify ancestry. The required clean entry was established before merging. Complete details are recorded in `PHASE_PROGRESS.md`.
- **Conflict reconciliation:** the only conflicts were this report and `docs/roadmap/PHASE_PROGRESS.md`. Each resolved file contains accepted main's complete bytes followed by the B2 entry's exact added suffix; neither historical increment was edited or lost. Independently authored section numbers can coincide and are identified by their titles. Accepted main's B1 service, B1 tests and D-09 handoff are byte-identical to that main; B2 state, tests and contract are byte-identical to the entry HEAD. No handoff or guard was changed for this integrated collection.
- **Collection and retained identity:** on Linux CPython 3.11.2, exact baseline, owner-merged main (B1), B2 entry, and integrated tree were each collected independently using `/tmp/p5-b2-i-venv/bin/python -m pytest -o addopts='' -o cache_dir=<external-cache> --collect-only -q backend/tests` in their respective checkouts. Results: baseline 1526; B1 1546; B2 1532; integrated **1552**. Integrated breakdown: P2 **284**, P3 **443**, P4 **379**, P5 **312**, other **134**. Set comparison found zero missing node IDs from any of the three inputs; integrated set exactly equals the B1/B2 union. This is measurement only, not authorization for the new D-09 pairing.
- **Focused evidence:** `/tmp/p5-b2-i-venv/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-i-cache-current -q backend/tests/p5/test_p5_state.py backend/tests/p5/test_p5_s1_tools.py backend/tests/p5/test_p5_run_foundation.py backend/tests/p5/test_p5_run_gate.py backend/tests/p5/test_p5_evidence_bridge.py` exited 0: **312 passed in 48.60s**. This includes the accepted B1 overflow refusal and historical 37/40 replay tests, and B2's migrated scripted-synthetic-drift 119-issue/40-fact witness and message multiplicity checks. `MAX_GATE_ISSUES=220` and `MAX_BLOCKING_FACTS=40` remain unchanged; no real OCR or human verification is claimed.
- **Full regression is not green:** `/tmp/p5-b2-i-venv/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-i-cache-current -q backend/tests` exited 1: **1551 passed, 1 failed in 252.28s**. The sole failure, `backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes`, requires the handoff to quote `**1552 collected**` and pair it with P3 443. The accepted B1 handoff remains unchanged. D-09 correction requires separate explicit owner authorization of the measured integrated pairing; no guard was weakened or bypassed.
- **Other checks on supplementary 3.11.2:** `/tmp/p5-b2-i-venv/bin/python -m ruff check .` and `... -m ruff format --check .` exited 0 (151 files already formatted); `git diff --cached --check` exited 0. `PYTHONPATH=backend /tmp/p5-b2-i-venv/bin/python scripts/python/check_openapi.py` exited 0 (17 paths / 18 operations / 43 schemas); `/tmp/p5-b2-i-venv/bin/python scripts/python/scan_repository.py` exited 0 (306 tracked files; 7 secret and 4 claim patterns). Alembic upgrade, downgrade, re-upgrade and `check_alembic_smoke.py /tmp/p5-b2-i-migration-smoke.db` exited 0 against an external disposable SQLite database; 24 tables at `0008_p4_rb3_review_persistence`. Existing hash-locked packages were installed outside the repository with `/usr/bin/python -m pip install --no-deps --require-hashes --only-binary=:all: --index-url https://pypi.org/simple --target /tmp/p5-b2-i-venv/lib/python3.11/site-packages -r requirements/requirements-dev.lock` (exit 0); no tracked dependency or migration changed.
- **Limitations and status:** Python 3.12 exact-head hosted CI and independent review remain required; no owner Windows, OCR, model or browser test was executed here. Producer projection refusal, omission/P3 representability and checkpoint compatibility remain separately gated. No new functionality, dependency, migration, guard, runtime graph, LLM, task, notification or external communication was added. GOLD-EX-11 remains FAIL / NOT PROVEN; RB3-75..77 deferred; DR-006 persistence prohibited; runtime demo policy unapproved/inactive. `P5_S2_B1=ACCEPTED_MERGED`; `P5_S2_B2=INTEGRATION_REVIEW_REQUIRED`; `P5=IN_REVIEW_NOT_ACCEPTED`; issue #14 remains open. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-S2-B2 integrated D-09 correction and verification (2026-12-05)

- **Entry and authorization:** clean local and remote `arena/53b379d5-ai-doctor-followup-agent`, open draft PR #52, entry HEAD `d23b975996a99c64f648dab67949f6e8be328dc6`, tree `5f65436c825d9eae1457012d773b81db5664d2dd`; live main `0c9bb18f87e320f27b4ab9e4a39ac869a8dab2d5` is the entry's second parent and ancestor. Live [OWNER-AUTHORIZE-P5-S2-B2-D09-1552-443](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/52#issuecomment-7441359593), owner `Muhammed-Fathi`, 2026-12-05T16:30:12Z, authorizes the three-path append-only documentation correction. It was recorded in `PHASE_PROGRESS.md` before the handoff was modified. No test, guard, source, dependency, migration or CI change is authorized.
- **Re-collection:** Linux CPython 3.11.2, existing hash-locked external venv `/tmp/p5-b2-i-venv`. `python -m pytest -o addopts='' -o cache_dir=<external-cache> --collect-only -q backend/tests` was executed separately in baseline, accepted main B1, B2 entry, integrated entry, and corrected working tree. Counts 1526 / 1546 / 1532 / 1552 / 1552 respectively. Final breakdown P2 284, P3 443, P4 379, P5 312, other 134. Parsed complete node-ID sets: zero baseline/B1/B2 IDs missing; integrated entry equals corrected tree, and both equal the union of B1 and B2 IDs. Collection is not a Windows or passed-test result.
- **Executed after handoff append (all exit 0):** `/tmp/p5-b2-i-venv/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-d09-cache-current -q backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` — 1 passed in 11.07s. Focused command `... -m pytest -o addopts='' -o cache_dir=/tmp/p5-d09-cache-focused -q backend/tests/p5/test_p5_state.py backend/tests/p5/test_p5_s1_tools.py backend/tests/p5/test_p5_run_foundation.py backend/tests/p5/test_p5_run_gate.py backend/tests/p5/test_p5_evidence_bridge.py` — 312 passed in 57.49s. Full command `... -m pytest -o addopts='' -o cache_dir=/tmp/p5-d09-cache-full -q backend/tests` — 1552 passed in 278.76s. The ellipses here stand for the same `/tmp/p5-b2-i-venv/bin/python` executable; results are supplementary 3.11, not Python 3.12 or Windows.
- **Additional local gates (all exit 0):** `/tmp/p5-b2-i-venv/bin/python -m ruff check .` (all checks passed), `... -m ruff format --check .` (151 files already formatted), `git diff --check`; `PYTHONPATH=backend /tmp/p5-b2-i-venv/bin/python scripts/python/check_openapi.py` (17 paths / 18 operations / 43 schemas); `/tmp/p5-b2-i-venv/bin/python scripts/python/scan_repository.py` (306 tracked files). With `URL=sqlite:////tmp/p5-d09-migration-smoke.db`, `... -m alembic -c backend/migrations/alembic.ini -x "database_url=$URL" upgrade head`, `... downgrade base`, `... upgrade head`, and `... scripts/python/check_alembic_smoke.py /tmp/p5-d09-migration-smoke.db` all exited 0; 24 tables at revision `0008_p4_rb3_review_persistence`. The database was external and disposable; no persistent application database was migrated.
- **Prior hosted failures:** Central Engineering independently reports that [push job 145740690598](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47541544426/job/145740690598) and [PR job 145740722765](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47541554291/job/145740722765) each reported only the D-09 guard failure requiring 1552. This agent did not retrieve their raw logs; this finding is attributed to Central Engineering. Previous integration evidence remains historical and is not overwritten. New exact-final-head CI remains to be observed after publishing; no future result is asserted here.

### Owner Windows verification procedure — not executed here

Use a fresh Windows PowerShell 5.1 session, Git, `py -3.12`, and Node 22 (at least 22.12). Paste the final candidate HEAD and tree from the PR #52 evidence comment. A commit cannot self-record its own SHA. Stop if the branch moved or the clone does not match both identities. No app server, model, real OCR, real data, runtime activation, or main checkout is needed.

```powershell
$ErrorActionPreference = 'Stop'
$ApprovedSha = Read-Host 'Paste final PR #52 HEAD (40 hex)'
$ApprovedTree = Read-Host 'Paste final PR #52 tree (40 hex)'
if ($ApprovedSha -notmatch '^[0-9a-f]{40}$' -or $ApprovedTree -notmatch '^[0-9a-f]{40}$') { throw 'Full identities required' }
$Accept = Join-Path $env:TEMP ('P5-B2-D09-' + [guid]::NewGuid().ToString('N'))
git clone --single-branch --branch arena/53b379d5-ai-doctor-followup-agent https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent.git $Accept
if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
Set-Location -LiteralPath $Accept
$ActualSha = (git rev-parse HEAD).Trim()
$ActualTree = (git rev-parse 'HEAD^{tree}').Trim()
if ($ActualSha -ne $ApprovedSha -or $ActualTree -ne $ApprovedTree) { throw 'Candidate identity mismatch; stop' }
if (git status --porcelain) { throw 'Fresh clone must be clean' }
$env:APP_VENV_DIR = Join-Path $Accept '.venv'
foreach ($Name in @('DATABASE_URL','ALEMBIC_DATABASE_URL','UPLOAD_DIR','PYTHONPATH','APP_GIT_SHA')) { Remove-Item -LiteralPath ('Env:' + $Name) -ErrorAction SilentlyContinue }
$Evidence = Join-Path $env:TEMP ('P5-B2-D09-evidence-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Evidence | Out-Null
Start-Transcript -Path (Join-Path $Evidence 'windows-verification.txt')
py -3.12 --version; if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 required' }
node --version; if ($LASTEXITCODE -ne 0) { throw 'Node required' }
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\setup.ps1 -SkipDatabase
if ($LASTEXITCODE -ne 0) { throw 'Setup failed' }
$Py = Join-Path $env:APP_VENV_DIR 'Scripts\python.exe'
& $Py -m pip check; if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed' }
& $Py -m pytest backend/tests -o addopts='' --collect-only -q; if ($LASTEXITCODE -ne 0) { throw 'Backend collection failed' }
& $Py -m pytest backend/tests/p3 -o addopts='' --collect-only -q; if ($LASTEXITCODE -ne 0) { throw 'P3 collection failed' }
& $Py -m pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes -o addopts='' -q -ra
if ($LASTEXITCODE -ne 0) { throw 'D-09 guard failed' }
& $Py -m pytest backend/tests/p5/test_p5_state.py backend/tests/p5/test_p5_s1_tools.py backend/tests/p5/test_p5_run_foundation.py backend/tests/p5/test_p5_run_gate.py backend/tests/p5/test_p5_evidence_bridge.py -o addopts='' -q -ra
if ($LASTEXITCODE -ne 0) { throw 'Focused regression failed' }
& $Py -m pytest backend/tests -o addopts='' -q -ra; if ($LASTEXITCODE -ne 0) { throw 'Full backend regression failed' }
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\powershell\test_all.ps1
$QualityExit = $LASTEXITCODE
Write-Host ('test_all.ps1 exit=' + $QualityExit)
git rev-parse HEAD 'HEAD^{tree}'; git status --porcelain
Stop-Transcript
if ($QualityExit -ne 0) { throw 'Quality gate failed; preserve evidence and stop' }
```

`setup.ps1 -SkipDatabase` avoids migrating a persistent application database; `test_all.ps1` performs its Alembic smoke on a temporary DB and also runs the frontend gates. Do not use `-BackendOnly`. Record actual 1552/443 collection, pass/fail/skip totals and skipped node IDs/reasons, Python and Node versions, SHA/tree, native exit codes and the final quality summary. Optional Playwright is not requested and must be reported skipped, not passed. On an early failure preserve the transcript (invoke `Stop-Transcript` manually); do not upload `.env`, credentials, databases or real data. Windows, real OCR, browser, model and GPU were not executed in this increment. `GOLD-EX-11=FAIL / NOT PROVEN`; projection refusal, omission/P3 representability and checkpoint compatibility remain separately gated. `P5_S2_B1=ACCEPTED_MERGED`; `P5_S2_B2=FINAL_VERIFICATION_REQUIRED`; `P5=IN_REVIEW_NOT_ACCEPTED`; issue #14 remains open. No merge, approval or runtime activation. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-S2-B2 owner acceptance and Windows evidence record (2026-12-05)

### Scope, authority and restored entry

Repository owner `Muhammed-Fathi` (OWNER association) explicitly accepted the bounded integrated B2 capacity correction and D-09 correction in [OWNER-ACCEPT-P5-S2-B2-CAPACITY](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/52#issuecomment-7442556085), created/updated 2026-12-05T17:50:44Z. The accepted candidate is PR #52 entry HEAD `e552b8dd67b2d7cb6f2bf54d2c68049972fd4436`, tree `d26d58852acaed3900d6a06b88c311791e2d1b84`, with accepted main `0c9bb18f87e320f27b4ab9e4a39ac869a8dab2d5` as an ancestor. The owner authorizes only append-only records in this report and `PHASE_PROGRESS.md`; acceptance was recorded in the roadmap before this report append. This is bounded owner acceptance, not agent self-approval, a merge or overall Phase 5 acceptance.

At the first entry attempt the restored original checkout had local HEAD `91bbca728273b676f9669e3c39c597c44257849b`, shallow history, and eight unstaged tracked modifications; the agent correctly stopped under the exact-entry instruction. Central Engineering then explicitly authorized non-destructive recovery. Read-only discovery found no staged or non-ignored untracked paths; comparison with the published candidate tree's 306 blob entries showed all 306 tracked working-file contents match the published candidate, including the eight modified paths. No unpublished tracked content or non-ignored untracked work was identified; ignored files were not inspected. The original checkout and all its contents were left untouched. A fresh isolated full-history clone of the same assigned branch at `/tmp/p5-b2-owner-acceptance-clone` established the clean exact entry HEAD/tree above, live remote/PR identity and accepted-main ancestry from actual Git history. This is an execution-environment recovery only, not a new branch or an incorporation of other changes.

### Owner-executed Windows evidence — reviewed by Central Engineering, not executed by Arena

Central Engineering reviewed both the owner's PowerShell transcript and separately supplied complete console output. The transcript omitted some native console output; the separately supplied console output supplied the missing results. These are owner-executed results as reported and independently reviewed by Central Engineering; Arena did not execute Windows or independently retrieve those files in this continuation.

| Evidence | Owner result |
|---|---|
| Platform | Windows build 22621; PowerShell 5.1; Python 3.12.9; Node v24.15.0 |
| Setup and dependencies | Setup PASS in 131 seconds; hash-locked dependencies installed; `pip check` reports no broken requirements |
| Collection | Whole backend 1552; P3 443 |
| D-09 / focused | D-09 1 passed in 9.33 seconds; focused regression 312 passed in 138.71 seconds |
| Full backend | 1548 passed, 0 failed, 4 skipped in 797.95 seconds |
| Skip identities | Four POSIX fake-engine cases in `backend/tests/p3/test_p3_ocr_integration.py`, lines 382, 425, 458 and 932 |
| Frontend | 13 passed |
| Migration / API / scanner | Disposable migration upgrade/downgrade/upgrade PASS; OpenAPI 17 paths, 18 operations, 43 schemas; scanner PASS |
| Full quality gate | 12 PASS, 0 FAIL, 1 SKIP in 875.5 seconds; `QUALITY_GATE_EXIT=0`; `B2_WINDOWS_VERIFICATION=PASS` |
| Optional gate / identity | Playwright NOT EXECUTED; entry and final HEAD/tree matched the accepted candidate; final clean-worktree gate passed |

The four skipped tests and optional Playwright were not passed. No new live OCR success is claimed; `GOLD-EX-11=FAIL / NOT PROVEN` remains unchanged. The owner explicitly accepts the actual Windows **Node 24** result together with the successful exact-head hosted **Node 22** frontend evidence for this bounded increment only. This does not claim fresh local Windows Node 22 verification or general Node 24 platform compatibility. No additional Windows run is required solely for this documentation-only continuation if accepted executable equality is established.

### Hosted entry evidence and continuation checks

On entry HEAD `e552b8dd67b2d7cb6f2bf54d2c68049972fd4436`, GitHub Actions job metadata shows success for [push CI 47543093273](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47543093273) (backend Python 3.12 job 145745543154, frontend Node 22 job 145745543457) and [PR CI 47543101458](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47543101458) (backend job 145745569520, frontend job 145745569787). Both backend jobs report successful Ruff lint/format, backend tests, migration smoke, OpenAPI and scanner; both frontend jobs report ESLint, TypeScript, Vitest and production build success. Central Engineering independently retrieved the push backend log and confirmed `APP_GIT_SHA` matches the accepted HEAD and Python 3.12.16 was used; this log finding is attributed to Central Engineering, not Arena's raw-log retrieval. Quiet hosted output is not used to infer per-test totals.

For the documentation continuation, Linux CPython 3.11.2 used an external venv with the unchanged locked dependencies installed by `/usr/bin/python -m pip install --no-deps --require-hashes --only-binary=:all: --index-url https://pypi.org/simple --target /tmp/p5-b2-accept-venv/lib/python3.11/site-packages -r requirements/requirements-dev.lock` (exit 0). `/tmp/p5-b2-accept-venv/bin/python -m pytest -o addopts='' -o cache_dir=/tmp/p5-b2-accept-cache -q backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` exited 0: 1 passed in 6.07 seconds. Separate entry-archive and current-tree `... -m pytest -o addopts='' -o cache_dir=<external-cache> --collect-only -q backend/tests` runs exited 0 and produced identical ordered node-ID lists: 1552 total, P2 284, P3 443, P4 379, P5 312, other 134. `/tmp/p5-b2-accept-venv/bin/python scripts/python/scan_repository.py`, `git diff --check`, `... -m ruff check .`, and `... -m ruff format --check .` exited 0 (scanner 306 tracked files; 151 files already formatted). The ellipses denote the same external venv interpreter. These are supplementary local checks, not a new Windows run or final hosted CI result.

Before the continuation commit, exact byte-prefix and recursive Git tree comparisons must verify both old documentation blobs are preserved as prefixes and every other tree entry, including handoff, source, tests, fixtures, dependencies, migrations, guards and CI configuration, is unchanged. This report is written before publication and does not claim future final-head CI results; the PR continuation evidence comment must provide final HEAD/tree, parent and exact push/PR jobs after observing them.

**Boundaries:** owner acceptance covers B2 capacity only, pending owner-controlled integration. Producer projection refusal, omission boundaries, P3 representability, checkpoint compatibility and all subsequent obligations remain separately gated. No new functionality, dependency, migration, guard, runtime activation, external communication, future-phase work, agent merge or overall Phase 5 acceptance. `P5_S2_B1=ACCEPTED_MERGED`; `P5_S2_B2_CAPACITY=OWNER_ACCEPTED_PENDING_INTEGRATION`; `P5=IN_REVIEW_NOT_ACCEPTED`. Issue #14 stays open. ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.

## 20. P5-S2-B5-core implementation record — guarded demo reset against migration `0008` (2026-12-05)

- **Written owner authorization (recorded in `PHASE_PROGRESS.md` prior to code edits):** [OWNER-AUTHORIZE-P5-S2-B5-CORE, comment 7439358293](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/49#issuecomment-7439358293) (`Muhammed-Fathi`, `OWNER`, `2026-12-05T14:10:59Z`).
- **Baseline & branch:** baseline `91bbca728273b676f9669e3c39c597c44257849b` (tree `7f6fc8c5952e6030d0cfea3fbf246843b48c97ec`), assigned branch `arena/94fb0884-ai-doctor-followup-agent`. Published as a separate draft PR for independent review (not merged, not self-approved).
- **Exact changed paths (12 of 12 authorized; zero unauthorized files):**
  - Source (4): `backend/app/core/errors.py`, `backend/app/services/seed.py`, `backend/app/services/demo.py`, `backend/app/api/v1/demo/router.py`.
  - Tests (2): `backend/tests/p3/test_p3_ocr_provenance.py` (narrow H1a real stored-session fixture update only; test identity/purpose/assertions and P3 count `443` preserved), `backend/tests/p5/test_p5_s2_b5_reset.py` (new, `+43` synthetic tests).
  - Static contracts (4): `docs/contracts/API_CONTRACT.md`, `docs/contracts/DATA_DICTIONARY.md`, `docs/contracts/STATE_AND_GRAPH_CONTRACT.md` (reset semantics line only; issue-capacity untouched), `docs/contracts/openapi.phase0.yaml`.
  - Append-only records (2): `docs/phase-reports/PHASE_5_REPORT.md` (this §20), `docs/roadmap/PHASE_PROGRESS.md`.
- **Implemented behavior:**
  - `POST /api/v1/demo/reset` drops `PrincipalDep` (keeping router `Security(bearer_scheme)` OpenAPI metadata), extracts bearer tokens via `_bearer_token(request)` before any DB read/write, and delegates to `reset_demo_authenticated`.
  - `_require_clean_session` rejects active/dirty caller sessions (`db.in_transaction() or db.new or db.dirty or db.deleted`) with `400 E_VALIDATION` without committing or rolling back caller state.
  - Opens SQLite `BEGIN IMMEDIATE`, runs `db.expire_all()`, re-validates live stored `session` (`revoked_at IS NULL`, `created_at <= now < expires_at`) and active `user` (`is_active == 1`, live `role`) with zero `last_used_at` write on refusal, and preserves uniform `401 E_UNAUTHENTICATED` (`WWW-Authenticate: Bearer`), `403 E_FORBIDDEN`, and `403 E_DEMO_MODE_REQUIRED`.
  - Direct Python callers (`reset_demo`) enforce the same live stored-session and live-role verification with **no synthetic-principal bypass** (strategy **H1a**).
  - Same-connection SQLite reflection (`inspect(db.connection())`) in both `demo.py` and `seed.py` (verified single DBAPI connection checkout).
  - Exact migration-`0008` refusal inventory (`409 E_DEMO_RESET_BLOCKED`, neutral detail `"Persisted workflow history prevents demo reset."`): any row in the nine workflow/review tables (`workflow_run`, `run_selected_document`, `run_selected_observation`, `run_source_omission`, `run_gate_evaluation`, `run_gate_blocker`, `review_item`, `evidence_link`, `review_evaluation`) regardless of `workflow_run.status`; run-scoped `verification_issue` (`workflow_run_id IS NOT NULL`); workflow-scoped `audit_event` (`workflow_run_id IS NOT NULL OR lower(substr(event_type, 1, 9)) = 'workflow.'`). Unrelated P2/P3 `audit_event` rows are retained, document-only `verification_issue` rows (`workflow_run_id IS NULL`) are cleared, and **no disk files** (app DB, checkpoint DB, uploads, logs) are deleted.
  - Verified SQLite lock contention **only** (`sqlite_errorcode & 0xFF` in `{5, 6}` — `SQLITE_BUSY` / `SQLITE_LOCKED` including extended codes; strict prefix fallback `"database is locked"` / `"database table is locked"` / `"database schema is locked"` only when `sqlite_errorcode` is absent) maps to `503 E_DATABASE_BUSY` with `Retry-After: 1` and neutral detail. Unexpected schema/readonly/I/O/corrupt/full `OperationalError` failures propagate (`500 E_INTERNAL` over HTTP without `Retry-After`).
- **Actual OpenAPI delta (not byte-identical response contract):** structural totals remain `17 paths / 18 operations / 43 schemas` (`security: [{"bearerAuth": []}]` preserved), while `POST /api/v1/demo/reset` updated its `description` and `409` description (`E_DEMO_RESET_BLOCKED`) and **added** response `503` (`E_DATABASE_BUSY` with `Retry-After` header). Static `docs/contracts/openapi.phase0.yaml` updated `resetDemo` description and responses (`200`, `401`, `403`, `409`, `503` with `Retry-After`).
- **Actual F0 / reset race investigation (`B5_F0_FENCING=OPEN`) — including factual refinement:**
  - *Empty `document_ids=()` refinement:* unlike an earlier standalone `sqlite3` probe that simulated empty selection directly, live `create_run_foundation` rejects `document_ids=()` before any insert (`409 E_VALIDATION`, via `RecoverySelectionBlock("", "empty_selected_source_set")` at `backend/app/services/p4_recovery_selection_candidate.py:189-190`).
  - *Demonstrated unfenced F0 pre-INSERT TOCTOU race (`DELETE` and `WAL`):* unmodified `create_run_foundation` (zero production HTTP callers) lacks `BEGIN IMMEDIATE`. Under default `pysqlite` `isolation_level=""`, its auth/patient/document `SELECT`s leave `dbapi_connection.in_transaction == False`. In that window, a sibling locked `reset_demo_authenticated` commits `200 OK` (wiping the doctor session and deleting `document` while reseeding deterministic `user`/`patient` UUIDs). When F0 resumes with a deleted session, `INSERT INTO workflow_run` itself **succeeds**, and only the incidental downstream FK on `run_selected_document.document_id` aborts with an unhandled `IntegrityError` (not a typed `401`/`503`). Separately, if a sibling connection revokes the doctor session (without deleting `document`) inside the same pre-INSERT window, F0 **commits a durable ghost `workflow_run` without error**.
  - *B5-core guarantees (distinguished from F0 preventive fencing):* (a) mid-INSERT pre-COMMIT while F0 holds the implicit SQLite write lock, sibling reset returns `503 E_DATABASE_BUSY` (`Retry-After: 1`); (b) post-COMMIT once any `workflow_run` row exists, sibling reset deterministically refuses with `409 E_DEMO_RESET_BLOCKED`. B5-core alone does **not** provide preventive F0 write fencing (`B5_F0_FENCING=OPEN`).
- **Supplementary local verification (`/tmp/venv_b5`, CPython `3.11.2`, SQLite `3.40.1`; not a substitute for Python `3.12` CI or Windows owner verification):**
  - Collection pairing: baseline `1526` (`other 134, p2 284, p3 443, p4 379, p5 286`) -> `1569` (`other 134, p2 284, p3 443, p4 379, p5 329`); `1526/1526` retained, `0` removed, `+43` added (all in `backend/tests/p5/test_p5_s2_b5_reset.py`); P3 node IDs `443/443` byte-identical.
  - Focused B5 suite: `43 passed` (`exit 0`).
  - Phase suites: P2 `284 passed` (`exit 0`); P3 `442 passed, 1 failed` (`exit 1`, sole failure `test_handoff_test_count_matches_the_suite_it_describes` expecting `**1569 collected**` — P3 `**443**` passed); P4 `379 passed` (`exit 0`); P5 `329 passed` (`exit 0`).
  - Full backend regression: `1568 passed, 1 failed` (`exit 1`, sole failure the same unmodified `D-09` pairing guard at `backend/tests/p3/test_windows_ocr_acceptance.py:2196`; `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` intentionally untouched pending separate owner authorization).
  - Static checks: `ruff check .` PASS; `ruff format --check .` PASS (`152 files`); Alembic `upgrade head -> downgrade base -> upgrade head` + `check_alembic_smoke.py` PASS (`0008_p4_rb3_review_persistence`); `check_openapi.py` PASS (`17 paths / 18 operations, 43 schemas`); `yaml.safe_load(openapi.phase0.yaml)` PASS; `scan_repository.py` PASS.
- **Deferred mandatory prerequisite — minimal F0 hardening handoff (`B5_F0_FENCING=OPEN`):** add `BEGIN IMMEDIATE` writer-lock acquisition + caller transaction ownership rejection (`400 E_VALIDATION` without commit/rollback) + `db.expire_all()` + live stored doctor `session`/`user` verification against a caller-supplied live auth clock (`validation_clock` / `now`, distinct from `as_of_utc` if historical evaluation is supported) + SQLite lock-contention `503 E_DATABASE_BUSY` (`Retry-After: 1`) in `create_run_foundation`, reconciling call sites that open a read tx before calling F0. Exact minimal paths for that separate authorization: `backend/app/services/p5_run_foundation.py`, `backend/tests/p5/test_p5_run_foundation.py` (plus any F0 caller tests requiring committed sessions before entry), `backend/tests/p5/test_p5_s2_b5_reset.py` (converting the race test from open-race assertion to preventive-fencing assertion), and append-only `docs/phase-reports/PHASE_5_REPORT.md` / `docs/roadmap/PHASE_PROGRESS.md`.
- **Rollback plan:** `git revert <commit>` on branch `arena/94fb0884-ai-doctor-followup-agent` (or close the draft PR without merging); no schema migration was added or modified (`0008` unchanged), so no DB downgrade or file cleanup is required.
- **Preserved flags & status markers:** `P4=CONDITIONALLY_ACCEPTED_SYNTHETIC`, `GOLD-EX-11=FAIL/NOT PROVEN`, `RB3-75..77=DEFERRED`, `DR-006=PROHIBITED`, `c1-prime=REJECTED`, issue `#14=OPEN`, migration `0009` / B3 / B4 / C / D remain unauthorized and unstarted. **`B5_CORE=IMPLEMENTED_REVIEW_REQUIRED`**, **`B5_F0_FENCING=OPEN`**, **`P5=IN_REVIEW_NOT_ACCEPTED`**. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 21. P5-S2-B5-core-R1 — Bounded Post-Lock Authentication-Clock Correction (2026-12-05)

- **Written owner authorization (verified live before edits):** [OWNER-AUTHORIZE-P5-S2-B5-CORE-R1, PR #53 comment 7440563082](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/53#issuecomment-7440563082) by `Muhammed-Fathi` (`OWNER`, `2026-12-05T15:35:41Z`), recorded in `docs/roadmap/PHASE_PROGRESS.md` prior to any code edit.
- **Entry `HEAD` / tree & branch:** `6ea84ff8cc8d5e1b6a92c503b8cd75888bc8ca3f` / `acda103f61c8236271276586b9369d2cb3383a14`, branch `arena/94fb0884-ai-doctor-followup-agent` (draft PR `#53`, base `main` `91bbca728273b676f9669e3c39c597c44257849b`). Prior push CI run `47532039025` failed solely on unmodified `D-09` pairing guard (`1569 collected`).
- **Authorized path allowlist (7/7 only):**
  1. `backend/app/services/demo.py` — exported `ClockCallable = Callable[[], datetime]` and `INCOMPLETE_SCHEMA_DETAIL`; refactored `_run_reset_transaction` to take `sample_clock: ClockCallable` and invoke `_normalize_clock(sample_clock())` **strictly after** `BEGIN IMMEDIATE` succeeds and **before** `db.expire_all()` / authentication queries; refactored `reset_demo_authenticated` to require `clock: ClockCallable` (rejecting non-callable values with `400 E_VALIDATION` before opening any tx; skipping invocation on `503 E_DATABASE_BUSY` lock timeout); used that single post-lock UTC instant consistently across session-window validation (`created_at <= clock < expires_at`), `reset_demo_data`, `append_audit_event` (`demo.reset`), and `DemoResetOutcome.reset_at` (never conflated with historical `as_of_utc`); preserved direct `reset_demo(..., now: datetime)` explicitly documenting its trusted internal-call boundary (not re-sampled after lock wait, not for untrusted HTTP callers); hardened `has_active_workflow_state(db)` to fail closed with `500 E_INTERNAL` (`INCOMPLETE_SCHEMA_DETAIL`, neutral detail, zero silent skipping) when any required migration-`0008` refusal table or scoped column is absent.
  2. `backend/app/api/v1/demo/router.py` — replaced pre-sampled `Now` dependency with `live_clock() -> ClockCallable` returning `app.core.clock.utc_now` directly (zero new wall-clock primitives; unrelated `app.api.v1.auth.dependencies.current_time` left untouched) and `LiveClock = Annotated[ClockCallable, Depends(live_clock)]`, overridable via `app.dependency_overrides[live_clock]`.
  3. `backend/tests/p2/test_p2_http_routes.py` — **fixture-only** update in `_client` adding `app.dependency_overrides[live_clock] = lambda: (lambda: FIXED_NOW)`; zero test identities, names, or assertions modified.
  4. `backend/tests/p5/test_p5_s2_b5_reset.py` — wired `_make_client` to `live_clock` (with optional `live_clock_provider` hook), updated 6 `reset_demo_authenticated` calls from `now=` to `clock=lambda: ...`, preserved all 43 pre-R1 test node IDs (including open F0 race tests), and added **11** deterministic zero-sleep test cases (see collection diff below).
  5. `docs/contracts/API_CONTRACT.md` — updated §2.7 reset contract for post-lock live clock sampling, single post-lock transaction instant semantics (distinct from historical `as_of_utc`), fail-closed incomplete-`0008` refusal schema (`500 E_INTERNAL`), and trusted direct-service boundary.
  6. `docs/phase-reports/PHASE_5_REPORT.md` — this append-only section (§21).
  7. `docs/roadmap/PHASE_PROGRESS.md` — append-only R1 authorization and execution records.
- **Migrated-`0008` refusal inventory audit (all 24 tables in `alembic upgrade head` `0008_p4_rb3_review_persistence`, 36 triggers):**
  - Metadata (2, preserved): `alembic_version`, `schema_meta`.
  - Unconditional workflow/review refusal tables (9, any row refuses `409 E_DEMO_RESET_BLOCKED` regardless of `workflow_run.status`): `workflow_run`, `run_selected_document`, `run_selected_observation`, `run_source_omission`, `run_gate_evaluation`, `run_gate_blocker`, `review_item`, `evidence_link`, `review_evaluation`.
  - Scoped hybrid tables (2): `verification_issue` (refuse when `workflow_run_id IS NOT NULL`; otherwise cleared), `audit_event` (refuse when `workflow_run_id IS NOT NULL` or `lower(substr(event_type, 1, 9)) = 'workflow.'`; otherwise preserved).
  - Eligible demo/P3 reset tables (11, cleared in FK-safe order): `checkin_idempotency`, `session`, `observation`, `fact_verification`, `extracted_fact`, `extraction_attempt`, `document_page_text`, `document`, `encounter`, `patient`, `user`.
  - *Partial-schema honesty & additional scope outside R1:* `has_active_workflow_state(db)` no longer silently skips missing refusal tables or scoped columns (fails closed with `500 E_INTERNAL`; verified for dropped `workflow_run`, `review_evaluation`, and `verification_issue`). Partial schemas are **not** valid runtime acceptance of a malformed `0008` database. Three remaining integrity checks lie outside the 7 authorized R1 paths and are reported as separate future scope: (a) `backend/app/services/seed.py` conditional `if ... in present:` table deletes (excluded path), (b) runtime `alembic_version == '0008_p4_rb3_review_persistence'` pinning (distinguishing migrated runtime DBs from `Base.metadata.create_all` unit fixtures), and (c) verifying all 36 SQLite immutability/scope trigger definitions in `sqlite_master`.
- **Formal withdrawal of earlier unsupported empty-document ghost-run claim:** the earlier standalone `sqlite3` probe claim that `create_run_foundation` could insert a ghost `workflow_run` with empty `document_ids=()` is **formally withdrawn** as unsupported against the live service. Live `create_run_foundation` rejects `document_ids=()` before any insert with `409 E_VALIDATION` (`empty_selected_source_set` at `backend/app/services/p4_recovery_selection_candidate.py:189-190`). Both genuine open F0 race tests with a verified document remain preserved and reproducible: (1) pre-INSERT concurrent reset allows `INSERT INTO workflow_run` to execute past the deleted session before failing incidentally on downstream FK `run_selected_document.document_id` (`IntegrityError`), and (2) pre-INSERT concurrent session revocation commits a durable ghost `workflow_run`.
- **Exact AST `create_run_foundation` call-site inventory (0 production callers, 19 test call sites across 10 files; all share identical signature `(db, *, principal, patient_id, document_ids, observation_ids, omissions, client_request_id, as_of_utc)`):**
  - `backend/tests/p4/test_p4_rb3_migration_guards.py`: 1 (`:202`, shared `db`, immediate `db.commit()`).
  - `backend/tests/p4/test_p4_rb3_review_persistence.py`: 4 (`:232`, `:378` shared `db`; `:1337`, `:2759` fresh `Session`/`get_session_factory`; all commit immediately after).
  - `backend/tests/p4/test_p4_rb4_run_backed_gold.py`: 1 (`:382`, fresh `Session`, immediate `commit()`).
  - `backend/tests/p4/test_p4_run_bound_preview.py`: 1 (`:166`, shared `db`, immediate `commit()`).
  - `backend/tests/p5/test_p5_evidence_bridge.py`: 1 (`:155`, shared `db`, immediate `commit()`).
  - `backend/tests/p5/test_p5_run_foundation.py`: 2 (`:158` `_start` helper where callers control `commit()`/`rollback()`; `:317` intentionally dirty ORM session expecting `ApiError`).
  - `backend/tests/p5/test_p5_run_gate.py`: 1 (`:164`, shared `db`, immediate `commit()`).
  - `backend/tests/p5/test_p5_s1_tools.py`: 1 (`:279`, fresh `Session`, immediate `commit()`).
  - `backend/tests/p5/test_p5_s2_b5_reset.py`: 6 (`:817`, `:1004`, `:1843`, `:1908`, `:1967`, `:2070`, fresh `factory()` sessions; `:1967` intentionally holds uncommitted write tx across mid-INSERT reset `503` check).
  - `backend/tests/p5/test_p5_state.py`: 1 (`:2388`, fresh `Session`, immediate `commit()`).
  - *Minimal deferred F0 hardening handoff (no F0 code edited in R1):* under a separate owner-authorized PR, update `backend/app/services/p5_run_foundation.py` to: (1) enforce clean-session ownership (`400 E_VALIDATION` if `db.in_transaction()` or staged ORM state, without commit/rollback — reconciling the 6 shared-`db` test helpers above to commit/close prior read transactions before entry), (2) acquire SQLite `BEGIN IMMEDIATE` (mapping verified lock contention to `503 E_DATABASE_BUSY` + `Retry-After: 1`) and call `db.expire_all()`, (3) separate live auth clock (`auth_clock: ClockCallable` sampled post-lock for HTTP, or explicit live `auth_now: datetime` on the trusted internal boundary) from historical evaluation clock `as_of_utc`, (4) re-validate live stored `session` (`revoked_at IS NULL`, `created_at <= auth_time < expires_at`) and active doctor `user` under the lock, and (5) execute selection validation and `INSERT` atomically inside that single locked transaction before committing (or convert `test_p5_s2_b5_reset.py` open-race tests to preventive-fencing assertions).
- **Supplementary local verification (`/tmp/venv_b5`, CPython `3.11.2`, SQLite `3.40.1`; CI runs Python `3.12`):**
  - Collection diff vs pre-R1 (`6ea84ff8`): `1569` (`other 134, p2 284, p3 443, p4 379, p5 329`) -> **`1580`** (`other 134, p2 284, p3 443, p4 379, p5 340`); delta **`+11`** (delta vs `main` `91bbca72` `1526`: **`+54`**, all in `backend/tests/p5/test_p5_s2_b5_reset.py`); `0` removed/renamed (`1569/1569` retained; P2 `284/284` and P3 `443/443` byte-identical).
  - Added tests (`+11`): `test_live_clock_production_provider_uses_app_core_clock_utc_now`, `test_http_reset_session_valid_at_entry_but_expired_when_lock_acquired_returns_401[exact_expiry-3600|past_expiry-3601]`, `test_http_reset_session_still_valid_after_lock_wait_uses_post_lock_timestamp`, `test_http_reset_clock_not_sampled_on_lock_contention_503`, `test_http_reset_revoked_during_lock_wait_fails_closed_401`, `test_http_reset_downgraded_during_lock_wait_fails_closed_403`, `test_reset_demo_authenticated_rejects_non_callable_clock_without_opening_tx`, `test_malformed_0008_missing_refusal_table_fails_closed_with_500[workflow_run|review_evaluation|verification_issue]`.
  - Focused suite (`test_p5_s2_b5_reset.py` + `test_p2_http_routes.py` + `test_p2_seed_reset.py` + `test_p3_ocr_provenance.py`): **`132 passed`** (`exit 0`, `60.27s`), incl. `54/54` in `test_p5_s2_b5_reset.py`.
  - Full backend regression: **`1579 passed, 1 failed, 0 errors, 0 skipped`** (`exit 1`), sole failure = expected unmodified `D-09` pairing guard at `backend/tests/p3/test_windows_ocr_acceptance.py:2196` expecting `**1580 collected**` (`docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` intentionally excluded).
  - Static checks: `ruff check .` PASS; `ruff format --check .` PASS (`152 files`); Alembic `upgrade head -> downgrade base -> upgrade head` + `check_alembic_smoke.py` PASS (`0008_p4_rb3_review_persistence`, 24 tables); `check_openapi.py` PASS (`17 paths / 18 operations, 43 schemas`); `scan_repository.py` PASS.
- **Preserved flags & closing status markers:** `P4=CONDITIONALLY_ACCEPTED_SYNTHETIC`, `GOLD-EX-11=FAIL/NOT PROVEN`, `RB3-75..77=DEFERRED`, `DR-006=PROHIBITED`, `c1-prime=REJECTED`, `#14=OPEN`. **`B5_CORE=REVIEW_REQUIRED`**, **`B5_F0_FENCING=OPEN`**, **`P5=IN_REVIEW_NOT_ACCEPTED`**. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-S2-B5-core integration with owner-merged main (B1 + B2 capacity) (2026-12-05)

- **Written owner authorization (verified live and recorded in `docs/roadmap/PHASE_PROGRESS.md` in commit `c40c68706bdb3dd71d8d837e5bda08f96ce3a582` before merge):** [OWNER-AUTHORIZE-P5-S2-B5-CORE-INTEGRATION, PR #53 comment 7442993708](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/53#issuecomment-7442993708) by `Muhammed-Fathi` (`OWNER`, `2026-12-05T18:17:17Z`).
- **Environment recovery note:** the restored sandbox checkout (`/home/user/AI-Doctor-FollowUp-Agent`) was shallow at base `91bbca728273b676f9669e3c39c597c44257849b` with 13 snapshot-reconstructed working-tree files. Read-only byte-for-byte comparison of all 307 files against published B5-R1 `001f25224a457ef7828e2cf228a51c7e0f44e056` confirmed **`0` content diffs** (no unpublished local work, no unknown local changes). Per authorization, integration was executed in an isolated, full-history (`is-shallow-repository=false`) clone of `arena/94fb0884-ai-doctor-followup-agent` (`/tmp/b5_integration_clone`), leaving the original checkout untouched with zero destructive reset, `git clean`, forced checkout, or history rewrite.
- **Verified commit identities & ancestry:**
  - Common merge-base: `91bbca728273b676f9669e3c39c597c44257849b` (tree `7f6fc8c5952e6030d0cfea3fbf246843b48c97ec`).
  - B5-R1 entry `HEAD` / tree: `001f25224a457ef7828e2cf228a51c7e0f44e056` / `30ccfeef46f01bd1ded548a46072b3db791ae45d`.
  - Pre-merge owner-authorization commit: `c40c68706bdb3dd71d8d837e5bda08f96ce3a582` (`docs/roadmap/PHASE_PROGRESS.md`, `+7/-0`).
  - Accepted `main` `HEAD` / tree: `4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81` / `8247d6a90a72f25cf3028da4b60417968920001e`.
  - Accepted B1 `HEAD` (ancestor of `main`): `5744a6c39059d10fc1e27baacc01fd6964c6fc70` (tree `8afef08b804a69fb04921a0febdeabf44edb5250`, PR `#51`, merged via `0c9bb18f87e320f27b4ab9e4a39ac869a8dab2d5` at `2026-12-05T16:12:24Z`).
  - Accepted B2 capacity `HEAD` (ancestor of `main`): `ed4e30d8cd56135b7439256c8b0bf866bbfa45cf` (tree `8247d6a90a72f25cf3028da4b60417968920001e`, PR `#52`, merged via `4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81` at `2026-12-05T18:15:09Z`).
  - Normal non-rewriting merge commit / tree: `e69117e4572ae8b3f3e7aaa78e9385c2d9653545` / `4e5508eb393017e33e7d25193a05e5f1dbcc9680` (parents `c40c68706bdb3dd71d8d837e5bda08f96ce3a582` and `4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81`).
- **Conflict resolution & byte-for-byte executable preservation:**
  - Zero executable Python or test file conflicts. All 4 B1/B2 Python files (`backend/app/agents/state.py`, `backend/app/services/p5_run_gate.py`, `backend/tests/p5/test_p5_run_gate.py`, `backend/tests/p5/test_p5_state.py`) and untouched `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` match `4d2f4b27` byte-for-byte (`MAX_BLOCKING_FACTS=40`, `MAX_GATE_ISSUES=220`, `STATE_SCHEMA_VERSION=1.0.0`).
  - All 7 B5 Python files (`backend/app/api/v1/demo/router.py`, `backend/app/core/errors.py`, `backend/app/services/demo.py`, `backend/app/services/seed.py`, `backend/tests/p2/test_p2_http_routes.py`, `backend/tests/p3/test_p3_ocr_provenance.py`, `backend/tests/p5/test_p5_s2_b5_reset.py`) and 3 non-overlapping contract docs (`API_CONTRACT.md`, `DATA_DICTIONARY.md`, `openapi.phase0.yaml`) match `001f2522` byte-for-byte (`live_clock() is utc_now`, `WORKFLOW_HISTORY_TABLES` = 9).
  - `docs/contracts/STATE_AND_GRAPH_CONTRACT.md` auto-merged cleanly (preserving B5-core line 524 retention semantics and B2 line 659+ `MAX_GATE_ISSUES=220` amendment verbatim).
  - Exact merge conflicts (`2` pure-EOF append docs): `docs/phase-reports/PHASE_5_REPORT.md` (base `255`L + verbatim `main` `366`L + verbatim B5 `71`L = `692`L) and `docs/roadmap/PHASE_PROGRESS.md` (base `1884`L + verbatim `main` `78`L + verbatim B5 + integration auth `39`L = `2001`L). Zero lines were removed or edited from either side; original section numbering was preserved verbatim matching B2's prior integration convention.
- **Measured collection & complete node-ID inventory (disposable hash-locked `/tmp/venv_b5`, Linux CPython `3.11.2`, SQLite `3.40.1`; supplementary to Python `3.12` CI and external Windows verification):**
  - Common baseline (`91bbca72`): `1526` (`other 134, p2 284, p3 443, p4 379, p5 286`).
  - Accepted `main` (`4d2f4b27`): `1552` (`other 134, p2 284, p3 443, p4 379, p5 312`; `+26`: `test_p5_run_gate.py +20`, `test_p5_state.py +6`).
  - Standalone B5-R1 (`001f2522`): `1580` (`other 134, p2 284, p3 443, p4 379, p5 340`; `+54`: `test_p5_s2_b5_reset.py +54`).
  - Disjointness: `|main ∩ B5-R1| = 1526`, `|main ∪ B5-R1| = 1606`, `0` collisions.
  - **Actual integrated collection (`e69117e4`):** **`1606`** (`other 134, p2 284, p3 443, p4 379, p5 366`; exact set equality `integrated == main ∪ B5-R1`, `0` missing, `0` extra, `0` duplicates). P5 by file: `test_p5_evidence_bridge.py` `17`, `test_p5_run_foundation.py` `18`, `test_p5_run_gate.py` `44`, `test_p5_s1_tools.py` `54`, `test_p5_s2_b5_reset.py` `54`, `test_p5_state.py` `179`.
- **Actual test & static-check results (local CPython `3.11.2` / SQLite `3.40.1`, `/tmp/venv_b5`):**
  - `ruff check .`: PASS (`All checks passed!`).
  - `ruff format --check .`: PASS (`152 files already formatted`).
  - Disposable Alembic smoke (`upgrade head -> downgrade base -> upgrade head` + `check_alembic_smoke.py`): PASS (`0008_p4_rb3_review_persistence`, 24 tables).
  - `scripts/python/check_openapi.py`: PASS (`17 paths / 18 operations, 43 schemas`); `yaml.safe_load(docs/contracts/openapi.phase0.yaml)`: PASS (`3.1.0`, `30` paths).
  - `scripts/python/scan_repository.py`: PASS (`307 tracked files; 7 secret patterns, 4 claim patterns`).
  - Focused B5 (`test_p5_s2_b5_reset.py`): **`54 passed in 14.74s`** (`exit 0`) — covers all 14 B5 regression obligations (incl. post-lock live clock sampling, lock-wait expiry/revocation/downgrade, `409 E_DEMO_RESET_BLOCKED`, `503 E_DATABASE_BUSY` + `Retry-After: 1`, incomplete-schema `500 E_INTERNAL`, caller-tx preservation, audit/disk retention, atomic rollback, clean reset, and preserved open F0 race witnesses).
  - Focused B1/B2 (`test_p5_run_gate.py`, `test_p5_state.py`): **`223 passed in 16.56s`** (`exit 0`).
  - P2 regression (`backend/tests/p2`): **`284 passed in 42.51s`** (`exit 0`).
  - P3 regression (`backend/tests/p3`): **`442 passed, 1 failed in 95.42s`** (`exit 1`, sole failure `D-09` pairing guard below; P3 `**443**` passed).
  - Full backend regression (`pytest -q`): **`1605 passed, 1 failed in 254.94s`** (`0 errors, 0 skipped`, `exit 1`). Sole failure: unmodified `D-09` guard `backend/tests/p3/test_windows_ocr_acceptance.py:2196::test_handoff_test_count_matches_the_suite_it_describes` (`AssertionError: handoff should quote the whole-backend collection 1606`; untouched `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` currently records `**1552 collected**` pending separate owner authorization).
- **Updated integrated F0 (`create_run_foundation`) AST call-site inventory (`F0_PREVENTIVE_FENCING=OPEN`, untouched):** **`22` test call sites across `10` files (`0` production callers)** — up `+3` from standalone B5-R1's `19` due to merged B1 (`test_p5_run_gate.py:620`, prior `:164` now `:174`) and merged B2 (`test_p5_state.py:3809, 3978`), with B5-R1 line numbers in `test_p5_s2_b5_reset.py` at `[825, 1012, 1851, 1916, 1975, 2078]`. Minimal preventive-fencing design remains as documented in §21 (clean-session gate, `BEGIN IMMEDIATE`, `503 E_DATABASE_BUSY`, live post-lock `auth_clock` distinct from historical `as_of_utc`, live doctor `session`/`user` revalidation, atomic validation + inserts).
- **Status markers:** `P5_S2_B1=ACCEPTED_MERGED` | `P5_S2_B2_CAPACITY=ACCEPTED_MERGED` | `P5_S2_B5_CORE=INTEGRATION_REVIEW_REQUIRED` | `F0_PREVENTIVE_FENCING=OPEN` | `P5=IN_REVIEW_NOT_ACCEPTED`. Preserved: `P4=CONDITIONALLY_ACCEPTED_SYNTHETIC`, `GOLD-EX-11=FAIL/NOT PROVEN`, `RB3-75..77=DEFERRED`, `DR-006=PROHIBITED`, `c1-prime=REJECTED`, `#14=OPEN`. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-S2-B5-core integrated D-09 correction and verification (2026-12-05)

- **Written owner authorization (verified live and recorded in `docs/roadmap/PHASE_PROGRESS.md` in commit `52d87b99636f2a21388d700df8edc104e7e3545e` before appending `PHASE_3_WINDOWS_ACCEPTANCE.md`):** [OWNER-AUTHORIZE-P5-S2-B5-CORE-D09-1606-443, PR #53 comment 7443398135](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/53#issuecomment-7443398135) by `Muhammed-Fathi` (`OWNER`, `2026-12-05T18:44:57Z`).
- **Verified entry candidate:** `HEAD` `285f721ea5333f326d917d0c379fab5a340bced0`, tree `09f788d2ccc5ebd3d490c189cf57ee7dc6d1611f`, accepted integration base `main` `4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81` (branch `arena/94fb0884-ai-doctor-followup-agent`, draft PR `#53`). Executed in the isolated full-history clone `/tmp/b5_integration_clone`; restored shallow checkout `/home/user/AI-Doctor-FollowUp-Agent` left untouched.
- **Prior hosted CI raw-log verification (attributed to Central Engineering):**
  - Push backend job [145780159566](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47554070671/job/145780159566) (`APP_GIT_SHA` `285f721ea5333f326d917d0c379fab5a340bced0`) and PR backend job [145780179459](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47554076952/job/145780179459) (test-merge `APP_GIT_SHA` `0fb8b65ea5bdb858470e447e03cf44f610fbf2a3`): Central Engineering independently retrieved both logs and confirmed the sole failing test in each was the unmodified `D-09` guard requiring `1606` (both frontend jobs succeeded). Raw log download remains blocked inside the sandbox allowlist.
- **Authorized append-only paths changed vs `285f721e` (3/3 only; exact byte-prefix preservation verified on all 3; 304/304 remaining Git tree entries identical):**
  - `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` (collection-only pairing note: **`1606 collected`**, of which **`443`** are P3; not a Windows execution or OCR acceptance claim).
  - `docs/phase-reports/PHASE_5_REPORT.md` (this append-only section).
  - `docs/roadmap/PHASE_PROGRESS.md` (pre-edit authorization record in `52d87b99` + verification record below).
- **Reconfirmed collection & complete node-ID equality (disposable hash-locked `/tmp/venv_b5`, Linux CPython `3.11.2`, SQLite `3.40.1` — supplementary to Python `3.12` CI and external Windows verification):**
  - Whole backend: **`1606 collected`** — `other: 134`, `p2: 284`, `p3: 443`, `p4: 379`, `p5: 366`.
  - Exact set equality against union of accepted `main` (`4d2f4b27`, `1552`) and standalone B5-R1 (`001f2522`, `1580`): **`True`** (`0` missing, `0` extra, `0` duplicates, `1526` shared).
- **Actual local regression & static-check results (all `exit 0`; no Windows execution performed):**
  - Targeted `D-09` guard (`test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes`): **`1 passed in 5.93s`**.
  - Focused B5 (`test_p5_s2_b5_reset.py`): **`54 passed in 15.88s`**.
  - Focused B1/B2 (`test_p5_run_gate.py`, `test_p5_state.py`): **`223 passed in 16.67s`**.
  - Full P5 (`backend/tests/p5`): **`366 passed in 59.05s`**.
  - Full P2 (`backend/tests/p2`): **`284 passed in 44.83s`**.
  - Full P3 (`backend/tests/p3`): **`443 passed in 96.14s`**.
  - Full backend regression (`pytest -o addopts="" -q --tb=short`): **`1606 passed in 254.89s (0:04:14)`** (`0` failed, `0` skipped, `0` errors).
  - `ruff check .` PASS; `ruff format --check .` PASS (`152 files`); disposable Alembic smoke (`upgrade head -> downgrade base -> upgrade head` + `check_alembic_smoke.py`) PASS (`0008_p4_rb3_review_persistence`, 24 tables); `check_openapi.py` PASS (`17 paths / 18 operations, 43 schemas`); `yaml.safe_load(openapi.phase0.yaml)` PASS (`3.1.0`, `30` paths); `scan_repository.py` PASS (`307 tracked files`).
- **Preserved unresolved obligations (none closed here):** `F0_PREVENTIVE_FENCING=OPEN` (both open F0 race witnesses and integrated **22-call-site** AST handoff across 10 test files / 0 prod callers preserved), remaining B2 typed producer projection refusal, omission boundaries & P3 representability, additional schema-integrity obligations (`seed.py` conditional deletes, runtime `alembic_version` pinning, 36-trigger integrity checks), migration `0009`, B3/B4/C/D, checkpoint compatibility, and clinical-safety boundaries (`GOLD-EX-11=FAIL/NOT PROVEN`, `P4=CONDITIONALLY_ACCEPTED_SYNTHETIC`, `RB3-75..77=DEFERRED`, `DR-006=PROHIBITED`, `c1-prime=REJECTED`, `#14=OPEN`).
- **Status markers:** `P5_S2_B1=ACCEPTED_MERGED` | `P5_S2_B2_CAPACITY=ACCEPTED_MERGED` | `P5_S2_B5_CORE=FINAL_VERIFICATION_REQUIRED` | `F0_PREVENTIVE_FENCING=OPEN` | `P5=IN_REVIEW_NOT_ACCEPTED`. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-S2-B5-core owner acceptance and Windows evidence record (2026-12-05)

- **Written owner acceptance (verified live and recorded in `docs/roadmap/PHASE_PROGRESS.md` first):** [OWNER-ACCEPT-P5-S2-B5-CORE, PR #53 comment 7443993754](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/53#issuecomment-7443993754), posted by `Muhammed-Fathi` (`OWNER`) at `2026-12-05T19:26:46Z` (updated `2026-12-05T19:26:46Z`).
- **Accepted executable candidate identity:**
  - Branch / PR: `arena/94fb0884-ai-doctor-followup-agent` / PR `#53` (draft, unmerged, mergeable).
  - Accepted `HEAD` / tree: `9e6285a1e5208f1baaa7c7b24b9b292809b9c0a6` / `f12b986ecf6b7584f7b2bbd2dafc23b5803c260b`.
  - Accepted integration base (`main`): `4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81` (ancestors include accepted B1 `5744a6c39059d10fc1e27baacc01fd6964c6fc70` and accepted B2 capacity `ed4e30d8cd56135b7439256c8b0bf866bbfa45cf`).
  - Recovery disposition: executed inside the verified isolated full-history clone `/tmp/b5_integration_clone` (`is-shallow-repository=false`); the restored shallow sandbox checkout `/home/user/AI-Doctor-FollowUp-Agent` (`91bbca728273b676f9669e3c39c597c44257849b`, 13 entries) was preserved untouched with zero destructive reset, `git clean`, forced checkout, history rewrite, or force-push.
- **Verified owner Windows evidence (owner execution reviewed by Central Engineering across three initial evidence files and corrected targeted retest console output; NOT executed by Arena):**
  - *Environment:* Windows build `22621`, PowerShell `5.1`, Python `3.12.9`, Node `v24.15.0`. Existing hash-locked B2 environment was reused after dependency equality verification (`pip check`: PASS / no broken requirements). Application import verified from the exact verification checkout.
  - *Measured collection:* whole backend `1606`, P3 `443`.
  - *Initial full backend regression (failed-run evidence preserved verbatim):* **`1601 passed, 1 failed, 4 skipped`** in **`848.33s`**. The four skips were the documented POSIX fake-OCR-engine `@pytest.mark.skipif` cases in `backend/tests/p3/test_p3_ocr_integration.py` at lines `382`, `425`, `458`, and `932`.
  - *Initial quality-gate invocation (preserved verbatim):* **`11 PASS, 1 FAIL, 1 optional Playwright SKIP`** in **`907.9s`**, **`QUALITY_GATE_EXIT=1`**. Frontend: **`13 passed`**. All non-backend mandatory gates passed (Ruff lint, Ruff format, migration smoke, OpenAPI contract check, repository scanner). Playwright was not executed (optional gate skipped).
  - *Root-cause reconciliation of the sole failed test:* `backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` failed with `AssertionError: could not parse collection output`. The initial verification command supplied by Central Engineering introduced `PYTEST_ADDOPTS="-o addopts=--strict-markers -ra"`, which propagated into the guard's nested pytest subprocess and changed the expected per-file collection-count output into individual node-ID output. The collected P3 total remained `443`. This failure was **neither** the previously corrected D-09 collection-pairing mismatch **nor** an established B5 application defect.
  - *Corrected targeted retest:* after removing `PYTEST_ADDOPTS` and `PYTEST_PLUGINS`, the unchanged targeted D-09 test ran against the exact verified `HEAD`/`tree` with a clean tracked worktree verified before and after and zero repository edits: **`1 passed in 12.65s`**, **`D09_RETEST_EXIT=0`**, **`D09_RETEST=PASS`**.
  - *Explicit owner acceptance & qualifications:*
    - The owner explicitly accepts the **combined** Windows evidence across the two invocations: `1602` distinct test identities passed across the initial full run (`1601`) and corrected targeted retest (`1`), plus the `4` documented POSIX-only skips, plus all passing non-backend mandatory quality gates (`frontend 13 passed`, lint, format, migration smoke, OpenAPI, scanner).
    - This record explicitly preserves the failed initial invocation (`QUALITY_GATE_EXIT=1`, `1601 passed / 1 failed / 4 skipped`) and makes no claim that a single uninterrupted Windows regression passed, that initial `test_all.ps1` exited zero, that Playwright executed, or that local Windows Node 22 was tested.
    - The owner explicitly accepts the Windows Node `v24.15.0` result paired with successful hosted Node `22` CI for this bounded increment only (not a general runtime-matrix claim).
- **Verified entry hosted CI evidence (Python `3.12.16` backend raw logs independently retrieved by Central Engineering; Node `22` frontend jobs succeeded; no hosted per-test totals inferred from quiet logs):**
  - Push CI run [47556639045](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47556639045): `success` — backend job `145788284232` (`APP_GIT_SHA` `9e6285a1e5208f1baaa7c7b24b9b292809b9c0a6`, Python `3.12.16`), frontend job `145788284040` (Node `22`).
  - Pull request CI run [47556643997](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47556643997): `success` — backend job `145788300439` (test-merge `APP_GIT_SHA` `acf99477f83103f6810f4e560b984d76cec81de4`, Python `3.12.16`), frontend job `145788300692` (Node `22`).
- **Authorized documentation-only continuation boundary:** only `docs/roadmap/PHASE_PROGRESS.md` and `docs/phase-reports/PHASE_5_REPORT.md` are appended (exact byte-prefix preservation verified on both; `305 / 307` other Git tree entries — including `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md`, all tests, executable source, guards, migrations, requirements, and CI — remain byte-identical to `9e6285a1e5208f1baaa7c7b24b9b292809b9c0a6`). No additional owner Windows rerun is required solely for this documentation-only continuation provided executable-tree equality and exact-head hosted CI are verified.
- **Preserved unresolved obligations (none implemented or closed):**
  - `F0_PREVENTIVE_FENCING=OPEN` — both open F0 race witnesses in `backend/tests/p5/test_p5_s2_b5_reset.py` and the integrated **22-call-site** AST handoff across `10` test files (`0` production callers) remain open and separately gated.
  - Remaining B2 typed producer projection refusal.
  - Omission boundaries and P3 representability.
  - Additional schema-integrity obligations (`seed.py` conditional deletes, runtime `alembic_version` head pinning, 36-trigger completeness checks).
  - Migration `0009`, B3/B4/C/D, checkpoint compatibility, and preserved clinical-safety flags (`P4=CONDITIONALLY_ACCEPTED_SYNTHETIC`, `GOLD-EX-11=FAIL/NOT PROVEN`, `RB3-75..77=DEFERRED`, `DR-006=PROHIBITED`, `c1-prime=REJECTED`, `#14=OPEN`).
- **Required disposition:** `P5_S2_B1=ACCEPTED_MERGED` | `P5_S2_B2_CAPACITY=ACCEPTED_MERGED` | `P5_S2_B5_CORE=OWNER_ACCEPTED_PENDING_INTEGRATION` | `F0_PREVENTIVE_FENCING=OPEN` | `P5=IN_REVIEW_NOT_ACCEPTED`. Stopped for independent Central Engineering review and owner-controlled merge. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-F0 preventive fencing candidate (2026-12-05)

Implementation candidate for `OWNER-AUTHORIZE-P5-F0-PREVENTIVE-FENCING` ([PR #49 comment 7444191630](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/49#issuecomment-7444191630), `Muhammed-Fathi`/`OWNER`, `2026-12-05T19:41:23Z`, recorded in `docs/roadmap/PHASE_PROGRESS.md` in commit `cc25c5984ef0a43ebb308c0a8857b02a4ba115d0` **before** implementation). Draft PR only; no merge, no self-approval, no runtime activation, no Phase 5 acceptance.

- **Verified entry identity.** Immutable base `main` `c12446ee22fa5ce7419888732ad232388f820cbc` (tree `80d15c5ad013691ac6267bfe1f82631835cf0c62`), complete history (`448` commits, `is-shallow-repository=false` after `git fetch --unshallow`), clean worktree, accepted ancestry B1 (`0c9bb18f87e320f27b4ab9e4a39ac869a8dab2d5`, PR `#51`), B2 capacity (`4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81`, PR `#52`), B5-core/R1 (`c12446ee22fa5ce7419888732ad232388f820cbc`, PR `#53`). Execution branch `arena/ed4eb136-ai-doctor-followup-agent`; no previously merged Arena branch reused.
- **Established defect confirmed in source at entry.** `create_run_foundation` performed its persisted authority/source reads before any SQLite writer lock, and its clean-session check (`db.new or db.dirty or db.deleted`) did **not** reject an existing transaction — including the read-autobegin transaction `pysqlite` creates for a plain `SELECT`. Both open-race witnesses were reproduced as-is before the change: the reset interleaving between F0 validation and persistence, and a session revocation committing before F0's first write, which produced a durable unauthorized `workflow_run`.
- **F0 caller inventory reconfirmed from the exact starting tree (AST, `create_run_foundation` calls):** **`22` call sites across `10` files, `0` production callers**, with base line numbers `test_p4_rb3_migration_guards.py [202]`, `test_p4_rb3_review_persistence.py [232, 378, 1337, 2759]`, `test_p4_rb4_run_backed_gold.py [382]`, `test_p4_run_bound_preview.py [166]`, `test_p5_evidence_bridge.py [155]`, `test_p5_run_foundation.py [158, 317]`, `test_p5_run_gate.py [174, 620]`, `test_p5_s1_tools.py [279]`, `test_p5_s2_b5_reset.py [825, 1012, 1851, 1916, 1975, 2078]`, `test_p5_state.py [2388, 3809, 3978]`. After adaptation there are `24` test call sites across the same 10 files and still `0` production callers, because the two converted race witnesses now drive one extra sub-stage each (see below). No production caller was added or authorized.

### Transaction and clock design (as implemented in `backend/app/services/p5_run_foundation.py`)

- **F0-A clean transaction entry.** `_require_clean_entry` rejects pending `new`/`dirty`/`deleted` state, a nested transaction, and **any** `db.in_transaction()` — including a read-autobegin one — with the authorized neutral `400 E_VALIDATION`. It inspects in-memory session state only and runs before any database access, so a refusal never commits, rolls back, flushes or otherwise mutates caller-owned state.
- **F0-B writer serialization.** `_acquire_writer_lock` issues a real `BEGIN IMMEDIATE` on the session's own connection before the first persisted read, then asserts the DBAPI connection reports `in_transaction is True`. A non-SQLite dialect, a driver transaction already open, or a configuration where the driver stays in autocommit is refused neutrally instead of degrading silently; SQLAlchemy's logical autobegin is explicitly not accepted as fencing. `db.expire_all()` under the lock drops stale identity-map state.
- **F0-C two clocks.** New typed `AuthClockCallable` and `PRODUCTION_AUTH_CLOCK = app.core.clock.utc_now`. The callable is sampled **exactly once**, after lock acquisition and before the first authority read, and must return a timezone-aware `datetime` (naive/non-datetime/non-callable are neutral `400`s with no persistence). `as_of_utc` keeps its full historical evaluation meaning — persisted to `workflow_run.as_of_utc`/`started_at`/`updated_at`, recorded in the `workflow.run.started` audit event, and compared by idempotent replay.
- **P4 inspector contract accounted for explicitly.** Source inspection of `inspect_offline_recovery_selection` confirms `as_of_utc` is used **only** for the stored session window (`parse_utc(created_at) <= clock < parse_utc(expires_at)`); lineage, omission and blocker evaluation never read it. F0 therefore passes the sampled live authentication instant into that inspector and keeps the historical clock for persistence/audit/idempotency. The inspector's source, behaviour and out-of-scope status are unchanged (no edit to `p4_recovery_selection_candidate.py`).
- **F0-D live checks under the same lock.** `_authorize_locked` re-reads the stored session (belongs to principal, unrevoked, `created_at <= auth_clock < expires_at`), the stored user (exists, active, `doctor`), the principal's claimed authority, and the patient (exists, still assigned to that doctor, still `synthetic_fixture`) using `populate_existing`. No `last_used_at` write is introduced and no token or patient data is logged or echoed.
- **F0-E atomic persistence and ownership.** The service still never commits on success; the caller's commit/rollback boundary is preserved. Every failure path after clean entry rolls back only the transaction F0 established, so no partial run/manifest/omission/audit row and no held lock survive. Receipt shape, `WORKFLOW_VERSION` `1.0.0`, `STATE_SCHEMA_VERSION` `1.0.0`, `demo-policy-1.1.0`, `map-1.0.0`, replay and conflict semantics are unchanged; no graph run and no gate evaluation were added.
- **F0-F contention classification.** Only verified `SQLITE_BUSY`/`SQLITE_LOCKED` (`sqlite_errorcode & 0xFF in {5, 6}`, else a closed set of contention message prefixes) maps to `503 E_DATABASE_BUSY` with `Retry-After: 1`; other `OperationalError` instances propagate. B5 source is untouched and no shared helper was extracted.

### Authorized caller adaptations (10 test files; all unrelated assertions preserved)

Every adaptation is one of three deliberate, documented shapes — never a blind fixture commit: (a) a *committed* setup write followed by (b) an explicitly ended read transaction where a fixture genuinely needed one, and (c) a fresh session that never opened a transaction. Pinned primitives are read before the end of a transaction so no fixture autobegin can mask the state under test. `auth_clock=` was added with a synthetic instant distinct from `as_of_utc`.

| File | Call sites | Adaptation |
|---|---|---|
| `backend/tests/p4/test_p4_rb3_migration_guards.py` | 1 | New `_clean_boundary` helper; ids pinned before `commit()`; read transaction ended explicitly. |
| `backend/tests/p4/test_p4_rb3_review_persistence.py` | 4 | New `_clean_boundary`; explicit end of fixture read transactions; ids pinned inside `Session(engine)` sites. |
| `backend/tests/p4/test_p4_rb4_run_backed_gold.py` | 1 | `_start` ends only the fixture session's seeded read transaction; `rb4-03` now commits its real `sync_issues` setup write before the expected refusal (nothing committed inside F0). |
| `backend/tests/p4/test_p4_run_bound_preview.py` | 1 | New `_clean_boundary`; document id pinned before the call. |
| `backend/tests/p5/test_p5_evidence_bridge.py` | 1 | New `_clean_boundary` before the call. |
| `backend/tests/p5/test_p5_run_foundation.py` | 3 (2 base + 1 new harness) | New `_clean_boundary`; `_start` pins `patient.id`, ends the setup read transaction, injects `AUTH_CLOCK`. `test_dirty_session_fails_before_any_database_write` now names the pending-write refusal explicitly (400 `E_VALIDATION`) instead of depending on an incidental read-autobegin refusal, and additionally asserts the staged change is untouched. |
| `backend/tests/p5/test_p5_run_gate.py` | 2 | New `_clean_boundary`; document ids pinned before the call. |
| `backend/tests/p5/test_p5_s1_tools.py` | 1 | Ids pinned, `_clean_boundary` on the fresh `Session(engine)`. |
| `backend/tests/p5/test_p5_s2_b5_reset.py` | 7 (6 base + 1 new sub-stage) | New `_clean_boundary`; `F0_AUTH_CLOCK` injected at every site; the two open-race witnesses converted (below). |
| `backend/tests/p5/test_p5_state.py` | 3 | New `_clean_boundary`; module-level `AUTH_CLOCK`; ids pinned. |

### Historical race evidence retained, and how the assertions changed

Both prior witnesses remain documented and are now preventive-fencing regressions. Neither witness was deleted, and neither closure rests on a mock-only test: both use migrated `0008` SQLite files, independent real connections, real guarded resets and real session revocation.

1. `test_f0_reset_race_investigation_distinguishes_unresolved_race_from_b5_guarantees[DELETE|WAL]` (identity preserved).
   - *Historical record (unchanged):* F0 had no `BEGIN IMMEDIATE`; a sibling reset could commit in the read→insert gap; F0 then executed `INSERT INTO workflow_run` past the deleted doctor session and only the downstream FK on `run_selected_document.document_id` aborted with `IntegrityError`.
   - *Changed assertions, and why:* the pre-insert hook now pauses **in front of F0's `BEGIN IMMEDIATE`** (one causal boundary replacing the old sleep-free pre-`INSERT` pause, which is no longer reachable because F0 acquires the lock first). Sub-stage (2a) commits the reset in that entry window and now asserts a neutral `403 E_FORBIDDEN`, `INSERT INTO workflow_run` **never attempted**, zero `workflow_run`/manifest/omission rows and a clean `PRAGMA foreign_key_check`. Sub-stage (2b) is new: a reset attempted while F0 *holds* the lock must return `503 E_DATABASE_BUSY` + `Retry-After: 1`, after which F0 completes normally and exactly one run exists. The retained (3) mid-insert `503` and (4) post-commit `409 E_DEMO_RESET_BLOCKED` windows are unchanged, as is the genuine empty-selection rejection (the deliberate `409` from the real recovery-selection inspector, not a fabricated run).
2. `test_f0_unfenced_pre_insert_session_revocation_commits_ghost_run` → **renamed** `test_f0_pre_insert_session_revocation_refuses_ghost_run` (the only changed test identity in this increment; the rename is required because the old name asserted an outcome that is now prevented).
   - *Historical record (unchanged):* revoking the doctor session after F0's `SELECT`s but before its `INSERT` tripped no foreign key, so F0 durably committed an unauthorized `workflow_run`, which then blocked every later reset with `409`.
   - *Changed assertions, and why:* the same revocation is committed while F0 is paused at the entry boundary; F0 must now raise the neutral `403 E_FORBIDDEN`, must not attempt or succeed any `workflow_run` insert, and must leave no run, manifest, omission or `workflow.run.started` audit row. The former "reset is now blocked with 409" assertion became a positive proof that the ghost run is gone: the subsequent guarded reset **succeeds** with the documented three synthetic cases and leaves zero runs.

### Adversarial regression evidence (27 new test cases in `backend/tests/p5/test_p5_run_foundation.py`)

Migrated `0008` databases, independent real connections, deterministic `threading.Event` synchronization and instrumented causal boundaries (no sleep-only scheduling). Files are exercised in both `DELETE` (rollback journal) and `WAL` journal modes.

| # | Requirement | Witness |
|---|---|---|
| 1 | Reset commits before F0 acquires the lock: stale authority/source refused, no ghost persistence | race witness (2a), DELETE+WAL; `test_f0_session_expiry_during_writer_lock_acquisition_fails_closed` |
| 2 | F0 holds the writer lock: competing reset cannot bypass it | race witness (2b), DELETE+WAL; `test_f0_hold_writer_lock_blocks_competing_writer_until_caller_commits`; `test_f0_fencing_and_clean_entry_hold_in_each_journal_mode[DELETE|WAL]` |
| 3 | F0 commits first: subsequent B5 reset refuses persisted workflow history | race witness (4), unchanged |
| 4 | Session revocation commits before F0 authority validation | `test_f0_pre_insert_session_revocation_refuses_ghost_run` |
| 5 | Session expiry during writer-lock acquisition | `test_f0_session_expiry_during_writer_lock_acquisition_fails_closed` |
| 6 | Session revoked / user disabled / role downgraded | `test_f0_live_authority_refusals_write_nothing[session_revoked|user_disabled|role_downgraded]` |
| 7 | Patient reassignment / invalid source selection | `test_f0_patient_reassignment_and_invalid_source_are_refused`, `test_f0_unselected_or_foreign_source_is_refused_without_writes`, `test_f0_rejects_non_synthetic_patient` |
| 8 | Historical evaluation clock cannot extend session validity | `test_f0_historical_clock_cannot_extend_session_validity`, `test_f0_authentication_clock_bounds_the_session_window[before-session-created|at-session-expiry]` |
| 9 | Clock sampled only after writer-lock acquisition | `test_f0_samples_auth_clock_once_after_writer_lock_and_before_authority` (ordered lock→clock, exactly one sample) |
| 10 | Lock acquisition failure does not sample the clock | `test_f0_lock_contention_returns_503_without_sampling_the_clock` |
| 11 | Pre-existing clean read transaction refusal | `test_f0_refuses_preexisting_read_transaction_without_touching_it`, `test_f0_fencing_and_clean_entry_hold_in_each_journal_mode` |
| 12 | Caller-owned pending writes and transaction state untouched | `test_f0_refuses_pending_writes_and_keeps_caller_state_intact`, `test_dirty_session_fails_before_any_database_write` |
| 13 | Invalid input and replay conflict behaviour | `test_f0_replay_conflict_and_invalid_input_keep_existing_semantics`, `test_f0_rejects_invalid_auth_clock_without_partial_persistence`, `test_f0_rejects_non_callable_auth_clock` |
| 14 | Exact successful caller-owned commit and rollback behaviour | `test_f0_successful_return_leaves_commit_and_rollback_to_the_caller` |
| 15 | Unexpected mid-persistence failure leaves no partial run/audit state | `test_f0_mid_persistence_failure_leaves_no_partial_state` |
| 16 | No stale identity-map authority acceptance | `test_f0_stale_identity_map_authority_is_not_accepted` |
| 17 | Real SQLite contention vs non-contention error discrimination | `test_f0_lock_contention_returns_503_without_sampling_the_clock`, `test_f0_non_contention_operational_errors_are_not_masked` (missing table propagates, never `503`) |
| 18 | B1 typed overflow / B2 119-issue witnesses remain valid | untouched; `test_p5_run_gate.py` + `test_p5_state.py` = `223 passed` |

Additional entry guarantee: `test_f0_clean_entry_rejects_unsupported_connection_ownership` covers a nested/child transaction arrangement.

### Measured verification (local supplementary Linux CPython `3.11.2` / SQLite `3.40.1`; no Windows or hosted execution claimed)

Python `3.12` was **not available** in this sandbox (`requires-python >=3.12,<3.13`); all figures below are supplementary CPython `3.11.2` with the repository's hash-locked dev requirements installed unmodified. Nothing was simulated.

- **Collection (before → after, `pytest --collect-only -q`):** whole backend **`1606` → `1633`**; `other 134`, `p2 284`, `p3 443`, `p4 379`, `p5 366 → 393`.
- **Complete node-ID inventory diff:** `1605` shared, `0` missing except the one authorized rename, `28` added — `27` new cases in `test_p5_run_foundation.py` plus the renamed revocation witness. Changed identity: `test_p5_s2_b5_reset.py::test_f0_unfenced_pre_insert_session_revocation_commits_ghost_run` → `::test_f0_pre_insert_session_revocation_refuses_ghost_run`. No other test identity changed.
- **Focused F0:** `45 passed` (`test_p5_run_foundation.py`; 18 base + 27 new). Converted race witnesses: `3 passed` (`[DELETE]`, `[WAL]`, revocation).
- **Complete B5 regression:** `54 passed` (`test_p5_s2_b5_reset.py`). **B1/B2 regression:** `223 passed` (`test_p5_run_gate.py` + `test_p5_state.py`).
- **P4 caller regression:** `379 passed` (`backend/tests/p4`). **Full P5:** `393 passed`. **Full P2:** `284 passed`. **Full P3:** `442 passed, 1 failed` — the sole failure is the D-09 pairing guard.
- **Full backend regression:** **`1632 passed, 1 failed in 273.95s`** (`0 errors, 0 skipped`). The single failure is the unmodified D-09 guard `backend/tests/p3/test_windows_ocr_acceptance.py:2196::test_handoff_test_count_matches_the_suite_it_describes` (`AssertionError: assert '**1633 collected**' in ...`): `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` still pairs `**1606 collected**, of which **443** are the P3 suite`, and P3 remains `443`.
- **D-09 handling (no waiver taken):** `PHASE_3_WINDOWS_ACCEPTANCE.md` and the guard were **not** modified, and `addopts` was not globally overridden in any way that changes the guard's nested collection output format. The required pairing for separate owner authorization is **`**1633 collected**, of which **443** are the P3 suite`**, plus the unchanged per-file P3 table.
- **Ruff:** `ruff check .` → `All checks passed!`; `ruff format --check .` → `152 files already formatted`.
- **Alembic smoke (disposable `/tmp` database):** `upgrade head` → `downgrade base` → `upgrade head` all `exit 0`; `check_alembic_smoke.py` → `PASS (state head, 0008_p4_rb3_review_persistence, 24 tables)`.
- **OpenAPI / YAML / scanner:** `check_openapi.py` → `PASS (17 paths / 18 operations, 43 schemas)`; `openapi.phase0.yaml` → `3.1.0`, `30` paths; `scan_repository.py` → `PASS (307 tracked files)`.

### Boundaries preserved

No change to B5 executable source, migrations, dependencies, CI workflows, public HTTP routes, `PHASE_3_WINDOWS_ACCEPTANCE.md`, the D-09 guard, the recovery-selection inspector, other production code or `frontend/**`. Not implemented here: remaining B2 projection refusal, omission/P3 representability, B3/B4/C/D persistence and audit, migration `0009`, checkpoint promotion or graph runtime, additional B5 schema-integrity work, S3+. Clinical-safety flags preserved: `GOLD-EX-11=FAIL/NOT PROVEN`, `P4=CONDITIONALLY_ACCEPTED_SYNTHETIC`, `RB3-75..77=DEFERRED`, `DR-006=PROHIBITED`, `c1-prime=REJECTED`, issue `#14=OPEN`. No agent merge, self-approval, draft removal or force-push.

- **Required disposition:** `P5_S2_B1=ACCEPTED_MERGED` | `P5_S2_B2_CAPACITY=ACCEPTED_MERGED` | `P5_S2_B5_CORE=ACCEPTED_MERGED` | `F0_PREVENTIVE_FENCING=CANDIDATE_REVIEW_REQUIRED` | `P5=IN_REVIEW_NOT_ACCEPTED`. Stopped for independent Central Engineering review. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

### Hosted CI evidence for this candidate (recorded as observed)

- Push CI run [47565653276](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47565653276) on `42d7a9f092118816fa1496129d3a89f5ac72aa66`: **`failure`** — backend job `145816708476` (Python `3.12`) failed at step **"Backend tests"**; frontend job `145816708321` (Node `22`) `success`.
- Pull-request CI run [47565678070](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47565678070) on the same `head_sha` `42d7a9f092118816fa1496129d3a89f5ac72aa66`: **`failure`** — backend job `145816784996` failed at step **"Backend tests"**, earlier job steps `Ruff lint` and `Ruff format check` both `success`; frontend job `145816785092` `success`.
- **Honest limitation:** the per-job raw log archive is fetched from `results-receiver.actions.githubusercontent.com`, which is outside this sandbox's egress allowlist, so the exact failing node ID in the hosted run was **not** verifiable here and is **not** asserted. What is verified from the API is only the failing step/annotation (`Process completed with exit code 1.` at the pytest step) plus the green lint/format steps.
- **Expected cause, for reviewer confirmation against the hosted log:** the D-09 collection-pairing guard recorded above. That guard derives its expectation from pytest collection, not from the interpreter, so it fails identically under Python `3.12` for `1633` vs the frozen `1606` handoff. This remains the separately authorized D-09 blocker; no handoff or guard edit was made to make CI green.
- **Not claimed:** no Python `3.12` local execution, no Windows execution, and no hosted per-test counts inferred from a quiet log.

### Hosted CI evidence for the documentation-continuation HEAD (recorded as observed)

- Push run [47566367032](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47566367032) on `15fd313f5435de35f42f7edee426a5590c6ffb35`: **`failure`** — backend job `145818919189` failed at "Backend tests" (`Ruff lint` and `Ruff format check` `success`; Alembic smoke, OpenAPI and scan steps `skipped` after the failure); frontend job `145818918902` (Node `22`) `success`.
- Pull-request run [47566372692](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47566372692) on the same `head_sha`: **`failure`** — backend job `145818935099` failed at "Backend tests"; frontend job `145818934910` `success`.
- Same honest limitation as above: raw per-job logs sit outside this sandbox's egress allowlist, so the failing node ID is not verified from the hosted log. The executable/test trees of `15fd313f` are identical to `42d7a9f0` (this commit appends documentation only), so the expected cause is unchanged: the separately authorized D-09 collection-pairing guard over `1633` collected vs the frozen `1606` handoff.
- **Final candidate HEAD `2655502b2b6b6c9c2ec6034532b78ccc126a5628` (tree `48b39e06130156bf8759cb2127d04645e8c22862`):** push run [47566951190](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47566951190) `failure` (backend job `145820754286` failed at "Backend tests", frontend job `145820753942` `success`) and pull-request run [47566956486](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47566956486) `failure` (backend job `145820772683` failed at "Backend tests", frontend job `145820772369` `success`). This HEAD appends documentation only; its `backend/**` tree is byte-identical to `42d7a9f0`, so the expected single cause remains the separately authorized D-09 collection-pairing guard.

## P5-F0 preventive fencing R1 — correction round (not acceptance)

Owner authorization `OWNER-AUTHORIZE-P5-F0-PREVENTIVE-FENCING-R1` ([PR #54 comment 7445233766](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/54#issuecomment-7445233766)) accepted the candidate as a substantial improvement while withholding technical closure. Entry was HEAD `a3e8c44882793f58dde5869695c69ebd8a98422f` (tree `4fdfc471811fba7c6cdf3c4ef21b249eaf527a93`) with accepted `main` `c12446ee22fa5ce7419888732ad232388f820cbc` as an ancestor; the authorization was appended to `docs/roadmap/PHASE_PROGRESS.md` in commit `2e3e17d` **before** implementation, and the owner authorized exactly six paths (three source/test files and three append-only documents).

### F01 — the ownership checks were in the wrong place

The candidate checked ownership from `_acquire_writer_lock`, i.e. **after** `db.connection()`. That ordering is itself the defect, and it was reproduced before being fixed: a caller-owned `Connection` with a live transaction (`engine.connect()` + `BEGIN IMMEDIATE` + an uncommitted `audit_event` sentinel) wrapped in `Session(bind=external)` reports `in_transaction() == False`, so it passed the clean-session gate. The first `db.connection()` then *joined* the caller's transaction, and F0's failure `db.rollback()` destroyed the caller's uncommitted row and released the caller's write lock.

Resolution: `_require_supported_ownership(db)` now runs first and consults only `get_bind()`, which resolves the bind without adopting anything. An externally owned `Connection` (or a custom connection provider) is refused with the neutral `400 E_VALIDATION` clean-session error. Regressions assert, across all four SQLAlchemy join policies — `conditional_savepoint` (default), `rollback_only`, `control_fully`, `create_savepoint` — that the refusal does not join (`session.in_transaction() is False`), does not commit or roll back (`ext.connection.dbapi_connection.in_transaction is True`, sentinel count unchanged), does not release the external write lock (a competitor with `timeout=0.05` still fails, and `_is_sqlite_lock_contention` confirms genuine contention), never flushes caller state, and never samples the authentication clock. The caller then commits its own work successfully, and F0 still wrote no `workflow_run`.

### F02 — a narrow, measured supported configuration

The initial DBAPI `in_transaction` probe did not prove that later ORM statements use the same connection, so the supported arrangement is now defined and enforced: one plain SQLite `Engine` bound for the session and for **every** mapped class F0 touches (`get_bind(mapper=inspect(Model))`, no private `Session` state), no commit-on-return pool, autobegin enabled, and legacy driver transaction control.

Driver modes were measured, not assumed: `isolation_level=None`, `isolation_level="AUTOCOMMIT"` and `isolation_level="SERIALIZABLE"` all accept an explicit `BEGIN IMMEDIATE`, report `in_transaction` truthfully, and are ended by `Session.commit()`, so they are **supported** and are exercised end-to-end (caller-owned commit; caller-owned rollback discarding F0's uncommitted run; exact idempotent replay; F0-owned rollback on a rejected selection leaving the committed run intact). Only `autocommit` modes that leave the transaction outside this contract are refused. Python 3.12's `sqlite3.Connection.autocommit` is guarded capability-wise, so the check is meaningful on 3.12 without claiming that any 3.11 experiment reproduced 3.12 behaviour — this Linux sandbox has only CPython 3.11.2, CI runs 3.12, and no 3.12 runtime was executed here. Separately refused: multi-bind routing, per-mapper routing, a `Connection`-bound session, and `pool_reset_on_return="commit"`.

### F03 — restored historical identity

`test_f0_unfenced_pre_insert_session_revocation_commits_ghost_run` is restored. The candidate's rename to `..._refuses_ghost_run` violated the preservation requirement; the historical name records the demonstrated defect, so it stays and the body carries the corrected preventive assertions with the identical interleaving. Both race witnesses remain intact and unweakened.

### Verification actually executed (Linux, CPython 3.11.2, SQLAlchemy 2.1.8)

- `pytest backend/tests/p5/test_p5_run_foundation.py` → **57 passed**; `test_p5_s2_b5_reset.py` → **54 passed**; `backend/tests/p5` → **405 passed**.
- Full backend: **1644 passed, 1 failed** — the only failure is P3's self-referential handoff integrity test, which quotes the collection number baked into `docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md`.
- Collection measured against accepted `main` `c12446e`: **1606 → 1645**, additive only (**39 added, 0 removed, 0 renamed**), P3 unchanged at **443**. Breakdown now P2 284, P3 443, P4 379, P5 405, other 134.
- Alembic upgrade to head `0008` → 24 tables. `scripts/python/check_openapi.py` PASS (17 paths / 18 operations / 43 schemas). `scripts/python/scan_repository.py` PASS (307 tracked files). `ruff check backend/` and `ruff format --check backend/` clean (147 files).

### Outstanding owner decision

The D-09 handoff asserts a *paired* current collection note, and the R1 authorization explicitly forbids overriding pytest options to satisfy it. This round must not edit `PHASE_3_WINDOWS_ACCEPTANCE.md`, so the handoff still says `1606 collected / 443 P3` while the tree now collects **1645 / 443**. The new pairing — **1645 collected, of which 443 are the P3 suite** — is reported here for separate owner authorization rather than silently written into the Windows handoff. Until then that single D-09 test is expected to fail, exactly as it did for every predecessor HEAD.

**Boundary unchanged:** zero production HTTP callers, no graph execution, no runtime policy activation, no `workflow_run.status` transition, no migration `0009`, no new error codes, no change to B5, the session factory, the D-09 guard or CI. P5 remains `IN_REVIEW_NOT_ACCEPTED`; `F0_PREVENTIVE_FENCING=R1_REVIEW_REQUIRED`. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-F0 preventive fencing R2 — transitive ownership and rollback-evidence correction (not acceptance)

Owner authorization `OWNER-AUTHORIZE-P5-F0-PREVENTIVE-FENCING-R2` ([PR #54 comment 7447562843](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/54#issuecomment-7447562843), `2026-12-05T23:25:30Z`) was verified live and appended to `PHASE_PROGRESS.md` in `18e4d6c` **before** implementation. Entry was HEAD `3478a4786d80793c41d2b48c34fac4f6e385f42e` (tree `115ec4b18ca2ed0c0b3e1a9775047455e9772eef`) with accepted `main` `c12446ee22fa5ce7419888732ad232388f820cbc` an ancestor, local HEAD equal to the remote branch tip, a clean tracked worktree and complete history.

**Entry-environment disclosure.** The agent sandbox was re-provisioned between rounds: it arrived as a *shallow* clone parked on `main` at `c12446e`, carrying the R1 content only as uncommitted worktree changes, with no remote-tracking ref for the assigned branch. Recovery was non-destructive and disclosed here: `git fetch` of the assigned branch, `git update-ref` of the local branch to the fetched remote tip `3478a47`, then `git fetch --unshallow` (456 commits). No history was rewritten, no `git clean` was run, no commit was lost — the sandbox worktree was byte-identical to `3478a47`, and a diff was preserved at `/tmp/recovery_r2/sandbox_parent_worktree.diff` before any movement. No force-push, no new PR. Python dependencies from the locked dev requirement set were reinstalled after the re-provision.

### R2-F01 — the inventory did not follow the call graph

R1 declared ten mapped classes from F0's own imports. The real chain reaches three more: `create_run_foundation` -> `inspect_offline_recovery_selection` -> `inspect_selected_document_verification` -> `_decision_matches` reads **`ExtractedFact`** and **`FactVerification`**, and `create_run_foundation` -> `append_audit_event` SELECTs and flushes **`AuditEvent`**.

This was **actually exercised at the entry HEAD**, not asserted from inspection. With `sessionmaker(bind=main_engine, binds={AuditEvent: foreign_engine})` the entry gate **accepted the session**, `create_run_foundation` **succeeded**, and the result was:

| location | `workflow_run` rows | `workflow.run.started` audit rows |
| --- | --- | --- |
| main engine | 1 | 0 |
| foreign engine | 0 | 1 |

The run and its audit event were not in the same transaction at all — F0-E's atomicity claim was false under a supported-looking `Session`. `ExtractedFact` and `FactVerification` bindings were accepted identically. After the correction the *same* arrangement is refused with `400 E_VALIDATION` before adoption: 0 runs and 0 audit rows on **both** engines.

Correction: the inventory now holds all 13 reachable classes; the gate verifies both `get_bind(mapper=inspect(model))` (ORM queries and flush persisters) and `get_bind(clause=model.__table__)` (Core statements); a guard test re-derives the inventory by walking `app.services` imports from `p5_run_foundation.py` so it cannot silently narrow again; and a successful-path test proves one physical DBAPI connection carried every statement while the standard repository Session persisted run, selected sources and the audit row atomically.

Supported boundary stated explicitly: only a trusted internal `Session`'s *configured binding arrangement* is proven single-connection. Monkey-patched `get_bind`/`connection`, engine or connection `event` hooks, custom `Session` subclasses or connection providers are outside the contract; no such configuration comes from the unmodified repository factory.

### R2-F02 — the rollback evidence was pre-lock, not post-lock

R1's `_caller_with_invalid_request` passed duplicate document ids. `_canonical_ids` rejects those **before** `BEGIN IMMEDIATE`, so it proved pre-lock validation only. The coverage is kept and its docstring corrected. Two genuine post-lock witnesses were added:

1. `test_f0_post_lock_refusal_rolls_back_only_its_own_transaction` — for each supported driver configuration, an independent connection revokes the stored session while F0 waits at `BEGIN IMMEDIATE`; the case asserts the lock was actually taken, the authentication clock was sampled exactly once *after* it, the `403` occurred after it, F0's own transaction was rolled back, only the previously committed run survived, the writer lock was released, and a competing writer with a 0.05 s busy timeout proceeded.
2. `test_f0_mid_persistence_failure_after_lock_leaves_no_partial_state` — failure injected on the audit SELECT after the run and manifest rows were already flushed, proving the whole F0 transaction unwinds with real rows pending and nothing partial survives.

### R2-F03 — Python 3.12 capability evidence, honestly bounded

`sqlite3.Connection.autocommit` is distinct from SQLAlchemy's `isolation_level="AUTOCOMMIT"` (which remains supported and measured). Capability-gated cases cover legacy control (supported) and `autocommit=True`/`False` (refused before adoption, authority read, write or clock sample; a caller-owned transaction survives). **This sandbox is CPython 3.11.2 and no Python 3.12 runtime could be obtained** (`uv` downloads and the apt mirror are outside the egress allowlist), so those four cases **skip with explicit reasons** rather than claiming execution. The guard's logic was separately validated here against a `sqlite3.Connection` subclass shim exposing the 3.12 attribute: legacy mode accepted, modes 0 and 1 refused. Hosted Python 3.12 (3.12.16) and owner Windows 3.12 execution remain the authority for version-specific behaviour.

### Verification actually executed (Linux, CPython 3.11.2, SQLAlchemy 2.1.8, pytest 9.2.0)

| command | result |
| --- | --- |
| `pytest backend/tests/p5/test_p5_run_foundation.py -q` | **69 passed, 4 skipped** |
| `pytest backend/tests/p5 -q` | **417 passed, 4 skipped** |
| `pytest backend/tests/p2 -q` | **284 passed** |
| `pytest backend/tests/p4 -q` | **379 passed** |
| `pytest backend/tests/p5/test_p5_s2_b5_reset.py -q` | **54 passed** |
| `pytest backend/tests -q` | **1656 passed, 4 skipped, 1 failed** — P3 handoff count test only |
| `ruff check backend/` | clean |
| `ruff format --check backend/` | 147 files already formatted |
| alembic upgrade → downgrade `0007` → upgrade | 24 → 21 → 24 tables, head `0008_p4_rb3_review_persistence` |
| `python3 scripts/python/check_openapi.py` | PASS (17 paths / 18 operations / 43 schemas) |
| `python3 scripts/python/scan_repository.py` | PASS (307 tracked files) |

The four skips are the Python 3.12 `sqlite3.Connection.autocommit` cases described above.

### Collection (measured, not estimated)

Accepted `main` `c12446e` **1606** → R1 `3478a47` **1645** → R2 **1661**. Against accepted `main`: **55 added, 0 removed, 0 renamed**. Against R1 entry: **16 added, 0 removed**. P3 unchanged at **443**. Breakdown now P2 284 · P3 443 · P4 379 · P5 421 · other 134.

### Outstanding owner decision

The D-09 handoff asserts a paired current collection note and still says `1606 collected / 443 P3`, while the tree now collects **1661 / 443**. The R2 authorization forbids editing `PHASE_3_WINDOWS_ACCEPTANCE.md` and forbids overriding pytest options, so the pairing — **1661 collected, of which 443 are the P3 suite** — is reported here for separate owner authorization. That single D-09 test is therefore expected to fail, as it did for every predecessor HEAD; it is a documentation-authorization gap, not a regression in this round.

**Boundary unchanged:** zero production HTTP callers, no graph execution, no runtime policy activation, no `workflow_run.status` transition, no migration `0009`, no new error codes, no change to the P4 inspectors, audit service, session factory, B5, D-09 guard, handoff or CI. P5 remains `IN_REVIEW_NOT_ACCEPTED`; `F0_PREVENTIVE_FENCING=R2_REVIEW_REQUIRED`. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-F0 R3 — test-fixture correction and D-09 collection pairing (final owner verification pending)

Owner authorization `OWNER-AUTHORIZE-P5-F0-R3-AND-D09-1661-443` ([PR #54 comment 7448060688](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/54#issuecomment-7448060688), `2026-12-06T00:04:29Z`) was verified live and appended to `PHASE_PROGRESS.md` in `479de4c` **before** implementation. Entry was the required HEAD `2923ade910dae1fcd8e9cb684d41a43a0721ce78` (tree `99ff8fffb1424bbd8e84e47ed072f96ee98cf260`); accepted `main` `c12446ee22fa5ce7419888732ad232388f820cbc` is an ancestor; local HEAD equalled the remote tip; the tracked worktree was clean; history is complete (459 commits, not shallow). No re-provisioning occurred this round.

### Correction of the R2 hosted-failure record

The R2 phase-report section states that the hosted backend job failed only on D-09. **That was wrong and is corrected here.** Central Engineering retrieved both raw hosted logs and found **four** failed identities under Python 3.12.16:

- push run `47583632537` / backend job `145873537907` (`APP_GIT_SHA` `2923ade`);
- PR run `47583636335` / backend job `145873549137` (test-merge `788a12ffeda8938efac8d4c73eb1472ff76605c7`).

The four are `test_handoff_test_count_matches_the_suite_it_describes` plus three capability cases — `test_f0_refuses_explicit_sqlite3_autocommit_modes[autocommit-true]`, `[autocommit-false]` and `test_f0_refused_autocommit_mode_does_not_adopt_a_caller_transaction` — all raising `ValueError: autocommit must be True, False, or sqlite3.LEGACY_TRANSACTION_CONTROL`.

### R3-F01 — the capability fixture was genuinely invalid

The R2 helper declared `mode: int` and the call sites passed `int(mode)` / `int(False)`. The native CPython 3.12 setter accepts only the `True`/`False` singletons or `sqlite3.LEGACY_TRANSACTION_CONTROL`; integers `0` and `1` are rejected. The local environment is CPython 3.11.2, where the attribute does not exist, so the cases skipped and the defect was invisible; an earlier permissive shim accepted the integers and therefore did not model the native setter contract. Both facts are disclosed rather than papered over.

Correction (test fixture only): the helper takes `mode: bool | int` and receives the real sentinels; the `int()` conversions are gone; each case asserts the configured native property by **identity**, not truthiness. `PRAGMA foreign_keys` is now opt-in (`enforce_foreign_keys=False` by default) instead of being issued unconditionally at connect time. It is enabled and *asserted to have applied* only for the supported legacy case, which really persists rows. For the explicit autocommit modes it is deliberately off: in PEP 249 mode the driver begins transactions on its own schedule, so a connect-time pragma is not guaranteed to take effect, and those cases write nothing anyway because F0 refuses before any statement. No assertion was weakened, no test was renamed or deleted, and the four original capability-test identities are unchanged.

The caller-transaction case now also proves caller ownership explicitly: the sentinel is uncommitted and invisible to an outsider, the Session owns no transaction of its own, the clock is never sampled, and the caller then rolls its sentinel back itself and commits a fresh one itself, with no F0 run or audit row anywhere.

### R3-F02 — D-09 collection pairing

The owner authorized the already-measured pairing **conditional on the collection and complete node-ID inventory being unchanged**. Both were measured before the handoff was touched:

- complete collected node-ID list at the candidate is **byte-identical** to entry `2923ade` (1661 = 1661; no additions, removals or renames);
- per-suite breakdown matches the authorization exactly — P2 284, P3 443, P4 379, P5 421, other 134;
- all **1606** accepted-`main` identities remain present, and all **55** candidate-added identities are preserved.

`docs/phase-reports/PHASE_3_WINDOWS_ACCEPTANCE.md` then received an append-only section containing the guard-compatible token `**1661 collected**, of which **443** are the P3 suite`. Verified mechanically: the pre-existing file is an exact **byte prefix** of the new file (93 889 original bytes, 2 152 appended, zero prior bytes altered). The D-09 guard, `pytest` `addopts` and every other file were untouched.

### Verification actually executed (Linux, CPython 3.11.2, SQLAlchemy 2.1.8, pytest 9.2.0)

| command | result |
| --- | --- |
| `pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` (normal repository config) | **passed** |
| `pytest backend/tests/p3/test_windows_ocr_acceptance.py` | **111 passed** |
| `pytest backend/tests/p5/test_p5_run_foundation.py` | **69 passed, 4 skipped** |
| `pytest backend/tests/p5` | **417 passed, 4 skipped** |
| `pytest backend/tests/p5/test_p5_s2_b5_reset.py` | **54 passed** |
| `pytest backend/tests/p2` | **284 passed** |
| `pytest backend/tests/p4` | **379 passed** |
| `pytest backend/tests` | **1657 passed, 4 skipped, 0 failed** |
| `ruff check backend/` | clean |
| `ruff format --check backend/` | 147 files already formatted |
| alembic upgrade → downgrade `0007` → upgrade | 24 → 21 → 24 tables, head `0008_p4_rb3_review_persistence` |
| `python3 scripts/python/check_openapi.py` | PASS (17 paths / 18 operations / 43 schemas) |
| `python3 scripts/python/scan_repository.py` | PASS (307 tracked files) |

The full-backend figure matches the review's stated expectation exactly: **1657 passed, 4 capability skips, 0 failed**.

### Remaining limitation, stated plainly

The four skipped cases are the native `sqlite3.Connection.autocommit` capabilities, which do not exist on this interpreter. **No Python 3.12 runtime could be obtained in this sandbox** (`uv` downloads and the apt mirror are outside the egress allowlist), so this round provides **no local 3.12 execution evidence**. The corrected fixture's values were validated against a faithful model of the CPython 3.12 setter contract (legacy/`True`/`False` accepted; `0`/`1` rejected), but a model is not native evidence. Authority for native behaviour remains the exact-head hosted Python 3.12.16 CI and owner Windows Python 3.12. Because the prior hosted run proved exactly this contract, the corrected candidate is expected to execute those identities without skips — that is an expectation, not an executed result.

**Boundary unchanged:** no production-source change, no test deletion/renaming/weakening, no artificial skip, no migration, no dependency or CI change, no public HTTP route, no runtime activation. P4 inspectors, the audit service, B5, the session factory, migrations, dependencies, CI and the D-09 guard are byte-identical to entry. P5 remains `IN_REVIEW_NOT_ACCEPTED`; `F0_PREVENTIVE_FENCING=FINAL_OWNER_VERIFICATION_REQUIRED`. Unresolved B2 projection-refusal, omission/P3 representability, schema-integrity, B3/B4, C/D, migration `0009` and runtime obligations all remain. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## P5-F0 preventive fencing — FINAL OWNER ACCEPTANCE RECORD

**Disposition: `F0_PREVENTIVE_FENCING=OWNER_ACCEPTED_PENDING_INTEGRATION`. `P5=IN_REVIEW_NOT_ACCEPTED`.** Owner-controlled merge only.

Owner acceptance `OWNER-ACCEPT-P5-F0-PREVENTIVE-FENCING` ([PR #54 comment 7448649705](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/54#issuecomment-7448649705), `2026-12-06T00:47:27Z`) accepts the bounded F0 preventive fencing implementation together with R1, R2, R3 and the D-09 collection correction, and authorizes this append-only record. Recorded in `docs/roadmap/PHASE_PROGRESS.md` before this append.

**Accepted tested revision:** HEAD `a763c4c45fbc779332fa7d345d516489bba11afb`, tree `76013d6dbde2db07a76bf9c6e578b61eb8013115`; accepted `main` `c12446ee22fa5ce7419888732ad232388f820cbc` an ancestor. This continuation is documentation-only: no executable, test, fixture, dependency, migration, guard, CI, handoff or runtime change.

### Owner Windows verification

Executed by the owner; recorded here as owner/Central-Engineering evidence. The four supporting console-capture files were reviewed by Central Engineering and were **not** furnished to this agent session, so none of the figures below are this agent's own execution.

| item | measured |
| --- | --- |
| runtime | Windows 10.0.22621.0 · PowerShell 5.1.22621.4249 · Python 3.12.9 · SQLite 3.45.3 · Node v24.15.0 |
| whole-backend collection | **1661** tests collected in 4.44 s |
| P3 collection | **443** tests collected in 0.25 s |
| dedicated native `sqlite3` capability regression | **4 passed, 69 deselected** in 5.25 s · `NATIVE_TEST_EXIT=0` |
| full backend | **1657** successful progress markers · **4** skipped markers · **0** failed |
| quality gate | **12 PASS / 0 FAIL / 1 optional SKIP** in 948.8 s · `QUALITY_GATE_EXIT=0` · `F0_WINDOWS_VERIFICATION=PASS` |
| frontend | typecheck PASS · lint PASS · **13 passed** · production build PASS |
| other gates | Ruff lint PASS · Ruff format 152 files · alembic upgrade/downgrade/upgrade PASS (head `0008`) · OpenAPI PASS (17/18/43) · scanner PASS (307 files) · wrapper self-test 14 checks · shutdown self-test 38 checks · pip check PASS |
| identities | exact HEAD/tree and clean tracked worktree verified before **and** after execution |

Every listed gate passed. The PowerShell `NativeCommandError` wrapper around Alembic's `INFO` output is a stream-handling artifact, not a migration failure: all migration stages and the final gate succeeded, and no global `PYTEST_ADDOPTS` override was used for the full regression.

### Native Python 3.12 capability evidence

The dedicated Windows run executed all four capability identities natively — no simulation, no shim, no capability skip:

- `test_f0_legacy_autocommit_mode_is_supported` — legacy transaction control **supports** F0 persistence and caller commit;
- `test_f0_refuses_explicit_sqlite3_autocommit_modes[autocommit-true]` — refused neutrally;
- `test_f0_refuses_explicit_sqlite3_autocommit_modes[autocommit-false]` — refused neutrally;
- `test_f0_refused_autocommit_mode_does_not_adopt_a_caller_transaction` — the caller's transaction survives, and the caller commits and rolls back its own sentinel.

This is the native evidence that the local Linux CPython 3.11.2 environment could never supply, and it supersedes the earlier shim-based reasoning.

### Progress-marker counting methodology

The full-backend total was established by **mechanically counting the complete pytest quiet-mode progress stream**, not by reading a final summary line the quiet configuration does not print: `1661` outcome markers = `1657` successful dot markers + `4` skipped markers + `0` failed markers, which reconciles exactly with the independent 1661 collection total. This distinction is preserved deliberately — no explicit `N passed, N skipped` summary was printed for the full run, and none is claimed.

The four skips sit at one-based collection positions **371, 372, 373 and 382**. They are the established Windows POSIX fake-OCR-engine skips in `backend/tests/p3/test_p3_ocr_integration.py`, whose skip decorators are at lines **382, 425, 458 and 932** of the tested revision — verified in this session to match: positions 371–373 are `test_end_to_end_ocr_through_a_real_subprocess`, `test_end_to_end_path_discovery` and `test_a_failing_engine_is_reported_not_swallowed`, and position 382 is `test_stage2_real_subprocess_tsv_reconstructs_glucose_columns`. No fresh per-node skip-reason report was printed and none is claimed. No native-autocommit capability test skipped.

### Hosted CI (verified by Central Engineering)

| run | event | backend job | frontend job | result |
| --- | --- | --- | --- | --- |
| `47586996696` | push | `145884248743` (`a763c4c`) | `145884248951` | Python 3.12.16 **passed** · all mandatory steps incl. migration smoke, OpenAPI, scanner |
| `47587002150` | `pull_request` | `145884264332` (test-merge `afd32ce151cb315a43fb838f585ec9c731336674`) | `145884264567` | Python 3.12.16 **passed** · same steps |

Node 22 frontend CI passed in both runs. Individual hosted test counts are not inferred from the quiet logs.

### Bounded technical acceptance

The owner acceptance covers exactly: F0 writer serialization before persisted authority and source reads; the separate live authentication clock and historical evaluation clock; prevention of the established reset and session-revocation races; external caller transaction ownership protection across all four join policies; the complete 13-model direct and transitive binding inventory with mapper- and table-level resolution; atomic run, selected-source manifest and workflow audit persistence; genuine post-lock failure rollback; native Python 3.12 explicit-autocommit refusal evidence; restoration of the historical test identities; and the D-09 pairing **1661 / 443**.

The documented supported **internal Session configuration boundary** is preserved and is not widened here: the guarantee is that a trusted internal `Session`'s configured binding arrangement resolves to one SQLite `Engine` and one transaction. It is **not** a claim of protection against arbitrary trusted Python inside the process — monkey-patched `Session.get_bind`/`connection`, custom malicious routing, dishonest `Connection` objects, or arbitrary engine/connection event hooks are outside the contract and outside F0's threat model.

Node compatibility is bounded the same way: successful Windows Node 24 execution alongside successful hosted Node 22 CI is accepted, without claiming fresh Windows Node 22 execution or unrestricted Node compatibility.

### Remaining obligations (all still open)

B2 producer projection refusal; omission limits and P3 representability; additional schema-integrity obligations; B3/B4 persistence, leases and tool auditing; migration `0009`; C/D checkpoint integrity and graph orchestration; runtime activation and later P5 stages; Issue #14; P3 `GOLD-EX-11=FAIL / NOT PROVEN` and deferred P4 obligations.

No merge, self-approval, new implementation, test change, dependency change, migration, runtime activation or phase advancement was performed by this continuation. P5 remains `IN_REVIEW_NOT_ACCEPTED`; the merge is owner-controlled. **ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.**

## 2026-12-06 — P5-S2-B2 remaining proof: environment-blocked entry record

**Incomplete; not a representability proof or implementation decision.** Stop for independent Central Engineering review or a supported execution environment. Academic / synthetic data only; not for clinical use.

Owner authorization [OWNER-AUTHORIZE-P5-S2-B2-REMAINING-PROOF](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/49#issuecomment-7449117177) was verified live and recorded in the progress tracker before experiments. Entry branch `arena/5c7e7972-ai-doctor-followup-agent`, HEAD `26dddd00e1080b80f51859c430dead72ea9e5ae4`, tree `79f38647b23a362feb87fde631bcec5677617da2`; tracked worktree initially clean. Initial clone was shallow; `git fetch --unshallow origin` exited 0 and `git rev-parse --is-shallow-repository` returned `false`. `git merge-base --is-ancestor <merge> HEAD` returned 0 for each owner-merged increment: #51 `0c9bb18f87e320f27b4ab9e4a39ac869a8dab2d5`, #52 `4d2f4b2765c5bdd3afe3e3f6ec331fe5b16e2a81`, #53 `c12446ee22fa5ce7419888732ad232388f820cbc`, #54 `26dddd00e1080b80f51859c430dead72ea9e5ae4`.

### Blocker and evidence actually executed

Repository `pyproject.toml` requires Python `>=3.12,<3.13`. The available `python --version` returned `Python 3.11.2`; `command -v python3.12` produced no path. `python -c 'import sqlalchemy,pydantic,sqlite3; ...'` exited 1 (`ModuleNotFoundError: No module named 'sqlalchemy'`); system SQLite reported `3.40.1`. Consequently SQLAlchemy and Pydantic versions for a valid test environment are not available. No migrated database experiments were run. The unsupported system interpreter is not evidence of supported-runtime behavior.

Non-destructive recovery attempted in `/tmp` only: `python -m pip install --user uv` exited 1 (externally managed environment); `python -m pip install --target /tmp/p5-proof-uv uv && /tmp/p5-proof-uv/bin/uv python install 3.12` exited 1 (TLS unknown issuer); `UV_SYSTEM_CERTS=1 /tmp/p5-proof-uv/bin/uv python install 3.12` exited 1 (TLS handshake EOF). A CPython 3.12.16 source archive was retrieved from GitHub codeload; a temporary source build and install exited 2: development dependencies were missing, including SQLite, zlib, SSL and ctypes, so it did not provide a viable test interpreter. No repository files were replaced during recovery. These attempts do not establish any product behavior.

`python scripts/python/scan_repository.py` exited 0: `Secret/artefact scan: PASS (307 tracked files; 7 secret patterns, 4 claim patterns)`. `python scripts/python/check_openapi.py` exited 1: missing `fastapi`. `git diff --quiet 26dddd00e1080b80f51859c430dead72ea9e5ae4 -- backend pyproject.toml requirements .github scripts` returned 0 at entry to this record. No test collection, node-identity comparison, D-09 execution, focused regressions, Ruff, supported-runtime experiment or full suite was performed. Hosted CI is required on the published revision; it is not substituted by these observations.

### Unresolved proof and decision obligations

B2-R-F01 producer-to-state projection matrix, B2-R-F02 typed refusal and round-trip experiments, B2-R-F03 real omission reachability, and B2-R-F04 P3 verification-issue representability are **not established**. No claim is made that a 21-omission F0 run is reachable or unreachable, that a genuine P3 mismatch exists, or that any proposed executable signature is correct. There is no fabricated persisted ID, gate decision, clinical conclusion or graph authority. Existing implementations and accepted decisions are unchanged. A supported Python 3.12 environment with the exact locked dependencies is needed to conduct the authorized experiments and produce the decision packet. This record does not authorize or request a rewrite.

Disposition: `P5_S2_B1=ACCEPTED_MERGED`; `P5_S2_B2_CAPACITY=ACCEPTED_MERGED`; `P5_S2_B5_CORE=ACCEPTED_MERGED`; `F0_PREVENTIVE_FENCING=ACCEPTED_MERGED`; `B2_REMAINING=PROOF_AND_DECISION_REVIEW_REQUIRED` (proof not yet completed); `P5=IN_REVIEW_NOT_ACCEPTED`. B3/B4, migration 0009, schema integrity, C/D, runtime activation, issue #14 and existing P3/P4 limitations remain open. No merge, self-approval, phase advancement or runtime activation.

## 2026-12-06 — B2 remaining: recovery and supplementary source/fixture evidence

**Disposition `B2_REMAINING=OWNER_PROOF_EXECUTION_REQUIRED`; P5 IN_REVIEW_NOT_ACCEPTED.** This continuation adds evidence, not proof completion or implementation authority. The previous blocked record remains intact. The live [owner recovery authorization](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/55#issuecomment-7449244707) was recorded in the tracker before recovery. Entry HEAD `d66baee79b4e187350f7ff2ddb38224e8adcb141`, tree `05133d97297fb3a716961bfd9bfae5e3e9dde103`; clean worktree, non-shallow history, accepted main `26dddd00e1080b80f51859c430dead72ea9e5ae4` an ancestor; remote branch and main matched these identities. No other PR or branch was used.

### Environment and independent checks

No Python 3.12 was found on PATH or in the searched `/opt` and `/home/user` locations. `/usr/bin/python` is CPython 3.11.2, SQLite 3.40.1; **all execution below is supplementary, not supported-runtime acceptance**. External, disposable dependencies were installed successfully (exit 0) with:

```sh
mkdir -p /tmp/arena55-b2-recovery-deps
/usr/bin/python -m pip install --no-deps --require-hashes --only-binary=:all: --index-url https://pypi.org/simple --target /tmp/arena55-b2-recovery-deps -r requirements/requirements-dev.lock
PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -c 'import sqlite3,sqlalchemy,pydantic,fastapi,pytest; import app.agents.state,app.agents.tools,app.services.p5_run_foundation,app.services.p5_run_gate,app.services.p5_evidence_bridge; print(sqlite3.sqlite_version,sqlalchemy.__version__,pydantic.__version__,fastapi.__version__,pytest.__version__)'
```

Import check exited 0: SQLite 3.40.1, SQLAlchemy 2.1.8, Pydantic 2.14.3, FastAPI 0.162.7, pytest 9.2.0. pip installed the applicable exact hashes from the unchanged lock, skipping `colorama` (Windows marker) and `httpx2-jsfetch` (Emscripten marker); selected binary wheels included cp311 packages. No editable install, re-resolution, TLS bypass or tracked dependency change. The project itself declares 3.12 only; 3.11 lacks native sqlite3 3.12 autocommit capability.

| Executed command | Exit and outcome |
|---|---|
| `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest --collect-only -o addopts='' -q` | 0; 1661 IDs. Same command in an archive of accepted main: 0, ordered node IDs exactly equal; P2 284, P3 443, P4 379, P5 421, other 134. This override was only to display node IDs, not the D-09 execution. |
| `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` | 0; 1 passed under normal repository pytest configuration, including nested collections. |
| `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest backend/tests/p5/test_p5_state.py backend/tests/p5/test_p5_run_gate.py backend/tests/p5/test_p5_evidence_bridge.py backend/tests/p5/test_p5_run_foundation.py backend/tests/p4/test_p4_recovery_selection_candidate.py` | 0; 334 passed, 4 skipped. |
| Same pytest environment, `backend/tests/p5/test_p5_s1_tools.py` | 0; 54 passed. Earlier attempt adding nonexistent `backend/tests/p3/test_p3_quality.py` exited 4, no tests ran. |
| `/tmp/arena55-b2-recovery-deps/bin/ruff check backend/` and `ruff format --check backend/` | both 0; clean, 147 files already formatted. |
| `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python scripts/python/check_openapi.py` | 0; 17 paths, 18 operations, 43 schemas. |
| `/usr/bin/python scripts/python/scan_repository.py` | 0; PASS 307 tracked files. |

No full regression was repeated. Entry revision hosted push run [47593170895](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47593170895) and PR run [47593180862](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47593180862) both report success via GitHub API; push backend job `145904016908`, frontend `145904016596`. These are prior-HEAD CI, not evidence of these new scratch experiments. Individual hosted test outcomes were not inspected. The new published HEAD needs its own CI.

### F01 — source projection matrix (static analysis; not an exhaustive runtime proof)

No production caller of F0 or F1 was found in `backend/app` outside their definitions; F2 is called by the three S1 tools, and F2 internally re-inspects F1. There is no actual N2/N3 graph projection or HTTP caller for F0/F1/F2. P3 document read projection is a real HTTP response path, not an S0 graph caller.

| Producer → target and field/identity requirements | Bounds, order, codes, provenance and fingerprint | Existing ownership/refusal |
|---|---|---|
| P4 `RecoverySelectionInspection` and `CandidateDoctorOmission` → F0 input, then immutable `RunFoundationReceipt` and persisted run/document/observation/omission rows; future S0 `SelectedSourceManifest` requires the saved detailed rows, not just receipt IDs | selected docs <=5, observations <=20; proposal <=32, distinct sorted IDs; lineage <=32 distinct documents, depth <=8; only `selected_separate_recovery_source`; saved omission needs actual VI-002 ID, doctor ID and source SHA. S0 separately bounds omissions to 20 and computes canonical content fingerprint; F0 idempotency key is not that fingerprint. | F0 requires clean session, obtains writer lock before auth/source reads, samples separate live auth clock, caller commits successful transaction; F0 rolls back only its own failure. P4 returns blocks or scoped 400/403/404. No S0 projection currently exists. |
| F1 `RunGateReceipt`/`RunGateIssue` → future S0 `GateEvaluationRef`/`GateIssueRef` | F1 issues are ordered full records incl. messages; S0 preserves multiplicity, max 220 issues, 40 distinct blocking facts, 40 fact IDs per issue, messages <=240, lowercase underscore `ReasonCode`, VI-001..006. Historical IDs are P3 IDs, not blocker IDs. F1 owns input fingerprint; S0 gate evaluation ID is optional because receipt lacks it. | F1 clean-session `BEGIN IMMEDIATE`; commits persisted gate on receipt, rolls back on overflow or exceptions. `RunGateOverflowRefusal` is a separate nonpersistable count-bearing type, not a receipt. Collision/replay precedences must remain unchanged. F1 rejects stored manifests with >20 omissions before gate. |
| F2 immutable `EvaluableReviewEvidenceV2` and nested `VerifiedFactV2`, `ObservationV2`, `ComparisonV2`, `EvidenceExclusionV2` → existing S1 `VerifiedFact`, `ObservationEvidence`/`ObservationView`, `ComparisonResult`, `EvidenceExclusion` | F2 <=5 docs, <=6 selected current observations, <=40 verified facts, <=100 history; selected and historical IDs, values, measure/unit, trust, comparison and exclusion reason carried in typed DTOs; F2 owns bridge digest separately from gate input digest. S1 reconciles stored rows to obtain missing patient/validation/decision details and uses enums; fact evidence is optional, not invented. `ObservationEvidence` is selected-only. | F2 demands matching already-persisted PROCEED and rolls back its own immediate read transaction, even on success. S1 re-reads after F2 in a separate snapshot and rolls back its own read; dirty entry is not touched. S1 maps drift and `ValidationError`/`ValueError` into `ToolResult` errors, not a separate typed representability refusal. These two snapshots are not atomic together. |
| P3 `verification_issue` rows via `quality.sync_issues` → real document API `_issue_schemas` DTO; future S0 `VerificationIssue` list | Row identity `verification_issue.id`, unique `(document_id, issue_type)` for non-null document; types VI-001..006; message <=240, row reason `String(64)` with no regex CHECK; sync drafts emit `unit_missing_or_unsupported`, `fact_unverified`, `multi_measurement_document`, `date_ambiguous`, `wrong_patient_document`, `value_unreadable`, `source_conflict_at_intake`. Fact ID linkage is stored JSON with producer `_fact_ids_for` capped at 8; API filters missing IDs and constructs evidence from stored fact spans or a document pointer and fallback extractor. S0 requires 1..8 provenance refs, <=8 unique fact IDs, lowercase reason shape, UTC `created_at`, and max 20 issues in whole state. Rows alone do not contain evidence; authoritative source is scoped stored fact/document data, with API fallback extractor a reconstruction rather than source attestation. Row ID is not F1 blocker identity. | P3 sync flushes under its caller's transaction; API endpoint controls transaction. S0 projection does not exist. A row, API DTO and S0 have differing validation constraints: invalid crafted DTO, malformed/drifted stored row, and a valid producer output exceeding state capacity must not be conflated. No evidence of a legitimate current graph issue-list scope is established. |

Static field/ownership details are in `backend/app/agents/state.py`, `backend/app/agents/tools.py`, `backend/app/services/p5_run_foundation.py`, `p5_run_gate.py`, `p5_evidence_bridge.py`, `backend/app/schemas/p5_review_evidence.py`, `backend/app/services/documents/{quality,issues}.py`, and `backend/app/api/v1/documents/read.py`. Existing contracts are in `docs/contracts/{STATE_AND_GRAPH_CONTRACT,TOOL_CONTRACTS,DATA_DICTIONARY,EXTRACTION_PROVENANCE}.md`. No blanket interpretation of all Pydantic exceptions as valid producer unrepresentability is justified.

### F03/F04 — supplementary migrated-0008 probe

The complete reproducible probe is included below. It creates six separate temporary migrated databases and synthetic byte files; fixtures **directly insert** synthetic documents, facts and doctor decisions. It calls actual `quality.sync_issues` for historical P3 issues, actual P4 selection and F0, F1, F2 services and S0 manifest validation; it does **not** establish that all fixture history was produced via real P3 upload/extraction/doctor APIs. This matters: it demonstrates an accepted-service/valid-stored-lineage boundary, but full end-to-end P3 producer reachability remains an owner proof obligation. No trigger was disabled. Each F0 success was explicitly committed by its caller. F1 manages its own commit/rollback; F2 rolls back its snapshot. `WorkflowRun`, `RunSourceOmission`, `RunGateEvaluation` counts before F0 and after caller commit were `(0,0,0)` → `(1,N,0)` for each case.

| N | P4 / F0 | F1 / F2 | S0 manifest |
|---|---|---|---|
| 0, 19, 20 | offline accepted; F0 persisted N omissions | F1 `proceed`, one evaluation row; F2 DTO returned | round-trip succeeds, exact N |
| 21, 28 | offline accepted; F0 persisted N omissions | F1 409 `E_VALIDATION` “Run manifest is invalid.”; zero gate rows; F2 same refusal | two validation errors for the two >20 omission lists; no partial state |
| 29 | P4 400 `E_VALIDATION` “Recovery lineage too large.” | F0/F1/F2 not called | not attempted |

A mathematical source bound under the stated inspector constraints is 28: for N distinct omitted ancestors, at most 8 per selected document, at least `ceil(N/8)` selected documents are needed and selected plus omitted must fit 32 distinct lineage documents. N=28 with four chains of seven meets that bound in the fixture; N=29 needs at least four selected plus 29 ancestors, exceeding 32. This establishes the **inspector/F0 accepted fixture** mismatch, not yet API-produced lineage reachability. F1 refuses before the S0 boundary; it does not create a fabricated gate ID. Existing focused tests include duplicate proposals, selected/omitted overlap, unavailable historical VI-002 and cross-patient ancestry, but this continuation did not measure every requested control through the full F0→F1→F2→S0 path.

For P3, the same run called `_issue_schemas` on 21 actual `sync_issues` rows from 21 separately stored synthetic omitted documents, then validated each API DTO via S0 JSON validation. They were VI-002 / `fact_unverified`, each with 4 linked facts and corresponding stored-span evidence. A `list[VerificationIssue]` adapter with S0's 20 limit round-tripped 20 and rejected 21 with `too_long`. This is a **collection-bound demonstration**, not proof that a legitimate future graph projects those 21 historical documents: their scope exceeds five selected documents and no such graph projection exists. The row has no persisted evidence payload, and no raw validation payload or source content is recorded here. Other actual producer reasons, 8/9 fact boundary, maximum message, invalid references and document-scope variants remain to be measured. No P3 producer defect is claimed from a crafted invalid DTO.

### F02 / implementation decision packet — provisional, owner ratification required

No executable adapter was implemented or experimentally exercised; do not treat the following as finalized or as graph authority. A possible internal immutable refusal at a future S2 projection boundary is `ProjectionRefusal(producer: Literal['f0_manifest','f1_receipt','f2_evidence','p3_issue'], reason: Literal['collection_capacity','field_unrepresentable','authoritative_provenance_unavailable'], actual_count: int | None, capacity: int | None, producer_run_id: UUID | None, producer_persisted: bool)`, with fixed ranges, no raw validation input/messages or content. Exact bounds, trusted identity, distinguishing non-persistable F1 overflow from valid already-persisted F0/F1 data, and the safe handling of unexpectedly large counts must be designed and tested before ratification; a generic Pydantic error must not be automatically classified as this refusal. A proposed pure signature is `project_manifest(receipt: RunFoundationReceipt, persisted_rows: ScopedManifestRows) -> SelectedSourceManifest | ProjectionRefusal`; `ScopedManifestRows` is a proposed immutable validated internal type, not a current class. Similar typed functions would separately accept actual F1 receipts, F2 DTOs and P3 scoped rows. Producer refusal, invalid caller payload, corrupted producer/storage data and infrastructure exceptions remain separate. The consumer must leave state unpublished, preserve existing producer commit ownership, and emit no gate decision, node completion, HALT or new persisted ID.

Candidate cohesive correction, pending evidence and explicit owner decision: widen **both** F1 omission acceptance and the two S0 manifest omission collections to the independently bounded 28, with exact preservation of every omission, doctor and historical issue ID, source hash, ordering and fingerprint; leave F0, P4 proposals, B1/B2 counts and S1 ownership unchanged. Candidate implementation paths: `backend/app/services/p5_run_gate.py`, `backend/app/agents/state.py`, plus a separately reviewed projection module under `backend/app/agents/` if authorized; candidate regressions `backend/tests/p5/test_p5_run_gate.py`, `backend/tests/p5/test_p5_state.py`, and a new projection test module only if explicitly authorized. Include F0/inspector boundary controls in `backend/tests/p5/test_p5_run_foundation.py` and `backend/tests/p4/test_p4_recovery_selection_candidate.py` if scope is approved. Contract paths `docs/contracts/STATE_AND_GRAPH_CONTRACT.md` and relevant data/tool contracts need review. This is a proposal, **not a silent widening or approval**. It affects internal F1/F2 and future S2 consumers, not an existing HTTP caller. Version/old-reader and checkpoint compatibility need an explicit fresh owner decision; prior 1.0.0 capacity ratification is not blanket authorization. No F0 change appears necessary for this candidate, but production-reachable lineage and control proofs are still outstanding. Whether P3 issues belong in graph state and how verified provenance is reconstructed are separate owner decisions; do not invent evidence or replace P3 IDs with F1 blockers. B3/B4, schema integrity, migration 0009, C/D and runtime remain gated, not prerequisites to claiming a completed proof here.

### Owner rerun packet for the executed fixture probe (partial, not a complete remaining-proof packet)

Required source `26dddd00e1080b80f51859c430dead72ea9e5ae4`, tree `79f38647b23a362feb87fde631bcec5677617da2`; or the documentation-only descendant with identical protected trees. Existing Windows/WSL Python 3.12 with locked dev dependencies is required for supported-runtime evidence. The following block is the **complete source of the supplementary probe actually run**, SHA-256 `da8ec59c5bdccfceebf02ada40d9abf2acd95a75b2a46addd48639f8a1e7b642`. From repository root, extract between exact marker lines with the Python snippet below to a NEW external scratch directory; verify its SHA-256 before executing. The script owns only its own `TemporaryDirectory` databases/files and cleans them on exit; it does not touch project runtime data. Capture stdout/stderr externally and honor nonzero exit. Expected outputs are listed above; the assertions enforce the main successful paths. This probe does not fill the missing full-producer or F02 evidence and must not be passed off as doing so.

```sh
mkdir -p /tmp/arena55-owner-proof
python - <<'PY'
from pathlib import Path
import hashlib
text=Path('docs/phase-reports/PHASE_5_REPORT.md').read_text()
start='<!-- ARENA55-PROBE-BEGIN -->\n```python\n'; end='\n```\n<!-- ARENA55-PROBE-END -->'
code=text.split(start,1)[1].split(end,1)[0]+'\n'
assert hashlib.sha256(code.encode()).hexdigest() == 'da8ec59c5bdccfceebf02ada40d9abf2acd95a75b2a46addd48639f8a1e7b642'
Path('/tmp/arena55-owner-proof/probe.py').write_text(code)
PY
PYTHONPATH=backend python /tmp/arena55-owner-proof/probe.py > /tmp/arena55-owner-proof/stdout.txt 2> /tmp/arena55-owner-proof/stderr.txt
status=$?; echo "probe exit=$status"; exit "$status"
```

Windows PowerShell can use the existing WSL Python 3.12 environment for these shell commands. Do not point the script at a real database or upload directory. Required imports include Alembic, SQLAlchemy, Pydantic, FastAPI and the repository application; migration uses the repository's own Alembic head. Store only synthetic logs externally. Remaining missing full-API fixture definitions and the typed-refusal experiment are **not** included below; Central Engineering must not regard this partial packet as complete.

<!-- ARENA55-PROBE-BEGIN -->
```python
import hashlib, tempfile
from pathlib import Path
from datetime import datetime, UTC, timedelta
from alembic import command
from alembic.config import Config
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app.core.paths import REPO_ROOT
from app.core.enums import Role
from app.core.policies import Principal
from app.core.errors import ApiError
from app.db.models import Document,ExtractedFact,FactVerification,Patient,User,UserSession,VerificationIssue,RunSourceOmission,WorkflowRun,RunGateEvaluation
from app.db.session import create_db_engine
from app.services.seed import seed_demo_data
from app.services.documents.quality import sync_issues
from app.services.p4_recovery_selection_candidate import CandidateDoctorOmission,inspect_offline_recovery_selection
from app.services.p5_run_foundation import create_run_foundation
from app.services.p5_run_gate import evaluate_run_verification_gate
from app.services.p5_evidence_bridge import build_run_evaluable_review_evidence
from app.agents.state import SelectedSourceManifest, VerificationIssue as StateIssue
from app.api.v1.documents.read import _issue_schemas
from app.services.documents.quality import QualitySummary
from pydantic import TypeAdapter, Field, ValidationError
from typing import Annotated
CLOCK=datetime(2026,11,14,12,tzinfo=UTC); AT='2026-06-14T08:00:00Z'; REASON='selected_separate_recovery_source'
def count(db,model): return db.scalar(select(func.count()).select_from(model))
def main(n):
 with tempfile.TemporaryDirectory(prefix='arena55-b2-') as tmp:
  root=Path(tmp); url=f'sqlite:///{root}/test.db'; cfg=Config(str(REPO_ROOT/'backend/migrations/alembic.ini')); cfg.attributes['configure_logger']=False; cfg.set_main_option('sqlalchemy.url',url); command.upgrade(cfg,'head'); engine=create_db_engine(url)
  with Session(engine,expire_on_commit=False) as db:
   seed_demo_data(db,password='-'.join(('synthetic','b2','fixture','only')),now=CLOCK,iterations=1000); db.commit()
   patient=db.execute(select(Patient).where(Patient.external_ref=='DEMO-A-001')).scalar_one(); user=db.execute(select(User).where(User.username=='demo_doctor')).scalar_one(); sid='aaaaaaaa-aaaa-4aaa-8aaa-000000000001'
   db.add(UserSession(id=sid,user_id=user.id,token_sha256=hashlib.sha256(b'synthetic-b2-session').hexdigest(),created_at='2026-11-01T00:00:00Z',expires_at='2026-12-01T00:00:00Z')); db.commit(); principal=Principal(user_id=user.id,username=user.username,display_name=user.display_name,role=Role(user.role),patient_id=user.patient_id,session_id=sid)
   def doc(label,parent=None,failed=False):
    raw=('synthetic pdf '+label).encode(); name=label+'.pdf'; (root/name).write_bytes(raw)
    d=Document(patient_id=patient.id,uploaded_by_user_id=user.id,original_filename=name,stored_path=name,mime_type='application/pdf',sha256=hashlib.sha256(raw).hexdigest(),size_bytes=len(raw),extraction_status='failed' if failed else 'verified',failure_code='measurement_rejected' if failed else None,document_patient_ref=patient.external_ref,document_patient_refs='["'+patient.external_ref+'"]',uploaded_at=AT,recovered_from_document_id=parent.id if parent else None); db.add(d); db.flush()
    for field,value,unit in [('report_date','2026-06-14',None),('test_name','glucose',None),('value','105','mg/dL'),('unit','mg/dL',None)]:
     f=ExtractedFact(document_id=d.id,patient_id=patient.id,field_name=field,raw_text=value,normalized_value=value,unit=unit,page_index=0,char_start=0,char_end=len(value),verification_status='rejected' if failed else 'verified',created_at=AT); db.add(f); db.flush(); db.add(FactVerification(fact_id=f.id,decision='rejected' if failed else 'verified',verified_by_user_id=user.id,decided_at=AT))
    db.flush()
    if failed:
     rows=sync_issues(db,document=d,conflict_tolerance=0.1); assert any(i.issue_type=='VI-002' and i.state=='open' for i in rows)
    db.commit(); return d
   sizes=([7,7,7,7] if n==28 else [min(8,n-i) for i in range(0,n,8)]) or [0]
   omitted=[]; selected=[]
   for i,size in enumerate(sizes):
    parent=None
    for j in range(size):
     parent=doc(f'{n}-{i}-{j}',parent,True); omitted.append(parent)
    selected.append(doc(f'{n}-{i}-selected',parent,False))
   proposals=tuple(CandidateDoctorOmission(x.id,REASON) for x in omitted); chosen=tuple(x.id for x in selected)
   if n==29:
    try: inspect_offline_recovery_selection(db,principal=principal,patient_id=patient.id,selected_document_ids=chosen,omission_proposals=proposals,as_of_utc=CLOCK)
    except ApiError as exc: print('n 29 lineage refusal',exc.status_code,exc.code,str(exc)); assert exc.status_code==400 and str(exc)=='Recovery lineage too large.'; return
    raise AssertionError('29 should exceed lineage')
   if n==28:
    projected=[]
    for d in omitted[:21]:
     rows=db.execute(select(VerificationIssue).where(VerificationIssue.document_id==d.id,VerificationIssue.state=='open').order_by(VerificationIssue.issue_type)).scalars().all()
     facts=db.execute(select(ExtractedFact).where(ExtractedFact.document_id==d.id).order_by(ExtractedFact.page_index,ExtractedFact.char_start,ExtractedFact.id)).scalars().all()
     p3=_issue_schemas(QualitySummary(issues=tuple(rows),pending_fact_count=4,candidate_value_count=1),document_id=d.id,facts=facts,attempts=[])
     projected.append(StateIssue.model_validate_json(p3[0].model_dump_json()))
    adapter=TypeAdapter(Annotated[list[StateIssue],Field(max_length=20)])
    assert adapter.validate_json(adapter.dump_json(projected[:20])) == projected[:20]
    try: adapter.validate_python(projected)
    except ValidationError as exc: print('P3 response/state',len(projected),'types',sorted({v.issue_type.value for v in projected}),'reasons',sorted({v.reason_code for v in projected}),'fact_counts',sorted({len(v.fact_ids) for v in projected}),'20 roundtrip yes 21 rejected',exc.errors()[0]['type'])
    else: raise AssertionError('21 should fail')
   inspected=inspect_offline_recovery_selection(db,principal=principal,patient_id=patient.id,selected_document_ids=chosen,omission_proposals=proposals,as_of_utc=CLOCK); print('n',n,'offline',inspected.offline_selection_shape_valid,'blocks',[(x.reason_code) for x in inspected.blockers]); assert inspected.offline_selection_shape_valid
   pid=patient.id; before=(count(db,WorkflowRun),count(db,RunSourceOmission),count(db,RunGateEvaluation)); db.rollback()
   out=create_run_foundation(db,principal=principal,patient_id=pid,document_ids=chosen,observation_ids=(),omissions=proposals,client_request_id=f'synthetic-{n}',as_of_utc=CLOCK,auth_clock=lambda:CLOCK+timedelta(minutes=10)); assert db.in_transaction(); db.commit(); after=(count(db,WorkflowRun),count(db,RunSourceOmission),count(db,RunGateEvaluation)); print('F0 counts',before,after); assert after[0]==before[0]+1 and after[1]==before[1]+n
   rid=out.run_id; db.rollback()
   try:
    gate=evaluate_run_verification_gate(db,principal=principal,run_id=rid,validation_clock=CLOCK,upload_root=str(root)); print('F1',type(gate).__name__,getattr(gate,'decision',None),len(getattr(gate,'issues',()))); assert n<=20 and gate.decision=='proceed'
   except ApiError as exc: print('F1 refusal',exc.status_code,exc.code,str(exc)); assert n>20 and exc.status_code==409
   db.rollback(); print('gate_rows',count(db,RunGateEvaluation)); db.rollback()
   try:
    e=build_run_evaluable_review_evidence(db,principal=principal,run_id=rid,validation_clock=CLOCK,upload_root=str(root)); print('F2',type(e).__name__); assert n<=20
   except ApiError as exc: print('F2 refusal',exc.status_code,exc.code,str(exc)); assert n>20 and exc.status_code==409
   db.rollback()
   rows=db.execute(select(RunSourceOmission).where(RunSourceOmission.workflow_run_id==rid).order_by(RunSourceOmission.document_id)).scalars().all()
   fields=dict(document_ids=sorted(chosen),documents=[dict(document_id=d.id,source_sha256=d.sha256,source_status=d.extraction_status) for d in sorted(selected,key=lambda d:d.id)],omission_document_ids=[r.document_id for r in rows],omissions=[dict(document_id=r.document_id,vi002_issue_id=r.vi002_issue_id,reason_code=r.reason_code,doctor_id=r.doctor_id,source_sha256=r.source_sha256) for r in rows])
   try:
    m=SelectedSourceManifest.build(**fields); assert SelectedSourceManifest.model_validate_json(m.model_dump_json())==m; print('S0 roundtrip',len(m.omissions)); assert n<=20 and len(m.omissions)==n
   except ValidationError as exc: print('S0 refusal',type(exc).__name__,len(exc.errors())); assert n>20 and len(exc.errors())==2
  engine.dispose()
for n in (0,19,20,21,28,29): main(n)
```
<!-- ARENA55-PROBE-END -->

**Remaining blockers:** supported-runtime execution of the packet; full real P3 source-upload/recovery/decision lineage rather than directly inserted setup rows; 0/19/20/21/max plus duplicate, overlap, unauthorized and invalid-history end-to-end controls; P3 scoped 20/21 and per-field limits; F02 typed-refusal and exact round-trip experiments; comprehensive matrix and finalized signatures/ownership; review and owner ratification of any correction. Existing P3/P4 limitations, B3/B4, schema integrity, migration 0009, C/D, runtime activation and issue #14 stay open. No merge, self-approval, phase advancement, clinical conclusion or clinical use.

**Probe/check development record:** initial scratch invocation exited 1 because a setup read transaction was still active at F0 entry; after retaining the patient ID before rollback, the next exited 1 when the diagnostic tried to access nonexistent `ApiError.message`. The next invocation exited 0 with 0/19/20/21/28 results; an expanded attempt exited 1 because strict S0 Python validation was incorrectly fed JSON-mode strings rather than JSON validation. The corrected expanded probe and the final version embedded above both exited 0 with the results tabulated. No failing attempt was represented as successful. On the first scan after embedding the code, scanner exited 1 on its synthetically named literal seed-password pattern. The synthetic seed was changed to a joined fixture string in the uncommitted append; the final probe was rerun successfully and the final scanner exited 0. No credential was used or recorded.

## 2026-12-06 — B2 completion continuation: API-produced lineage and partial projection experiment

**Status: incomplete.** This adds real-producer evidence and a disposable prototype, but does not satisfy the requested comprehensive owner packet, complete negative-control matrix or F02 proof. `B2_REMAINING=OWNER_PROOF_EXECUTION_REQUIRED` (not COMPLETE_PROOF_PACKET); `P5=IN_REVIEW_NOT_ACCEPTED`. No executable source, tests, migration or runtime was changed. Academic / synthetic data only; not for clinical use.

Entry HEAD `c4c48c8acd50509adf481aabd5d1036f8a768341`, tree `acbf1bfa79d11c423d980411115a601cf160c039`, clean worktree, non-shallow repository, accepted main `26dddd00e1080b80f51859c430dead72ea9e5ae4` is ancestor, remote assigned branch and remote main matched. Both live owner authorizations were reverified: [original proof](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/49#issuecomment-7449117177) and [supplementary environment recovery](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/55#issuecomment-7449244707). Existing `/tmp/arena55-b2-recovery-deps` reused; Python 3.11.2 / SQLite 3.40.1 / SQLAlchemy 2.1.8 / Pydantic 2.14.3 / FastAPI 0.162.7 / pytest 9.2.0. This is supplementary, not supported-runtime acceptance.

### Real P3 path and F0/F1/S0 results

A temporary pytest probe (source below) used the repository's real migrated 0008 P3 fixtures, TestClient, actual patient bearer session, actual upload/extraction of synthetic text-layer PDFs, doctor verify/reject endpoints, P3-created `verification_issue` rows, and recovered uploads with actual `recovery_of` links. It created distinct 20-, 21- and 28-omission scenarios (three, three and four selected documents respectively), with each omitted ancestor rejected by the doctor and each selected terminal document verified. The selected chains used different dates to avoid unrelated same-day source-conflict blockers. Actual output, command exit 0:

```text
API n 20 offline valid True blocks []
API n 20 F1 proceed
API n 21 offline valid True blocks []
API n 21 F1 refusal 409 E_VALIDATION Run manifest is invalid.
API n 28 offline valid True blocks []
API n 28 F1 refusal 409 E_VALIDATION Run manifest is invalid.
4 passed in 5.44s
```

For all three, P4 inspection accepted the full API-created ancestry and the F0 service succeeded; the caller committed. The probe asserted exact sorted saved omission IDs against receipt IDs, exact per-document original open VI-002 ID, actual doctor ID, original document hash and omission reason. The 20 manifest was built from actual stored rows and round-tripped with the same fingerprint; the 21/28 cases returned the scratch capacity-refusal type before creating any S0 manifest. On 21/28, F1 returned the exact `409 E_VALIDATION` / `Run manifest is invalid.`; its own transaction was ended, with zero gate evaluation, blocker or `workflow.gate.evaluated` audit rows. No partial state was published. This **upgrades** the earlier valid-fixture-only 21/28 reachability result to API-produced ancestry and real F0 persistence in supplementary Python 3.11. F2 was not run in this new API experiment; prior F2 evidence remains the earlier fixture experiment. The successful 20 F1 receipt was round-tripped through the scratch `project_gate`, retaining its F1 fingerprint and leaving optional persisted gate-evaluation ID `None`.

The first version used a single report date for every selected chain; all three tests failed because P3 correctly left selected-source conflict issues open (`open_verification_issue`). This was a fixture error, not an established bound or an attempt to bypass a guard. Changing synthetic dates by chain produced the results above without touching production validators or triggers. Initial scratch runs exited 1 (three failures); the final command below exited 0. The prior 0/19/20/21/28 fixture and 29 lineage evidence is unchanged. Source and existing P3 `test_r6_recovery_source_correctness` additionally show consecutive recovery is permitted; that test exercises one cross-patient refusal and a two-recovery chain, but is not a substitute for all requested negative controls.

### F02: narrowly scoped experimental projection, not a final implementation contract

The following test defines disposable `ProjectionRefusal` and `project_manifest`/`project_gate`. In this experiment the manifest projector is called only after actual F0 success and caller commit, queries saved source rows, checks receipt IDs exactly and refuses only the known >20 capacity mismatch; it never catches all Pydantic errors and never invents a gate ID, decision or state. It demonstrates exact 20 manifest preservation and 21/28 refusal. It is **not suitable for deployment**: receipt authenticity is guaranteed only by test call discipline; the helper uses assertions and its signature accepts a dataclass that a caller could construct. It does not verify all metadata corruption, transaction ownership or every boundary, so its types/signatures are experimental rather than ratifiable final design. A crafted `RunGateOverflowRefusal` control is passed through unchanged; this shows type separation only, not a producer-origin overflow experiment. Existing F1 overflow and 119-issue/message-distinct tests remain accepted evidence, not newly exercised by this helper. F2/S1 already map drift/projection errors to `ToolResult` and retain their read-only ownership; duplicating those adapters is not justified by this experiment.

A future real trusted boundary must explicitly authenticate its scoped persisted inputs; use bounded closed-vocabulary metadata, preserve actual counts, and distinguish valid saved producer overflow from pre-persistence F1 overflow, invalid caller input, corruption and infrastructure failure. It must leave state unpublished on refusal without rollback of another owner's transaction. It must not use an exception-wide Pydantic catch as evidence of a valid producer defect. Exact validated types and the 119-issue and message-distinct round-trips through the *new* projection remain unproven.

### P3 scope and capacity decision remains open

`STATE_AND_GRAPH_CONTRACT.md` names N2's verification output and distinguishes P3 issues from F1 blockers, but does not explicitly settle whether the state list includes only open selected-document P3 issues, historical omitted-document issues, or any unselected patient issues. S0 enforces unique P3 IDs and max 20; F1 historical IDs identify omitted VI-002 independently. `_issue_schemas` filters missing stored fact links and constructs document fallback evidence, so it must not be assumed a lossless authoritative runtime projection. The previous 21-DTO list test does not determine legitimate graph scope. The concrete owner decision is scope/open-vs-resolved membership and authoritative reconstruction rules; capacity must follow that scope and real producer limits. Do not automatically widen this list to 28 or 220. Missing/invalid provenance should be refused or verified against the actual scoped source, not fabricated. Full P3 per-field and scoped 20/21 producer witnesses remain outstanding.

### Candidate omission correction comparison (not authorized implementation)

* **A — align F1 and S0 to 28:** candidate constants `MAX_MANIFEST_OMISSIONS = 28` in `backend/app/agents/state.py` and a named matching F1 stored-manifest limit in `backend/app/services/p5_run_gate.py`; preserve full IDs, ordering, messages, fingerprints, source/doctor/VI-002 verification, F1's historical replay/collision priority, and all other bounds. It would permit F1 to examine already-persisted valid 21–28 manifests after independent validation, instead of stranding them. F2 currently invokes locked F1 inspection and must be regression-tested as a consumer; no HTTP F1/F2 caller or runtime graph exists. Any source/version/fingerprint behavior must be proven, not inferred from changing a literal. Older state readers reject expanded lists; state-schema/checkpoint compatibility and version policy require explicit owner ratification. Existing schema 1.0.0 is not blanket approval for this further widening.
* **B — reject >20 in F0 before persistence:** prevents new large manifests but narrows accepted F0 behavior and does not repair already persisted valid 21–28 rows. It modifies F0's preventive-fencing boundary and requires care not to alter locking, clock separation, transaction ownership, 13-model inventory or replay semantics. It is not preferred here.

Both options must continue rejecting invalid stored manifests and preserve all safety/authority boundaries. A is the narrower semantic correction given the actual API witness, **subject to owner review**, not implemented. Candidate regressions: `backend/tests/p5/test_p5_run_gate.py`, `backend/tests/p5/test_p5_evidence_bridge.py`, `backend/tests/p5/test_p5_state.py`, `backend/tests/p5/test_p5_run_foundation.py`, `backend/tests/p4/test_p4_recovery_selection_candidate.py`, and a separately authorized new test/module for trusted projection if the owner ratifies one. Contracts `docs/contracts/STATE_AND_GRAPH_CONTRACT.md` and any affected tool/data contract must be reviewed. B3/B4, schema integrity, 0009, C/D and runtime remain open.

### Executed verification

* Scratch command: `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend:backend/tests/p3:backend/tests/p2:scripts/python /usr/bin/python -m pytest -p conftest -s -q --tb=short --show-capture=no /tmp/arena55_api_chain_test.py` → exit 0, 4 passed; exact source SHA-256 `c8c88ea7df237c62a6c3f71c8b28e31c27257f7f2ed2f4597138837a66cdc0e8`. The three parameter cases run real API/service flows; the fourth is the crafted overflow type control.
* `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest backend/tests/p3/test_p3_rejection_recovery.py::test_r6_recovery_source_correctness backend/tests/p4/test_p4_recovery_selection_candidate.py backend/tests/p5/test_p5_state.py::test_b2_migrated_f0_f1_119_issue_witness backend/tests/p5/test_p5_state.py::test_b2_migrated_f1_message_multiplicity backend/tests/p5/test_p5_s1_tools.py` → exit 0, 82 passed.
* Complete 1661 node IDs collected with `--collect-only -o addopts='' -q`, exactly ordered-equal to the prior accepted-main archive collection; P2 284 / P3 443 / P4 379 / P5 421 / other 134. Targeted `test_handoff_test_count_matches_the_suite_it_describes` under normal pytest configuration → exit 0, 1 passed. Ruff lint and format → exit 0, 147 files already formatted; scanner → exit 0. No full backend run was repeated.

### Reproducible source for this supplementary experiment (NOT the requested complete packet)

The block is exact UTF-8 test source, SHA-256 `c8c88ea7df237c62a6c3f71c8b28e31c27257f7f2ed2f4597138837a66cdc0e8`. It depends on the accepted repository's P3 test fixtures and fixture builder, rather than being self-contained. To reproduce, extract between the markers to a temporary file with `.py` suffix, verify the hash, set `PYTHONPATH` to the dependency directory (if needed), `backend`, `backend/tests/p3`, `backend/tests/p2`, `scripts/python` using the platform's path separator, and run `python -m pytest -p conftest -s -q --tb=short --show-capture=no <temporary-file>`. The P3 pytest fixtures create migrated DBs and upload files in pytest `tmp_path`, close TestClient/sessions and dispose engines; they never target application data. This is a reproducible evidence fragment only. It lacks the requested unified Windows-portable, complete proof packet and must not be represented as one.

<!-- ARENA55-API-PROBE-BEGIN -->
```python
from datetime import timedelta
import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Literal
from uuid import UUID
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.enums import Role
from app.core.policies import Principal
from app.db.models import User,UserSession,Patient,VerificationIssue,RunSourceOmission,RunGateEvaluation,RunGateBlocker,AuditEvent,RunSelectedDocument,Document
from app.agents.state import SelectedSourceManifest,GateEvaluationRef
from app.services.p5_run_foundation import RunFoundationReceipt
from app.services.p5_run_gate import RunGateReceipt,RunGateOverflowRefusal
from sqlalchemy import func
from app.services.p4_recovery_selection_candidate import CandidateDoctorOmission,inspect_offline_recovery_selection
from app.services.p5_run_foundation import create_run_foundation
from app.services.p5_run_gate import evaluate_run_verification_gate
from app.core.errors import ApiError
from support import FIXED_NOW
from test_p3_rejection_recovery import _glucose_pdf,_accepted,_reject_value,_facts,_verify

@dataclass(frozen=True, slots=True)
class ProjectionRefusal:
    producer: Literal['f0_manifest']
    reason: Literal['omission_capacity']
    run_id: UUID
    actual_count: int
    capacity: Literal[20] = 20
    producer_persisted: Literal[True] = True


def project_manifest(session: Session, receipt: RunFoundationReceipt) -> SelectedSourceManifest | ProjectionRefusal:
    # Experimental-only trusted input from real F0; caller has committed the rows.
    docs=session.execute(select(RunSelectedDocument).where(RunSelectedDocument.workflow_run_id==receipt.run_id).order_by(RunSelectedDocument.document_id)).scalars().all()
    rows=session.execute(select(RunSourceOmission).where(RunSourceOmission.workflow_run_id==receipt.run_id).order_by(RunSourceOmission.document_id)).scalars().all()
    assert tuple(x.document_id for x in docs)==receipt.document_ids
    assert tuple(x.document_id for x in rows)==receipt.omission_document_ids
    assert not receipt.observation_ids
    if len(rows)>20:
        assert len(rows)<=28
        return ProjectionRefusal(producer='f0_manifest',reason='omission_capacity',run_id=UUID(receipt.run_id),actual_count=len(rows))
    return SelectedSourceManifest.build(document_ids=[d.document_id for d in docs],documents=[dict(document_id=d.document_id,source_sha256=d.source_sha256,source_status=d.source_status) for d in docs],omission_document_ids=[r.document_id for r in rows],omissions=[dict(document_id=r.document_id,vi002_issue_id=r.vi002_issue_id,reason_code=r.reason_code,doctor_id=r.doctor_id,source_sha256=r.source_sha256) for r in rows])


def project_gate(receipt: RunGateReceipt | RunGateOverflowRefusal) -> GateEvaluationRef | RunGateOverflowRefusal:
    if isinstance(receipt,RunGateOverflowRefusal):
        return receipt
    assert isinstance(receipt,RunGateReceipt)
    return GateEvaluationRef.model_validate_json(json.dumps(asdict(receipt)))


@pytest.mark.parametrize('n',[20,21,28])
def test_api_chains(api,patient_headers,doctor_headers,fixtures,db,p3_engine,p3_settings,n):
    omitted=[]; selected=[]; sizes=([7,7,7,7] if n==28 else [min(8,n-i) for i in range(0,n,8)])
    for c,size in enumerate(sizes):
        parent=None
        for j in range(size+1):
            payload=_glucose_pdf(fixtures,value=str(200+n*10+c*20+j),date=f'2026-10-{10+c:02d}')
            doc=_accepted(api,patient_headers,payload,filename=f'synthetic-{n}-{c}-{j}.pdf',data={'recovery_of':parent} if parent else None)
            if j<size:
                response=_reject_value(api,doctor_headers,doc); assert response.status_code==200, response.text
                omitted.append(doc); parent=doc
            else:
                for fact in _facts(api,doctor_headers,doc):
                    response=_verify(api,doctor_headers,doc,fact['fact_id']); assert response.status_code==200,response.text
                selected.append(doc)
    user=db.execute(select(User).where(User.username=='demo_doctor')).scalar_one()
    token=doctor_headers['Authorization'].split()[-1]
    stored=db.execute(select(UserSession).where(UserSession.token_sha256==hashlib.sha256(token.encode()).hexdigest())).scalar_one()
    patient=db.execute(select(Patient).where(Patient.external_ref=='DEMO-A-001')).scalar_one()
    principal=Principal(user_id=user.id,username=user.username,display_name=user.display_name,role=Role(user.role),patient_id=user.patient_id,session_id=stored.id)
    pid=patient.id
    issues=db.execute(select(VerificationIssue).where(VerificationIssue.document_id.in_(omitted),VerificationIssue.issue_type=='VI-002',VerificationIssue.state=='open')).scalars().all()
    assert len(issues)==n
    db.rollback()
    proposals=tuple(CandidateDoctorOmission(doc,'selected_separate_recovery_source') for doc in omitted)
    with Session(p3_engine) as s:
        inspection=inspect_offline_recovery_selection(s,principal=principal,patient_id=pid,selected_document_ids=tuple(selected),omission_proposals=proposals,as_of_utc=FIXED_NOW)
        print('API n',n,'offline valid',inspection.offline_selection_shape_valid,'blocks',[(x.reason_code) for x in inspection.blockers])
        assert inspection.offline_selection_shape_valid, [x.reason_code for x in inspection.blockers]
        s.rollback()
        receipt=create_run_foundation(s,principal=principal,patient_id=pid,document_ids=tuple(selected),observation_ids=(),omissions=proposals,client_request_id=f'api-chain-{n}',as_of_utc=FIXED_NOW,auth_clock=lambda:FIXED_NOW+timedelta(minutes=1)); s.commit()
        rows=s.execute(select(RunSourceOmission).where(RunSourceOmission.workflow_run_id==receipt.run_id).order_by(RunSourceOmission.document_id)).scalars().all()
        assert [r.document_id for r in rows]==sorted(omitted)==list(receipt.omission_document_ids)
        issue_by_doc={i.document_id:i.id for i in issues}
        for row in rows:
            original=s.get(Document,row.document_id)
            assert row.vi002_issue_id==issue_by_doc[row.document_id] and row.doctor_id==principal.user_id
            assert row.source_sha256==original.sha256 and row.reason_code=='selected_separate_recovery_source'
        outcome=project_manifest(s,receipt)
        if n<=20:
            assert isinstance(outcome,SelectedSourceManifest)
            assert SelectedSourceManifest.model_validate_json(outcome.model_dump_json())==outcome
            assert outcome.selection_fingerprint==outcome.compute_fingerprint()
            assert [x.document_id for x in outcome.omissions]==sorted(omitted)
        else:
            assert outcome==ProjectionRefusal('f0_manifest','omission_capacity',UUID(receipt.run_id),n)
            assert not hasattr(outcome,'gate_evaluation_id') and not hasattr(outcome,'decision')
        s.rollback()
        try:
            gate=evaluate_run_verification_gate(s,principal=principal,run_id=receipt.run_id,validation_clock=FIXED_NOW,upload_root=str(p3_settings.upload_dir))
            print('API n',n,'F1',gate.decision); assert n==20
            state_gate=project_gate(gate); assert isinstance(state_gate,GateEvaluationRef)
            assert state_gate.gate_evaluation_id is None and state_gate.input_fingerprint_sha256==gate.input_fingerprint_sha256
            assert state_gate.model_dump(mode='json',exclude={'gate_evaluation_id'})==json.loads(json.dumps(asdict(gate)))
            assert GateEvaluationRef.model_validate_json(state_gate.model_dump_json())==state_gate
        except ApiError as e:
            print('API n',n,'F1 refusal',e.status_code,e.code,str(e)); assert n>20 and e.status_code==409 and str(e.code)=='E_VALIDATION' and str(e)=='Run manifest is invalid.'
            assert not s.in_transaction()
            assert s.scalar(select(func.count()).select_from(RunGateEvaluation).where(RunGateEvaluation.workflow_run_id==receipt.run_id))==0
            assert s.scalar(select(func.count()).select_from(RunGateBlocker))==0
            assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.workflow_run_id==receipt.run_id,AuditEvent.event_type=='workflow.gate.evaluated'))==0
            s.rollback()


def test_overflow_is_not_a_receipt_projection():
    # Crafted control: type separation only, not proof that F1 produced this object.
    refusal=RunGateOverflowRefusal(run_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',input_fingerprint_sha256='a'*64,blocking_fact_count=41)
    assert project_gate(refusal) is refusal
    assert not hasattr(refusal,'decision') and not hasattr(refusal,'gate_evaluation_id')
```
<!-- ARENA55-API-PROBE-END -->

**Still required before a complete packet/disposition:** one combined self-contained Windows-portable source and hash-verified extractor, executed on supplementary Python before transfer; full API and deliberately invalid/drift negative controls with row/transaction assertions; P3 documented scope decision and scoped 20/21 evidence; safe trusted producer boundary, complete typed refusal/overflow/infrastructure/corruption separation, 119/message-multiplicity round-trip and rollback ownership; F2 consistency and full identity/fingerprint preservation; supported Python 3.12 owner execution; independent review and exact executable-scope ratification. Do not confuse existing focused test passes or ordinary hosted CI with execution of this untracked scratch probe. Issue #14 remains open; no merge, self-approval, clinical conclusion, runtime activation or phase advancement.

Scanner note: the first post-append scan exited 1 because its forbidden-claim pattern matched a negated readiness phrase in this newly added prose. That phrase was reworded before publication; no prior document bytes were changed. The final post-correction scan was rerun as recorded in the session.

## 2026-12-06 — P5-S2-B2 omission alignment candidate (review required)

**Status:** `B2_OMISSION_ALIGNMENT=CANDIDATE_REVIEW_REQUIRED`; general projection-refusal and P3 representability remain OPEN; P5 IN_REVIEW_NOT_ACCEPTED. Academic / synthetic data only; not for clinical use. Owner authorization [OWNER-AUTHORIZE-P5-S2-B2-OMISSION-ALIGNMENT](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/55#issuecomment-7449474968) was verified live and recorded in the tracker before executable edits. Entry `ed055140b9dacee8b7b609c9547311127ef0a95b`, tree `8cda0fced814f67b8416c3e2ec23ffe8cdc80def`; worktree clean, history non-shallow, accepted main `26dddd00e1080b80f51859c430dead72ea9e5ae4` an ancestor, local/remote assigned branch and remote main matched.

### Change and durable regression

`backend/app/services/p5_run_gate.py` defines `MAX_GATE_OMISSIONS = 28` and uses it solely in the existing stored-manifest omission predicate. `backend/app/agents/state.py` sets `MAX_MANIFEST_OMISSIONS = 28`, used by both existing omission lists. No other gate or state bound, fingerprint recipe, F0/P4/F2 executable, migration, authorization or transaction behavior is changed. The owner explicitly retained workflow, gate, bridge and state-schema versions for this bounded pre-runtime expansion. Old readers reject state omission lists above 20; existing shapes remain valid; no checkpoint compatibility, migration or silent conversion is claimed. The state/graph contract records these limits and open obligations.

`backend/tests/p5/test_p5_run_gate.py::test_omission_capacity_api_produced_recovery_chains` is a normal collected regression using migrated SQLite, actual patient upload/recovery, synthetic text-layer extraction and doctor rejection/verification, with real P3 historical VI-002 rows. For 0, 19, 20, 21 and 28 omissions it verifies P4 inspection, F0 caller commit, every stored omission ID, original historical issue ID, doctor, source hash and reason, S0 manifest round-trip and fingerprint, F1 receipt, exact replay, F2 matching stored PROCEED and exact historical issue IDs/fingerprint, and S0 gate/evidence reference round-trips. No node or runtime authority is created. Before first corrected evaluation, the test temporarily sets only the F1 named limit to the exact entry limit 20 against the identical saved rows: 21 and 28 receive 409 without an F1 evaluation row, then the corrected limit obtains their **first genuine** decision; at <=20 the original evaluation is replayed with identical fingerprint and semantic receipt. This models the entry predicate; it does not fabricate historic gate receipts.

The two existing state test identities were retained. Their explicit omission bounds now assert 28, not 20. `test_m05_document_and_omission_caps` checks exact 20/21/28 member preservation and round-trip, rejects 29, and retains existing unrelated assertions. A deterministic 20-omission snapshot's S0 fingerprint was independently measured on accepted-main archive and candidate as `68558f11af6f711121fae8bab7c038c46e6bec94cb878e884c38ee736279d6d5`; the same digest is pinned in the test. All other state limits including 220 issues, 40 blocking facts, 40 historical issue IDs and 20 P3 verification issues remain unchanged.

For negative cases, the new API test uses actual rejected-recovery chains: 29 ancestors plus four selected documents exceed 32 distinct lineage documents and F0 returns 400; a single nine-ancestor chain yields `recovery_chain_too_deep` and F0 returns 409. Both leave no run, omission or gate rows and F0's transaction is ended. A **deliberately injected storage-drift control** adds a 29th omission row for an already-selected source to an existing 28-omission run after its valid gate: F0 could not produce this overlap, and the insert does not disable database triggers. F1 refuses the invalid stored count before replay and does not add gate, blocker or gate-audit rows. This is not evidence that a valid 29-omission run is producer-reachable. Existing focused P4/F0/F1 tests exercise duplicate proposals, selected rejected/omitted source handling, missing/resolved historical VI-002, cross-patient ancestry, wrong/expired/revoked authority and source-byte drift. Not every such control was repeated against a 28-omission manifest; do not interpret the positive capacity tests as an authorization bypass proof beyond the tested checks.

### Actual verification; supplementary Python 3.11 only

External `/tmp/arena55-b2-recovery-deps` reused (CPython 3.11.2, SQLite 3.40.1, SQLAlchemy 2.1.8, Pydantic 2.14.3, pytest 9.2.0). No project dependency or interpreter requirement changed. Hosted Python 3.12 and owner Windows remain required.

* `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest backend/tests/p5/test_p5_run_gate.py::test_omission_capacity_api_produced_recovery_chains` → exit 0, **7 passed** (0/9/19/20/21/28/29).
* Same environment, `pytest backend/tests/p4 backend/tests/p5` → exit 0, **803 passed, 4 skipped**, including full P4/P5, F0/F1/F2, B1 overflow, B2 119-issue and message-distinct witnesses, state and B5 tests.
* Complete collection using `--collect-only -o addopts='' -q` to display IDs: **1668**, P2 284, P3 443, P4 379, P5 428, other 134. Set comparison to accepted-main 1661: zero removed and seven added IDs, exactly `backend/tests/p5/test_p5_run_gate.py::test_omission_capacity_api_produced_recovery_chains[0]`, `[9]`, `[19]`, `[20]`, `[21]`, `[28]`, `[29]` (the bracket suffixes share that full prefix). All prior node identities are preserved.
* Normal-configuration D-09 command `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` → exit 1: handoff still quotes 1661, actual collection is **1668 / 443**. No guard, handoff or pytest options were changed. This exact pairing requires **separate owner authorization** before any handoff correction; the current hosted backend is expected to fail this guard unless separately resolved.
* First full backend invocation with `PYTHONPATH=/tmp/arena55-b2-recovery-deps:backend /usr/bin/python -m pytest` → exit 1, **1662 passed, 4 skipped, 2 failed**: D-09 and `test_cleanup_releases_every_pool_not_just_the_file`, whose intentionally isolated child could not import SQLAlchemy from the PYTHONPATH-only dependency directory. A separate external 3.11 venv with a `.pth` pointing at the same hash-locked target was created; its targeted isolated-child test passed (exit 0). `PYTHONPATH=backend /tmp/arena55-omission-venv/bin/python -m pytest` → exit 1, **1663 passed, 4 skipped, 1 failed**, only D-09. No unsupported-runtime result is claimed as supported-runtime acceptance.
* Disposable migrated SQLite `upgrade head → downgrade 0007 → upgrade head` → exit 0. OpenAPI → exit 0 (17 paths / 18 operations / 43 schemas). `ruff check backend/`, `ruff format --check backend/` → exit 0 (147 already formatted). Repository scanner → exit 0. A preliminary Ruff check reported two C408 issues in new test code; they were corrected and Ruff rerun successfully.

**Remaining blockers:** separate D-09 1668/443 owner decision; exact-head hosted CI and owner Windows 3.12 verification; independent review of the capacity candidate; general trusted projection-refusal distinction, P3 issue scope/provenance/capacity and future N2/N3 integration. B3/B4, schema integrity, migration 0009, C/D, runtime activation, issue #14 and existing P3/P4 limitations stay open. No merge, self-approval, graph execution, policy activation or phase advancement.

## 2026-12-06 — B2 omission alignment R1 and D-09 reconciliation

**P5 remains IN_REVIEW_NOT_ACCEPTED.** This is a bounded test and documentation correction, not a new production implementation, runtime activation or owner acceptance. Live [OWNER-AUTHORIZE-P5-S2-B2-OMISSION-R1-D09-1668-443](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/55#issuecomment-7449879403) was verified and recorded in the progress tracker before changes. Entry HEAD `cbc84b00215f64b14e50c6d0a8d688d768ed5e5f`, tree `43e2a9c74af3f38a24df9081c61bba0889a606df`; assigned local and remote branches matched, worktree clean, history non-shallow, and accepted main `26dddd00e1080b80f51859c430dead72ea9e5ae4` is an ancestor. No production source, other tests, dependency, version, CI, migration, contract, or guard was changed.

The existing `test_omission_capacity_api_produced_recovery_chains` asserts the actual production `MAX_GATE_OMISSIONS` is 28, temporarily sets 20 **only within** `monkeypatch.context()`, and checks restoration before the real corrected gate and storage-drift paths. All seven parameter identities remain unchanged. On old-predicate refusal the test verifies 409 `E_VALIDATION`, no gate/blocker/gate-audit rows, unchanged committed run/omission row identities and values, unchanged P3 ledger, and ended F1 transaction. For corrected valid cases it verifies exactly one persisted gate evaluation with the actual receipt's version, decision, fingerprint and exact historical issue IDs, exactly one gate audit, no replay writes, F2's exact stored gate ID, historical IDs and fingerprint, F2 transaction cleanup, and unchanged F0 selections and P3 ledger through gate, replay and bridge. Existing 29-row storage-drift control remains expressly invalid storage, not producer reachability.

### Collection and D-09

Using supplementary CPython 3.11.2 with the existing external hash-locked dependency target and external venv, entry-candidate Git archive and current tree were each collected with `--collect-only -o addopts='' -q` only to display IDs. Both returned **1668** ordered-identical IDs. All 1661 accepted-main IDs remain, with exactly the same seven added `backend/tests/p5/test_p5_run_gate.py::test_omission_capacity_api_produced_recovery_chains[0]`, `[9]`, `[19]`, `[20]`, `[21]`, `[28]`, `[29]`. P2 284 / P3 443 / P4 379 / P5 428 / other 134. Only after that comparison, the owner-authorized D-09 handoff was appended with the guard-compatible **1668 collected**, of which **443** are the P3 suite. The guard and pytest configuration were not modified. This is collection evidence, not Windows acceptance.

### Verification actually executed

All commands below are supplementary Python 3.11, not supported-runtime acceptance. The venv `/tmp/arena55-omission-venv` points to the unchanged hash-locked dependencies in `/tmp/arena55-b2-recovery-deps`; SQLite 3.40.1, SQLAlchemy 2.1.8, Pydantic 2.14.3, pytest 9.2.0. No package re-resolution or project configuration change.

| Command | Exit / actual result |
|---|---|
| `PYTHONPATH=backend /tmp/arena55-omission-venv/bin/python -m pytest backend/tests/p5/test_p5_run_gate.py::test_omission_capacity_api_produced_recovery_chains --tb=short` | 0, 7 passed (all parameter identities). |
| Same environment, `pytest backend/tests/p5/test_p5_run_gate.py backend/tests/p5/test_p5_state.py backend/tests/p5/test_p5_evidence_bridge.py backend/tests/p5/test_p5_run_foundation.py backend/tests/p5/test_p5_s2_b5_reset.py` | 0, 370 passed, 4 skipped. Includes full F1, state, F2, F0 fencing, B1/B2 witnesses and B5. |
| Same environment, `pytest backend/tests/p4 backend/tests/p5` | 0, 803 passed, 4 skipped. |
| Same environment, `pytest backend/tests/p3/test_windows_ocr_acceptance.py::test_handoff_test_count_matches_the_suite_it_describes` | 0, 1 passed; normal repository pytest options. |
| Same environment, `pytest` | 0, 1664 passed, 4 skipped; the four skips are the Python 3.12-native capability cases. |
| `/tmp/arena55-b2-recovery-deps/bin/ruff check backend/` and `ruff format --check backend/` | both 0; clean, 147 files already formatted. |
| `PYTHONPATH=backend /tmp/arena55-omission-venv/bin/python scripts/python/check_openapi.py` | 0; 17 paths / 18 operations / 43 schemas. |
| `/usr/bin/python scripts/python/scan_repository.py` | 0; PASS, 307 tracked files. |
| Disposable Alembic `upgrade head → downgrade 0007_p5_run_gate → upgrade head` | 0; fresh temporary SQLite DB. |

The focused, full P4/P5 and full-backend commands were run again after adding the stored gate identity/fingerprint assertions; the final results above are from the final test tree. Entry push run [47596471810](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47596471810) has backend job `145914514853` failure and frontend `145914514379` success; entry PR run [47596475116](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47596475116) has backend `145914524831` failure and frontend `145914524590` success. Central Engineering supplied independent raw-log review that both Python 3.12.16 backend jobs failed solely on the D-09 1668 handoff assertion; migration smoke, OpenAPI and scanner steps were skipped after that failure. Those entry runs are not final-head CI. Final exact-head hosted push and PR checks remain required, and will be reported in the PR rather than by a further documentation-only commit.

Disposition until final hosted CI and owner verification: `B2_OMISSION_ALIGNMENT=CANDIDATE_REVIEW_REQUIRED`; `B2_PROJECTION_REFUSAL=OPEN`; `B2_P3_REPRESENTABILITY=OPEN`; `P5=IN_REVIEW_NOT_ACCEPTED`. B1/B2 capacity/B5-core/F0 fencing remain ACCEPTED_MERGED. Schema integrity, B3/B4, migration 0009, C/D, runtime activation, issue #14 and existing P3/P4 limitations remain open. No merge, self-approval, new clinical authority or phase advancement. ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.

## 2026-12-06 — owner acceptance of B2 omission alignment, pending integration

The live owner decision [OWNER-ACCEPT-P5-S2-B2-OMISSION-ALIGNMENT](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/pull/55#issuecomment-7452380127) accepts the bounded omission-capacity implementation, R1 regression correction and D-09 reconciliation at tested HEAD `bbcbcfabe7039f5007f3115e2909cedcbcf771e4`, tree `9c488ab5e7b5454f220799d951f4073311f77e20`, pending independent review of this documentation continuation and owner-controlled integration. The acceptance was recorded in `PHASE_PROGRESS.md` before this append. `B2_OMISSION_ALIGNMENT=OWNER_ACCEPTED_PENDING_INTEGRATION`; P5 remains IN_REVIEW_NOT_ACCEPTED.

### Owner Windows evidence, attributed to owner and Central Engineering

The four owner-supplied evidence files named in the continuation request were not available in this session; the following is attributed to the owner acceptance and Central Engineering's independent inspection, **not independently opened or executed here**. Their reported execution used Windows 10.0.22621.0, PowerShell 5.1.22621.4249, Python 3.12.9, SQLite 3.45.3 and Node v24.15.0. The previously verified environment was reused after dependency/frontend equality checks; `pip check` found no broken requirements, the application import resolved from the exact checkout, and native sqlite3 autocommit was available. Initial and final HEAD/tree matched the tested revision and both clean-worktree checks passed. The owner's explicit Windows Node 24 qualification does not establish fresh Windows Node 22 execution or unrestricted Node compatibility.

Backend collection was 1668 in 1.54 seconds, P3 443 in 0.25 seconds. The dedicated actual API-produced `backend/tests/p5/test_p5_run_gate.py::test_omission_capacity_api_produced_recovery_chains` regression passed all seven identities 0, 9, 19, 20, 21, 28, 29 in 23.44 seconds; `OMISSION_REGRESSION_EXIT=0`. No separate owner execution of the prior incomplete scratch packet is claimed.

For the full Windows gate, Central Engineering reports mechanically counting the quiet backend pytest progress stream: 1668 markers, 1664 dots, 4 skips and 0 failures; the backend pytest gate passed. Quiet pytest did **not** print a final backend pass/skip count summary. The skips were at one-based positions 371, 372, 373 and 382 and were reported consistent with the existing Windows POSIX fake-OCR-engine decorators in `backend/tests/p3/test_p3_ocr_integration.py` lines 382, 425, 458 and 932; this is not a fresh per-node skip-reason report. No separate Windows D-09 invocation or separately timed full-backend pytest result is claimed; no global `PYTEST_ADDOPTS` override was used.

The reported quality gate was `PASS 12 / FAIL 0 / SKIPPED 1`, duration 990.2 seconds, `test_all` PASS, `QUALITY_GATE_EXIT=0`, `B2_OMISSION_WINDOWS_VERIFICATION=PASS`. Included: wrapper self-test 14 checks; shutdown identity self-test 38 checks; Ruff lint PASS and format 152 files; Alembic upgrade/downgrade/upgrade PASS at head 0008; OpenAPI PASS (17 paths / 18 operations / 43 schemas); frontend typecheck and lint PASS, 13 tests passed, production build PASS; scanner PASS (307 tracked files). Optional Playwright was not requested and skipped. The PowerShell NativeCommandError wrapper around Alembic INFO output was not a migration failure; all stages succeeded.

### Hosted evidence on the tested revision

Central Engineering reports independently inspecting both raw backend logs and mandatory job steps: push [47599148236](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47599148236), backend `145923096279`, APP_GIT_SHA `bbcbcfabe7039f5007f3115e2909cedcbcf771e4`, frontend `145923096553`; PR [47599152373](https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent/actions/runs/47599152373), backend `145923108778`, test-merge APP_GIT_SHA `5a94f2825743f451877d785937fd3f29d5039501`, frontend `145923108962`. Python 3.12.16 backend and Node 22 frontend succeeded in both; migration smoke, OpenAPI and scanner ran successfully. In this session GitHub job metadata was checked and reported both jobs successful; raw logs were not independently inspected here. No individual hosted test totals are inferred from quiet logs. Exact-head hosted CI for this documentation continuation is required separately.

### Bounded technical acceptance and remaining obligations

Accepted scope comprises genuine P3 API-produced omission reachability at 20, 21 and 28; F1 stored-manifest and both S0 omission capacities aligned to 28; F0/P4 production behavior and other selected-document, observation, issue and blocking-fact limits preserved; first genuine F1 decisions for previously refused valid 21/28 manifests; <=20 receipt/replay semantics; exact F1/F2 historical VI-002 identity/fingerprint agreement and unchanged historical P3 issue ledger; lossless S0 manifest and relevant reference round trips; excessive-depth, 29-omission and deliberately invalid 29-row storage-drift refusals; R1 production-constant restoration and strengthened persistence evidence; all prior test identities preserved; and D-09 1668 / 443 pairing. This does not claim every authority or lineage control was repeated against a 28-omission manifest.

The owner retains the existing workflow, state-schema, gate and bridge versions for this bounded pre-runtime expansion. Older state readers reject omission lists above 20. No runtime checkpoint compatibility, migration, silent conversion or activation is established. General trusted producer projection refusal; P3 verification-issue scope, capacity and authoritative provenance; schema integrity; B3/B4 persistence, leases and tool auditing; migration 0009; C/D checkpoint integrity and graph orchestration; later P5/runtime activation; issue #14; P3 `GOLD-EX-11=FAIL / NOT PROVEN`; and deferred P4 obligations remain open.

Disposition: `P5_S2_B1=ACCEPTED_MERGED`; `P5_S2_B2_CAPACITY=ACCEPTED_MERGED`; `P5_S2_B5_CORE=ACCEPTED_MERGED`; `F0_PREVENTIVE_FENCING=ACCEPTED_MERGED`; `B2_OMISSION_ALIGNMENT=OWNER_ACCEPTED_PENDING_INTEGRATION`; `B2_PROJECTION_REFUSAL=OPEN`; `B2_P3_REPRESENTABILITY=OPEN`; `P5=IN_REVIEW_NOT_ACCEPTED`. No agent-controlled merge, self-approval, executable change, runtime activation or phase advancement. ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.

### Documentation-continuation verification executed in this session

The sandbox was reprovisioned with HEAD at accepted main and the candidate's eight changed files present as unstaged work. Recovery was non-destructive: after fetching complete history and the assigned remote branch, `git diff bbcbcfabe7039f5007f3115e2909cedcbcf771e4 --` returned 0, the index had no staged changes, and no untracked files were present. Only after establishing the local contents exactly matched the required remote tree, `git read-tree bbcbcfabe7039f5007f3115e2909cedcbcf771e4` and a compare-and-swap `git update-ref` restored the existing assigned branch pointer and index without changing working files. Entry then had clean status, exact required HEAD/tree, complete history and accepted-main ancestry.

The previous temporary environment had disappeared. Restored external supplementary CPython 3.11.2 dependencies with `python -m pip install --no-deps --require-hashes --only-binary=:all: --index-url https://pypi.org/simple --target /tmp/arena55-final-deps -r requirements/requirements-dev.lock` (exit 0) and created `/tmp/arena55-final-venv` using external `uv`, with a `.pth` referencing that target. SQLite 3.40.1, SQLAlchemy 2.1.8, Pydantic 2.14.3, pytest 9.2.0. This is supplementary only, not supported Python 3.12 evidence.

* `PYTHONPATH=backend /tmp/arena55-final-venv/bin/python -m pytest --collect-only -o addopts='' -q` on the required entry archive and this continuation → both exit 0, 1668 ordered-identical node IDs; P2 284 / P3 443 / P4 379 / P5 428 / other 134. The override only displayed node IDs, not D-09 execution.
* Same environment, targeted normal-configuration D-09 plus six handoff/authorization documentation guards and `backend/tests/test_safety_guards.py` → exit 0, **16 passed**.
* `/tmp/arena55-final-deps/bin/ruff check backend/` and `ruff format --check backend/` → exit 0; 147 files already formatted. `/usr/bin/python scripts/python/scan_repository.py` → exit 0, 307 tracked files. `git diff --check` → exit 0.
* Recursive comparison to the tested entry revision, excluding exactly the two authorized append-only documents, returned 0. Both documents preserved the complete entry byte prefix. No full local backend regression was repeated for a documentation-only continuation; owner Windows results remain attributed as stated above. Final published CI identities will be recorded on PR #55, not by an additional documentation-only commit.
