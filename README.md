# CareNote AI

**Evidence-grounded patient follow-up, with a doctor in control.**

CareNote AI is a local academic prototype that brings patient-reported measurements, laboratory documents, evidence-based comparisons, local AI-assisted drafting and clinician-reviewed follow-up tasks into one workspace.

> **EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE**
> Use only the fictional accounts and synthetic records supplied with the project. The application does not diagnose, prescribe, assess clinical risk, or send messages to real patients. The doctor must explicitly approve a draft before a final summary or follow-up task is created.

## What it does

| Patient workspace | Doctor workspace |
| --- | --- |
| Sign in to a scoped account | Access assigned synthetic patients |
| Record check-ins and view history | Inspect chronological measurements and source labels |
| Upload PDF, PNG or JPEG reports | Compare extracted facts with original documents; verify, correct or reject |
| Read approved follow-up summaries | Run evidence-gated comparisons and academic review prompts |
| Complete in-app follow-up tasks | Review, edit, approve or reject a grounded draft and create a task |

Text PDFs use a text-first extraction path; scanned reports and images can use local Tesseract OCR. Only supported, fully verified measurements are promoted into the observation history. Unverified or ambiguous documents cannot be selected as verified workflow evidence.

## Architecture

```mermaid
flowchart LR
    P[Patient workspace] --> UI[React and TypeScript]
    D[Doctor workspace] --> UI
    UI -->|Relative API requests| API[FastAPI]
    API --> APP[(SQLite application DB)]
    API --> DOC[PDF and OCR extraction]
    DOC -->|Human verification| APP
    API --> G[LangGraph workflow]
    G -->|Loopback JSON| O[Ollama / Qwen]
    G -->|Validated evidence rendering| G
    G -->|Doctor decision| DEMO[(SQLite workflow DB)]
    DEMO --> API
```

The application database stores accounts, patients, observations, documents and verification records. A separate local workflow database stores demo run snapshots, approval decisions, tasks and in-app notifications. The frontend uses the Vite proxy to reach the loopback API. No external model API or messaging service is needed.

```mermaid
flowchart TD
    A[Intake validation] --> B{Verified evidence?}
    B -->|No| X[Stop: doctor verification required]
    B -->|Yes| C[Mechanical measurement comparisons]
    C --> R[Separate synthetic review rules]
    R --> L[Local model-assisted drafting]
    L --> V[Deterministic grounding and content validation]
    V -->|Model unavailable or invalid| F[Honest deterministic template fallback]
    V -->|Accepted| H[Doctor approval boundary]
    F --> H
    H -->|Approve or edit and approve| T[Final summary and optional follow-up task]
    H -->|Reject| N[No approved summary or task]
```

### How local AI is used

The main demo workflow asks the local model to select and organize a bounded set of evidence-backed claim candidates using structured JSON. The backend supplies the exact numbers, dates, units, trust labels and source references, then validates the rendered claims. This is **model-assisted structured drafting**, not unrestricted medical text generation. If the model cannot produce an acceptable response, the application identifies the deterministic fallback explicitly. Neither path bypasses the doctor decision.

## Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, TypeScript, Vite |
| API and validation | Python 3.12, FastAPI, Pydantic |
| Persistence | SQLite, SQLAlchemy, Alembic |
| Document processing | pypdf, pypdfium2, Pillow, pytesseract, Tesseract |
| Workflow | LangGraph |
| Local model | Ollama, Qwen 2.5 3B Instruct (recommended demo model) |
| Quality checks | pytest, Ruff, ESLint, TypeScript, Vitest, Playwright, GitHub Actions |

Exact library versions and hashes are in `pyproject.toml`, `requirements/requirements.lock`, `requirements/requirements-dev.lock` and `frontend/package-lock.json`.

## Quick start — Windows

The primary supported setup is Windows with PowerShell. The steps below use a new clone and its own local database. Do not copy another person's runtime directory or password.

### 1. Install prerequisites

- [Git](https://git-scm.com/downloads)
- [Python 3.12](https://www.python.org/downloads/) with the Windows Python launcher (`py`)
- [Node.js 22](https://nodejs.org/) (22.12 or newer within the 22.x line is recommended)
- [Ollama](https://ollama.com/download) for local model assistance
- Tesseract OCR with English (`eng`) language data, for scanned documents and image uploads. See the [Tesseract installation guide](https://tesseract-ocr.github.io/tessdoc/Installation.html).

Verify the tools in PowerShell:

```powershell
git --version
py -3.12 --version
node --version
npm.cmd --version
ollama list
```

Start the Ollama application if it is not running. Download the model once:

```powershell
ollama pull qwen2.5:3b-instruct
```

The model is stored by Ollama, not in this repository. A machine without Ollama can still use the deterministic template path. OCR requires a working Tesseract executable; text PDF extraction does not.

### 2. Clone the repository

```powershell
git clone https://github.com/Muhammed-Fathi/CareNote-AI.git
cd CareNote-AI
```

For a private repository, sign in to GitHub and obtain collaborator access first. Use a fresh PowerShell window to avoid inherited settings from another copy of CareNote.

### 3. Set up the application and synthetic cases

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

The convenience script uses the existing installation script to create a Python virtual environment, install hash-locked dependencies and install frontend packages from the npm lockfile. It configures local demo settings on the first run, applies Alembic migrations and prompts for a new **local-only demo account password (8–200 characters)**. Choose a throwaway password, not your real account password. Remember it for login. No password is committed or saved in the example configuration.

The script seeds the fictional accounts and prepares Cases A, B and C through the actual document and verification services. It does not reset existing data. On a repeat setup, use the original local demo password; creating new seed rows does not change existing account credentials.

### 4. Start CareNote

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

Open [CareNote](http://127.0.0.1:5173). The script uses the existing process-management helpers, starts both services on loopback, and records the processes it owns. If an older copy is running on ports 8000 or 5173, stop that copy normally before starting this one; do not kill unrelated processes.

Useful local links:

| Service | URL |
| --- | --- |
| CareNote UI | http://127.0.0.1:5173 |
| API health | http://127.0.0.1:8000/health |
| FastAPI docs | http://127.0.0.1:8000/docs |

`/health` reports the database, local model service and OCR availability. A reachable model is not proof that a draft was accepted; inspect an actual workflow run for `model_ok` and the structured selection banner.

### 5. Sign in

All accounts are fictional. Use the password you entered during setup.

| Username | Role |
| --- | --- |
| `demo_doctor` | Doctor assigned to the three demo patients |
| `demo_patient_a` | Sara |
| `demo_patient_b` | Omar |
| `demo_patient_c` | Nour |
| `demo_doctor_unassigned` | Scope/authorization test account |
| `demo_admin` | Demo administration (not required for the normal demonstration) |

### Stop and restart

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\stop.ps1
```

Run `start.ps1` again to restart. Do not rerun seed or reset the database merely to restart the application. Runtime files remain local and ignored by Git.

## Configuration

The setup script creates `.env` from `.env.example` if needed. Subsequent runs preserve existing configuration. Adjust these non-secret local settings when necessary, then restart the application:

```dotenv
APP_ENV=local
DEMO_MODE=true
DEMO_WORKFLOW_ENABLED=true
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:3b-instruct
OLLAMA_TIMEOUT_SECONDS=120
OLLAMA_CPU_ONLY=true
LLM_FALLBACK_ENABLED=true
OCR_LANGUAGE=eng
```

The CPU-only option was used in the successful local acceptance run on a constrained Windows laptop. On another machine you can set it to `false` to let Ollama choose hardware acceleration. `OLLAMA_NUM_GPU` is an optional explicit layer-count override; leave it unset unless needed. Leave `DEMO_SEED_PASSWORD` empty in the file; setup prompts for it locally.

If Tesseract is installed in a nonstandard location, add its executable path to `.env`, for example:

```dotenv
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
```

Use your actual installation path. The wrapper detects the normal Windows location or a Tesseract executable on PATH when first creating `.env`. The application is local-only and uses the repository's `data/runtime/` folder by default. Do not point it at an existing real-world database or upload directory.

## Demonstration and troubleshooting

See [Demo guide](docs/release/DEMO_GUIDE.md) for the three scenarios, original-source verification and the full doctor-to-patient loop. See [Frontend redesign requirements](docs/release/FRONTEND_REDESIGN_REQUIREMENTS.md) and the [AI agent master prompt](docs/release/ENTERPRISE_UI_MASTER_PROMPT.md) for the next UI-only refinement.

| Problem | What to check |
| --- | --- |
| Invalid login | Exact username and the original local seed password; do not reseed to change existing passwords. |
| Workflow unavailable | `APP_ENV=local`, `DEMO_MODE=true`, `DEMO_WORKFLOW_ENABLED=true`; restart after editing `.env`. |
| Ollama unavailable | Run `ollama list`, start Ollama, check the selected model and loopback endpoint. Fallback must be labeled honestly. |
| Model timeout | Use the 3B model, optional CPU-only mode, and a bounded timeout; avoid simultaneous runs. |
| OCR not configured | Verify the executable path and `eng` language data (`tesseract --list-langs` or the full executable path). |
| Port occupied | Stop the older app normally or use its own stop script. Do not launch two copies on the same ports. |
| A verified measurement is not visible | Refresh the timeline. The baseline has a known stale-view issue after document verification. |
| npm script policy error | Use `npm.cmd` in PowerShell. |

## Tests and development

Use the supported Python version and the locked dependencies. Keep the real model test separate from mocked transport and offline tests. The existing CI checks lint, formatting, backend tests, migration smoke tests, the default OpenAPI contract, repository hygiene, frontend typechecking, Vitest and the build.

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests
.\.venv\Scripts\python.exe scripts/python/scan_repository.py
cd frontend
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
```

Run automated tests in a fresh shell without demo-specific environment overrides; the test configuration manages its own isolated databases and default API surface. Some platform-dependent tests may be skipped. Report actual outcomes, not collection counts as pass counts.

For browser end-to-end tests, consult `frontend/README.md` for the existing Playwright harness and browser prerequisites. Do not use the browser tests against the owner's active demonstration database.

## Project structure

```text
CareNote-AI/
  backend/              FastAPI app, migrations and backend tests
  frontend/             React application, tests and lockfile
  data/synthetic/       Fictional input fixtures and source reports
  docs/                 Contracts, safety, historical engineering records
    release/            Demonstration guide and UI redesign handoff
  requirements/         Hash-locked Python dependencies
  scripts/python/       Seed-case preparation and verification utilities
  scripts/powershell/   Existing setup, start, stop and testing helpers
  .github/workflows/    CI workflow
  .env.example          Local configuration template (no credentials)
  setup.ps1             First-run convenience entry point
  start.ps1             Local application launcher
  stop.ps1              Local application shutdown
```

Historical phase reports and technical contracts are retained because application tests and future maintainers may depend on them. They describe the source project's development history, not the current release status. `data/runtime/`, `.venv/`, `node_modules/`, `.env`, uploaded runtime files and model weights must never be committed.

## Verification status and limitations

The imported source is the functional candidate `e936522c6d6c6b933bf7760231e5115f90671953` from the original `AI-Doctor-FollowUp-Agent` repository. That revision passed the reported supported Python 3.12 and Node 22 CI jobs. The owner exercised real Qwen structured drafting on Windows in Case B (`ollama`, `model_ok`), approved the resulting summary and completed its follow-up task through the patient workspace. A clean synthetic glucose image was also extracted using real Tesseract, verified fact by fact and mapped into a doctor-verified observation. These are bounded demonstration results, not generalized clinical or OCR accuracy claims. The clean-repository installation and final UI refinement still require their own acceptance checks.

The demo runs locally, with single-process sequential workflow execution and a fixed scenario evaluation clock. The academic review rules are separate from the unapproved general rule policy. Source checks and verification deliberately refuse uncertain inputs. Only a closed set of measurement names and units is mapped; a document supports at most one measurement tuple. OCR can misread characters. Model-assisted drafts can fail and fall back. Tasks are in-app only and do not send external messages. No real patient records should be used.

---

**CareNote AI — an academic patient follow-up prototype.**
