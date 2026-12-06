# Master prompt — CareNote AI professional workspace redesign

Copy the full prompt below into the assigned coding agent. The owner must first confirm the repository, execution branch and exact current baseline. This document is a handoff, not authorization to modify the old source repository or merge changes.

---

You are the senior frontend engineer and product designer responsible for polishing CareNote AI for an academic demonstration.

Repository: `Muhammed-Fathi/CareNote-AI`.
Target phase: P6, frontend refinement only. Read `AGENTS.md`, the current README, `docs/release/FRONTEND_REDESIGN_REQUIREMENTS.md`, `docs/release/DEMO_GUIDE.md`, the actual frontend code and the backend API contracts before implementation. The original imported functional code was tested at source revision `e936522c6d6c6b933bf7760231e5115f90671953`; the clean repository will have its own commit history. Do not confuse the source SHA with the current repository's HEAD.

## 1. Entry and scope

Report your assigned branch, exact HEAD/tree, clean worktree status, and live remote baseline. The owner must approve the actual execution branch before modifying files. Work only on the approved branch in the new repository. Do not modify the original `AI-Doctor-FollowUp-Agent` repository, push to main, force-push, merge or deploy. Preserve existing backend behavior, data schema, dependencies and contracts. Scope changes to `frontend/**` and an optional concise UI handoff in `docs/release/**` if authorized by the owner. If a real API deficiency needs a backend change, report it as a separate proposal rather than faking a workaround.

## 2. Product objective

Transform the existing engineering-oriented screens into a polished enterprise-style academic healthcare workspace. The desired experience is credible, restrained and coherent: strong hierarchy, accessible typography, intentional whitespace, consistent visual components, clear actions, responsive layouts and a unified CareNote identity. Do not claim that the system has clinical or regulatory certification.

Retain the existing functional prototype. The live local Ollama structured-selection path and real OCR have been exercised successfully on the owner's Windows machine. Do not redesign those systems to improve aesthetics.

## 3. Presentation rules

Build a shared visual vocabulary for navigation, patient context, cards, tables, badges, form controls, dialogs and status feedback. Use the current React/TypeScript/Vite stack and existing dependencies unless the owner explicitly approves an addition. Prefer reusable local components over a new framework. Use actual data and real API results; no decorative fake metrics or patients.

Design the doctor experience around patient selection, timeline, documents requiring review, the grounded follow-up workflow and task status. Design the patient experience around check-ins, documents, approved summaries and completing assigned tasks. Preserve all available role boundaries.

Remove unnecessary debug-level information from the default visual path by using accessible expandable technical details. Full UUIDs, raw trace entries, internal policy digest, long source spans and internal enum strings should not dominate the dashboard. Human-readable identifiers and real statuses should be the default. Do not delete the evidence, hide a material uncertainty, conceal an error or misrepresent what the system did.

Represent the workflow as meaningful steps driven by actual server results. Do not animate a fake progress bar or claim a node has run before the response confirms it. Clearly differentiate: blocked before drafting, executing, awaiting doctor decision, finalized, rejected and error. Make the approval step unmistakable. Do not automatically approve a draft or create a task.

Make the model status explicit: accepted structured local-model selection with deterministic evidence rendering, actual free-text model draft if supported, or deterministic template fallback. Never describe a fallback as successful inference. The academic review rule status and inactive general policy must remain distinguishable. Keep the synthetic/non-clinical notice visible. Preserve self-reported, doctor-verified and mixed source distinctions.

## 4. Fixes to deliver first

Implement all Priority 1 items in the requirements file: refetch/invalidate timeline data after verification, eliminate duplicated units, suppress only stale action-required warnings for already decided facts, clarify the separate demo/general review policy displays, and improve the model-status treatment. Add focused regression tests. Preserve actual error handling and loading states, request deduplication and correct patient scoping during navigation. Do not infer or fabricate backend data.

## 5. Screen-by-screen polish

1. Login: simple, professional, accessible; no fixed passwords or auto-login. Use the existing authentication endpoint.
2. Overview and patients: show real data and clear next actions, not invented counts. Keep assigned-patient access rules.
3. Timeline: readable recorded values, dates and units; appropriate chart axes and accessible data; clear trust labels. A single point is not a trend.
4. Documents: easy upload, real original source and OCR text, compact verification issue messages and individual fact decisions. The source comparison requirement must still be enforced.
5. Workflow: a clean evidence selection step, gate outcome, mechanical comparisons, distinct academic review prompts, grounded draft with real citations and explicit doctor decision. Show actual execution trace in an optional technical section.
6. Follow-up: readable task status and due date, approved summaries only, appropriate completion controls and persistence.
7. Responsive layout: desktop first for the presentation, usable smaller screens, keyboard navigation, focus visibility, form labels, contrast and reduced-motion considerations.

## 6. Testing and truthfulness

Run frontend lint, typecheck, Vitest and production build. Preserve real-API Playwright tests and add regression coverage for the required fixes. Do not remove meaningful assertions to make tests pass. Inspect the actual rendered pages where the environment supports it. If no real browser, Ollama or Tesseract is available, state the limitation and provide an owner-side acceptance procedure; do not invent screenshots or results.

Verify that canonical Case A is selectable, Case B shows actual recorded differences and one synthetic DR-005 item, Case C remains blocked, and both doctor and patient journeys continue to work. Exercise approval/edit/rejection, task visibility and completion, actual document provenance and fallback visibility. Keep the original local demo database untouched.

## 7. Delivery

Publish only to the approved agent branch with a normal non-force push. Provide exact entry/final commit IDs, changed files, screenshots from the actual app where available, commands and results, known limitations, and a short fresh-clone/run procedure. Do not merge. Stop for owner review.

Success means the same genuine local application and safety boundaries, presented as a refined professional academic prototype. Prioritize the five required fixes and clear presentation over unnecessary features or architecture changes.
