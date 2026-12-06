# Functional V1 — Windows demonstration guide

**ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.** No real patient data, diagnosis, medical advice, risk assessment or external messaging. This is a local demonstration, not acceptance of the general runtime policy or later project phases.

## 1. Fresh isolated clone

Install Git, Python **3.12**, Node.js **22** (22.12+), and ensure the existing Ollama installation is running. In PowerShell, in a directory where `AI-Doctor-FollowUp-V1` does not already exist:

```powershell
git clone --branch arena/014310d1-ai-doctor-followup-agent --single-branch https://github.com/Muhammed-Fathi/AI-Doctor-FollowUp-Agent.git AI-Doctor-FollowUp-V1
cd AI-Doctor-FollowUp-V1
git rev-parse HEAD
py -3.12 --version
node --version
ollama list
```

Confirm the checked-out HEAD against the final PR #57 delivery comment. `ollama list` should include the owner's existing `llama3.1:8b`; no model download is required. Start Ollama using the installed Windows app if it is not already running. This separate clone keeps its synthetic runtime databases separate from existing installations; none of the commands below deletes a database.

## 2. Install, configure and initialize

Run from the clone root in PowerShell. Choose a local throwaway demo password interactively and use it only for this demonstration; do not commit or share it. These environment settings apply to this PowerShell session and the backend launched from it.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --no-deps -r requirements\requirements-dev.lock
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
$env:PYTHONPATH = 'backend'
$env:APP_ENV = 'local'
$env:DEMO_MODE = 'true'
$env:DEMO_WORKFLOW_ENABLED = 'true'
$env:OLLAMA_MODEL = 'llama3.1:8b'
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:OLLAMA_TIMEOUT_SECONDS = '180'
$env:LLM_FALLBACK_ENABLED = 'true'
$secure = Read-Host 'Choose local synthetic demo password' -AsSecureString
$env:DEMO_SEED_PASSWORD = [System.Net.NetworkCredential]::new('', $secure).Password
.\.venv\Scripts\python.exe -m alembic -c backend\migrations\alembic.ini upgrade head
.\.venv\Scripts\python.exe -m app.services.seed
.\.venv\Scripts\python.exe scripts\python\setup_demo_workflow.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

`OLLAMA_TIMEOUT_SECONDS` defaults to 45 and accepts **1–180 seconds per attempt** (`backend/app/core/config.py`). We suggest 180 for the reported 4.12 tokens/s: the project can request up to 800 tokens, which could take about 194 seconds at that rate before prompt overhead. Thus even the maximum may time out; actual project inference with `llama3.1:8b` still needs owner-machine verification. Retries/repair can extend the wait beyond one timeout. If the model is unavailable, times out or fails validation, the enabled fallback is explicitly labelled; it is not model inference. To use fallback intentionally, leave `OLLAMA_MODEL` unset in the backend session.

In a **second** PowerShell window, from the clone root:

```powershell
cd frontend
npm ci --no-audit --no-fund
npm run dev
```

Open the local Vite URL shown (normally `http://localhost:5173`). `/api` is proxied to the loopback backend. Vite binds all interfaces for preview compatibility; use only on a trusted network. Keep both windows open; stop each with Ctrl+C.

## 3. Demonstration

All accounts share the password you chose above: `demo_doctor`, `demo_patient_a`, `demo_patient_b`, `demo_patient_c`. `demo_doctor_unassigned` is available to demonstrate scope denial; `demo_admin` is the demo administrator, not a clinician view.

1. Sign in as `demo_doctor`. Choose a patient under **Patients**. Under **Documents**, inspect scoped reports and their verification; under **Agent workflow**, select the verified report and the server-suggested observations. Create a run.
2. **A — stable:** `DEMO-A-001`, `report_a_clean.pdf`: the separate demo review executes with zero prompts. Inspect comparison, trace, cited draft and actual provider. Approve to create an in-app task.
3. **B — changed:** `DEMO-B-001`, `report_b_glucose.pdf`: the separate demo review shows one `DR-005`, 12 mmHg, self-reported. Inspect evidence and edit/approve or reject. These arbitrary demo parameters are not medical thresholds.
4. **C — unverified:** `DEMO-C-001`: readiness blocks selection; no run, review, draft or task is fabricated. A doctor may inspect the extraction and verification issues.
5. Sign out, sign in as the corresponding patient, open **Follow-up tasks**, inspect the approved summary and complete an open task. A browser reload requires sign-in again; saved approved summaries/tasks remain on the backend.

## 4. Verification and troubleshooting

Check `http://127.0.0.1:8000/health`, the backend terminal and the UI's actual provider, fallback banner and review execution status. Model availability or a successful simple Ollama request does not prove this project's grounded inference succeeded. If startup fails, check Python/Node versions, ports 8000/5173, the three demo-enablement environment variables and the chosen seed password. Setup is idempotent for its synthetic fixtures. Existing workflow history can block demo reset; use another fresh clone rather than deleting data. No real credentials or records belong in the clone.

The approved synthetic review is a **separate read-only demo evaluation**: legacy general `policy_status=unapproved` and `rules_executed=false` remain truthful. DR-006 denies evaluation; no standalone review-item records are written. One backend worker only; checkpoints are in memory and recovery is bounded. Backend authorization and the server's `allowed_actions` remain authoritative. Optional frontend checks: `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`. `npm run test:e2e` needs Playwright Chromium; with `DEMO_E2E_PASSWORD` it writes real demo runs/tasks, so use only a disposable synthetic database.
