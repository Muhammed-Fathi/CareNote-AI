"""Real-service synthetic demo setup for Cases A, B and C (no mocks).

Every artifact is produced through the accepted services:
* Real PDF bytes from ``scripts/python/generate_p3_fixtures.build_report_pdf``.
* Patient-self ``accept_upload`` + ``run_extraction`` (P3).
* Doctor ``read_file`` access audit + append-only ``record_decision`` (Cases A/B).
* Patient-self ``create_check_in`` for Case A's November follow-up (P2).
* Case C is uploaded and extracted, then deliberately left unverified so the
  readiness/run preflight demonstrates ``selectable=false`` / ``409 E_UNVERIFIED_FACT``.

Idempotent: re-running reuses an existing identical upload and skips facts that
already carry a decision. Requires the owner's local seed password (never
hardcoded).

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.core.clock import parse_utc, utc_now
from app.core.config import Settings
from app.core.paths import REPO_ROOT
from app.core.policies import Principal
from app.core.security import LoginRateLimiter
from app.db.models import Document, ExtractedFact, Patient
from app.schemas.document import VerificationDecision
from app.schemas.observation import CheckInCreate
from app.services.accounts import build_principal, login, resolve_session
from app.services.checkins import create_check_in
from app.services.documents.intake import accept_upload, run_extraction
from app.services.documents.quality import superseded_fact_ids as active_superseded_ids
from app.services.documents.verification import record_decision

_FIXTURE_MODULE_PATH = REPO_ROOT / "scripts" / "python" / "generate_p3_fixtures.py"

CASE_SOURCES: dict[str, tuple[str, str, str]] = {
    "A": ("DEMO-A-001", "demo_patient_a", "report_a_clean.txt"),
    "B": ("DEMO-B-001", "demo_patient_b", "report_b_glucose.txt"),
    "C": ("DEMO-C-001", "demo_patient_c", "report_c_ambiguous.txt"),
}

CASE_A_NOVEMBER_CHECKINS: tuple[tuple[str, float, str], ...] = (
    ("systolic_bp", 121.0, "mmHg"),
    ("diastolic_bp", 80.0, "mmHg"),
    ("heart_rate", 73.0, "bpm"),
)


@dataclass(frozen=True, slots=True)
class CaseSetupResult:
    case: str
    patient_id: str
    external_ref: str
    document_id: str
    extraction_status: str
    duplicate_reused: bool
    facts_decided: int
    checkins_created: int
    intended_state: str


def _load_fixture_builder():
    spec = importlib.util.spec_from_file_location("_p3_fixture_builder", _FIXTURE_MODULE_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - repo layout guard
        raise RuntimeError(f"cannot load fixture builder at {_FIXTURE_MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_report_pdf


def issue_principal(
    db: Session,
    settings: Settings,
    *,
    username: str,
    password: str,
    now: datetime,
) -> tuple[str, Principal]:
    """Authenticate via the real P2 login service and return (token, principal)."""
    raw_token, session, _user = login(
        db,
        username=username,
        password=password,
        limiter=LoginRateLimiter(
            max_attempts=settings.login_rate_limit_attempts,
            window_seconds=settings.login_rate_limit_window_seconds,
        ),
        now=now,
        ttl_minutes=settings.session_ttl_minutes,
        request_id=str(uuid4()),
    )
    db.commit()
    stored_session, stored_user = resolve_session(db, raw_token=raw_token, now=now)
    del session
    return raw_token, build_principal(stored_user, stored_session)


def prepare_demo_cases(
    settings: Settings,
    *,
    app_engine: Engine,
    password: str | None = None,
    now: datetime | None = None,
    cases: tuple[str, ...] = ("A", "B", "C"),
) -> list[CaseSetupResult]:
    """Set up the requested synthetic demo cases through real services."""
    resolved_password = password or os.environ.get("DEMO_SEED_PASSWORD", "")
    if not resolved_password:
        raise ValueError(
            "A seed password is required (--password or DEMO_SEED_PASSWORD env var); "
            "run `python -m app.services.seed` first with the same local password."
        )
    clock = now or utc_now()
    build_pdf = _load_fixture_builder()
    results: list[CaseSetupResult] = []

    for case in cases:
        external_ref, patient_username, source_name = CASE_SOURCES[case]
        pdf_bytes: bytes = build_pdf(source_name)
        digest = hashlib.sha256(pdf_bytes).hexdigest()

        with Session(app_engine, autoflush=False, expire_on_commit=False) as db:
            _token, patient = issue_principal(
                db, settings, username=patient_username, password=resolved_password, now=clock
            )
            assert patient.patient_id is not None
            patient_row = db.get(Patient, patient.patient_id)
            if patient_row is None:
                raise RuntimeError(f"patient {external_ref} is not seeded")
            existing = db.execute(
                select(Document).where(
                    Document.patient_id == patient.patient_id, Document.sha256 == digest
                )
            ).scalar_one_or_none()
            if existing is not None:
                document_id = existing.id
                duplicate = True
            else:
                outcome = accept_upload(
                    db,
                    patient_id=patient.patient_id,
                    uploaded_by_user_id=patient.user_id,
                    payload=pdf_bytes,
                    original_filename=source_name.replace(".txt", ".pdf"),
                    declared_type="application/pdf",
                    settings=settings,
                    now=clock,
                )
                document_id = outcome.document.id
                duplicate = outcome.duplicate
                db.flush()
                run_extraction(db, document=outcome.document, settings=settings, now=clock)
                db.commit()

            checkins_created = 0
            if case == "A":
                for measure, value, unit in CASE_A_NOVEMBER_CHECKINS:
                    checkin_key = str(uuid5(NAMESPACE_URL, f"demo-setup-a-{measure}-20261105-v1"))
                    _, created = create_check_in(
                        db,
                        principal=patient,
                        payload=CheckInCreate(
                            measured_at=parse_utc("2026-11-05T08:50:00Z"),
                            measure_type=measure,  # type: ignore[arg-type]
                            value=value,
                            unit=unit,
                            note="Synthetic demo follow-up check-in (self-reported).",
                            client_request_id=f"demo-setup-a-{measure}-20261105",
                        ),
                        idempotency_key=checkin_key,
                        now=clock,
                        request_id=str(uuid4()),
                    )
                    checkins_created += int(created)
                db.commit()
            patient_id = patient.patient_id

        facts_decided = 0
        if case in {"A", "B"}:
            with Session(app_engine, autoflush=False, expire_on_commit=False) as db:
                from app.api.v1.documents.read import read_file

                _doc_token, doctor = issue_principal(
                    db, settings, username="demo_doctor", password=resolved_password, now=clock
                )
                # Real doctor source access audit (required before OCR/manual paths
                # and good provenance hygiene for text PDFs too).
                response = read_file(
                    document_id, doctor, db, settings, clock, str(uuid4()), error_slot=None
                )
                if response.status_code != 200:
                    raise RuntimeError("doctor source file read failed during demo setup")
                db.commit()

                document = db.get(Document, document_id)
                assert document is not None
                all_facts = list(
                    db.execute(
                        select(ExtractedFact)
                        .where(ExtractedFact.document_id == document_id)
                        .order_by(
                            ExtractedFact.page_index, ExtractedFact.char_start, ExtractedFact.id
                        )
                    ).scalars()
                )
                superseded = active_superseded_ids(all_facts)
                for fact in all_facts:
                    if fact.id in superseded or fact.verification_status != "pending":
                        continue
                    record_decision(
                        db,
                        document=document,
                        fact=fact,
                        decision=VerificationDecision.VERIFIED,
                        doctor_user_id=doctor.user_id,
                        upload_dir=settings.upload_dir,
                        now=clock,
                    )
                    facts_decided += 1
                    db.commit()

        with Session(app_engine, autoflush=False, expire_on_commit=False) as db:
            stored = db.get(Document, document_id)
            extraction_status = stored.extraction_status if stored else "unknown"

        results.append(
            CaseSetupResult(
                case=case,
                patient_id=patient_id,
                external_ref=external_ref,
                document_id=document_id,
                extraction_status=extraction_status,
                duplicate_reused=duplicate,
                facts_decided=facts_decided,
                checkins_created=checkins_created,
                intended_state=("blocked_unverified" if case == "C" else "verified_selectable"),
            )
        )
    return results


def results_as_dicts(results: list[CaseSetupResult]) -> list[dict[str, object]]:
    return [asdict(item) for item in results]


__all__ = [
    "CASE_A_NOVEMBER_CHECKINS",
    "CASE_SOURCES",
    "CaseSetupResult",
    "issue_principal",
    "prepare_demo_cases",
    "results_as_dicts",
]
