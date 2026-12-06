# CareNote AI — Academic demonstration guide

> EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE

## Before the presentation

Use the setup and start instructions in the root README. Verify the health endpoint and sign in using the local password chosen at setup. If the original development copy is running, stop its own processes normally before launching this clean release. Do not reset a working demo database just to restart. Take a local backup before making changes to a prepared presentation database.

The fixed scenario evaluation clock is 2026-11-14T12:00:00Z. The calendar in the UI may show today's date; new measurements dated after the scenario clock may be displayed in the timeline but are not necessarily eligible for that run. Explain this distinction rather than pretending the workflow operates on a live clinical clock.

## Case A — Sara: routine follow-up

1. Sign in as `demo_doctor`.
2. Select Sara and inspect the historical measurements and the verified text PDF `report_a_clean.pdf`.
3. Open Agent workflow. Select the verified report and the server-suggested current observations.
4. Execute one run. Inspect comparison evidence and grounded draft. A deterministic fallback, if selected, is a legitimate but distinct outcome.
5. Approve only after reviewing the synthetic data, optionally creating an in-app follow-up task.
6. Sign in as `demo_patient_a`, read the approved summary and complete the task.

The hemoglobin document value is verified but not mapped onto an unrelated observation. This demonstrates the closed mapping boundary.

## Case B — Omar: a recorded change requiring review

Select `report_b_glucose.pdf` and the four suggested observations. Expected recorded comparisons in the canonical seeded scenario:

| Measurement | Baseline | Current | Signed difference | Source basis |
| --- | ---: | ---: | ---: | --- |
| Systolic BP | 146 mmHg | 158 mmHg | +12 mmHg | Self-reported |
| Diastolic BP | 92 mmHg | 96 mmHg | +4 mmHg | Self-reported |
| Heart rate | 80 bpm | 84 bpm | +4 bpm | Self-reported |
| Glucose | 98 mg/dL | 104 mg/dL | +6 mg/dL | Mixed |

The separate synthetic review policy returns DR-005 for the recorded systolic difference. This is an arbitrary academic demonstration parameter, not a clinical threshold or risk classification. The general runtime review policy remains unapproved and inactive.

The live-model acceptance condition is a real completed inference yielding `provider=ollama`, `model=qwen2.5:3b-instruct`, `execution_status=model_ok` and the structured-selection banner. Confirm that the claims retain actual evidence and the workflow waits for the doctor. Approve or edit and approve, then verify the task and approved summary from `demo_patient_b`. Complete the task and refresh to verify persistence.

## Case C — Nour: unverified source blocked

Open `report_c_ambiguous.pdf` in document review. Show the pending facts, ambiguous date, unreadable value and missing unit. In Agent workflow, show that this document cannot be selected as verified evidence. Keep the canonical Case C unverified so the refusal demonstration remains reproducible. Do not repair uncertainty by guessing values.

## Real image OCR demonstration

Generate a synthetic high-clarity sample outside the repository:

```powershell
@'
from pathlib import Path
from scripts.python.generate_p3_fixtures import build_legible_scan_image
out = Path.home() / "CareNote-OCR-Test"
out.mkdir(exist_ok=True)
path = out / "report_a_glucose_scan.png"
path.write_bytes(build_legible_scan_image("report_a_glucose.txt"))
print(path)
'@ | .\.venv\Scripts\python.exe -
```

Upload the sample as `demo_patient_a`. As the doctor, open the actual original image and compare each extracted field before recording verification. The clean sample contains the date 2026-11-02, Fasting glucose, value 104, unit mg/dL and printed reference text 70 - 99 mg/dL. Confirm only the actual original; if anything differs, stop and investigate. Use Confirmed value for textual fields and the measurement value; use Confirmed unit for the unit and measurement. Leave correction fields empty when verifying unchanged values. Tick the source comparison checkbox only after actually inspecting the original. Add a factual verification reason. Once fully verified, the supported measurement should appear as doctor-verified in the timeline; refresh if necessary. Avoid repeated upload or modifying the canonical Case C.

The reference range is printed document content, not a risk assessment. Success on this image does not establish general OCR accuracy.

## What to show the audience

Lead with the doctor and patient user journeys, verified sources, measured differences, grounded draft and approval boundary. Show technical details only when asked. The AI organizes trusted evidence, not clinical decisions. Never describe the separate synthetic review policy as medical guidance. The product-style UI does not change the academic-only scope.
