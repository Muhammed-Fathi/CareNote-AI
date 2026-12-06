# CareNote AI — Enterprise-style UI refinement backlog

Status: proposed follow-up, not implemented at release preparation time.
Scope: presentation and usability in the academic local prototype; no clinical capability expansion.

## Goal

Move the current engineering-facing interface toward a polished, coherent healthcare-inspired workspace. The default user journey should be easy to demonstrate without long UUIDs, raw debug strings or internal implementation vocabulary. Preserve actual source evidence, decision controls, meaningful blockers and honest system status. Technical information may be progressively disclosed, not removed or falsified.

## Priority 0 — preserve working behavior

- Keep real FastAPI requests, relative URLs and the Vite proxy. No mock patient records, fabricated chart points, fake progress, simulated model replies or invented review results.
- Preserve doctor/patient scope, authorization errors, session handling, original-file access and explicit fact verification.
- Keep academic/synthetic-only notice visible and readable; no clinical use claims.
- The local model organizes evidence-backed candidates. Label structured drafting accordingly; retain distinct statuses for actual model assistance and fallback. Do not show a success state merely because health is OK.
- Preserve the approval boundary, approve/edit/reject controls, task creation opt-in and persisted task completion.
- Case C remains visibly blocked until its real verification requirements are satisfied. Do not offer a shortcut around the gate.
- Retain actual evidence and trust labels. Never relabel self-reported data as doctor-verified or omit a material uncertainty.

## Priority 1 — known functional presentation issues

| Issue observed on Windows | Required fix | Acceptance |
| --- | --- | --- |
| Timeline did not display a just-mapped OCR result until full page refresh | Invalidate or refetch patient timeline, observation series, patient counts and workflow readiness after successful verification, and on relevant navigation | New verified measurement appears without browser reload; old patient data cannot leak during patient changes |
| Duplicate unit such as `mg/dL mg/dL` in fact displays | Render one unit for a unit-only fact; retain measurement value and unit for numeric facts | All report and workflow fact renderers show correct labels |
| Source confirmation warning still appears on already verified facts | Show action-required warning only when a decision remains pending; show verified state separately | Existing verified facts stay read-only and clear; pending OCR fields still require real source confirmation |
| Internal review policy text may be mistaken for demo review status | Present distinct user-friendly headings for the actual synthetic review and the general policy limitation; retain both in technical details | DR-005 execution in Case B and unapproved general rules are both described accurately |
| Structured-model banner is visually similar to a warning | Use a clear informational treatment for accepted structured drafting, a different explicit fallback or failure treatment | Provider, execution outcome and actual drafting method remain accurate |

Use stable request-state management. A stale response must not overwrite another patient's newer result. Preserve existing error handling and disable duplicate mutations while a request is in flight.

## Priority 2 — presentation redesign

| Area | Direction |
| --- | --- |
| Design system | Light neutral background, restrained teal accent, clear typography, accessible contrast, shared spacing, consistent cards and inputs |
| Navigation | Distinct doctor/patient workspaces, clear current patient, simple route hierarchy and responsive sidebar |
| Doctor overview | Assigned patient list, recent observations, documents requiring review and follow-up tasks, derived from real API data only |
| Patient overview | Check-in, documents and approved follow-up tasks; plain-language trust and document status |
| Timeline | Readable axes or accessible data table, dates, units, point values and provenance; avoid treating a single point as a trend |
| Document review | Original source access, extracted value, source details, verification state and pending controls in clear groups |
| Agent workflow | A concise staged process view driven by actual execution trace, evidence gate and real status; raw trace available in an expandable panel |
| Grounded draft | Readable measurement comparisons, actual citations or source references, visible model-assisted/fallback label, approval controls separated from output |
| Follow-up tasks | Clear pending/completed state and due dates; only approved summaries; correct loading/empty/error states |

## Progressive disclosure

Default screens should show human-readable patient aliases, document filenames where available, relevant facts, actual dates/units, trust levels, verification status, review items and workflow outcomes. Move full UUIDs, character spans, internal node names, policy digests, raw enum values and request identifiers to optional technical details. Keep actual source provenance reachable from each relevant claim. Translate error codes into helpful messages without suppressing the underlying error or its consequence.

## Non-goals

No diagnosis, prescriptions, clinical risk scoring, autonomous approval, real-patient data, external notifications, cloud model API, new medical thresholds, or claims of clinical or regulatory validation. No backend redesign or schema change for UI styling. No invented hospital statistics or AI confidence percentages. No hiding a fallback, blocked document, missing evidence or unapproved policy as if it succeeded.

## Required acceptance

- Run the existing frontend lint, typecheck, Vitest and build commands.
- Preserve the existing real-API Playwright scenarios; update locators to semantic controls when necessary, not to remove assertions.
- Add focused regression tests for the five Priority 1 items.
- Verify A/B/C, role separation, check-in, PDF/image review, approved draft/task flow, fallback, rejected approval and refreshed task persistence.
- Exercise the live local model and Tesseract on the owner's machine; mocked transport is not live inference.
- Report actual test results and screenshots from the real application, plus remaining limits.
