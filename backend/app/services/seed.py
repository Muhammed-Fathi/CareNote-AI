"""Deterministic synthetic seeding and demo reset.

``REQ-OPS-01`` requires byte-stable fixture identifiers and reproducible values,
so the seeder is a plain function over the tracked JSON fixtures: no random UUID,
no wall-clock value, no generated patient. Two consecutive seeds produce the same
rows, and re-running a seed never duplicates a record.

What seeding does **not** do
----------------------------
* It never writes a password into a file or a log. The demo account password
  comes from ``DEMO_SEED_PASSWORD`` at seed time and only the salted hash is
  stored (``REQ-AUTH-01``).
* It never touches files. ``reset`` deletes application rows only — no database
  file, no upload directory and no unrelated file is removed.
* It never deletes the audit trail. Audit rows are the evidence of what the demo
  did, so they survive a reset by design (``US-12``: "audit events persist per
  run"). The reset itself appends a ``demo.reset`` row.

Seeding order matters because of two references:

``patient.assigned_doctor_id -> user.id`` and ``user.patient_id -> patient``. Both
foreign keys exist and are enforced (``PRAGMA foreign_keys=ON``), so a seed runs
in three phases: staff accounts without a self scope, then patients, then the
patient accounts whose ``patient_id`` points back at those rows. The metadata
cycle behind these keys is documented in ``app/db/models.py``; the *rows* never
form a cycle, so no deferred check is needed.

First-run bootstrap
-------------------
A fresh database has no accounts, and the API deliberately has no registration
endpoint. ``python -m app.services.seed`` is the documented local bootstrap: it
refuses unless ``DEMO_MODE=true`` and ``DEMO_SEED_PASSWORD`` are supplied through
the environment, reads its schema from Alembic (it creates no tables), prints
only counts and usernames — never the password — and is idempotent.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO

from sqlalchemy import delete, inspect, select, update
from sqlalchemy.orm import Session

from app.core.clock import format_utc, utc_now
from app.core.config import Settings
from app.core.enums import Role
from app.core.paths import SYNTHETIC_DATA_DIR
from app.core.security import PASSWORD_ITERATIONS, hash_password
from app.db.models import (
    CheckinIdempotency,
    Document,
    DocumentPageText,
    Encounter,
    ExtractedFact,
    ExtractionAttempt,
    FactVerification,
    Observation,
    Patient,
    User,
    UserSession,
    VerificationIssue,
)
from app.db.session import create_db_engine
from app.schemas.fixtures import (
    EncounterFixtureFile,
    ObservationFixtureFile,
    PatientFixtureFile,
    UserFixtureFile,
)

#: Fixture format version written in every file in ``data/synthetic``.
SEED_FORMAT: str = "p2-1.0.0"

#: Demo cases exposed by the seed (`GOLD_FIXTURES.md` §2-§4). Case D is the
#: internal rule-coverage fixture and belongs to P4, not to the demo seed.
DEMO_CASES: dict[str, str] = {
    "A_stable": "DEMO-A-001",
    "B_changed": "DEMO-B-001",
    "C_ambiguous_ocr": "DEMO-C-001",
}


@dataclass(frozen=True, slots=True)
class FixtureBundle:
    """The validated contents of ``data/synthetic``."""

    users: UserFixtureFile
    patients: PatientFixtureFile
    encounters: EncounterFixtureFile
    observations: ObservationFixtureFile


@dataclass(frozen=True, slots=True)
class SeedResult:
    """Summary of a seed or reset run (counts only, no patient values)."""

    users_created: int
    patients_created: int
    encounters_created: int
    observations_created: int
    cases_loaded: tuple[str, ...]


class SeedConfigurationError(RuntimeError):
    """Raised when seeding cannot proceed (e.g. no demo password configured)."""


def _read_json(path: Path) -> dict[str, object]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_fixtures(directory: Path | None = None) -> FixtureBundle:
    """Load and validate every fixture file.

    Raises:
        FileNotFoundError: if a fixture file is missing.
        pydantic.ValidationError: if a fixture violates the schema (missing
            synthetic notice, non-DEMO external ref, doctor-verified seed, …).
    """
    base = directory or SYNTHETIC_DATA_DIR
    bundle = FixtureBundle(
        users=UserFixtureFile.model_validate(_read_json(base / "users.json")),
        patients=PatientFixtureFile.model_validate(_read_json(base / "patients.json")),
        encounters=EncounterFixtureFile.model_validate(_read_json(base / "encounters.json")),
        observations=ObservationFixtureFile.model_validate(_read_json(base / "observations.json")),
    )
    for file in (bundle.users, bundle.patients, bundle.encounters, bundle.observations):
        if file.fixture_version != SEED_FORMAT:
            raise SeedConfigurationError(
                f"fixture version {file.fixture_version!r} does not match {SEED_FORMAT!r}"
            )
    return bundle


def seed_demo_data(
    db: Session,
    *,
    password: str,
    now: datetime,
    directory: Path | None = None,
    iterations: int | None = None,
) -> SeedResult:
    """Insert missing synthetic rows; existing rows are left untouched.

    Idempotent by primary key: a second call creates nothing, changes no password
    hash and leaves every fixture value identical.

    ``iterations`` exists only so tests can pin a cheap PBKDF2 work factor; the
    default (:data:`app.core.security.PASSWORD_ITERATIONS`, 600 000) is what the
    CLI and the demo path use. It is never read from the fixtures or the network.

    Raises:
        SeedConfigurationError: if ``password`` is empty, because an account
            without a usable credential would make the demo unreachable.
    """
    if not password.strip():
        raise SeedConfigurationError("a non-empty demo seed password is required")
    work_factor = PASSWORD_ITERATIONS if iterations is None else iterations

    bundle = load_fixtures(directory)
    # Phase 1: staff accounts (no self scope), which patients reference.
    created_users = _seed_staff_accounts(
        db, fixture=bundle.users, password=password, now=now, iterations=work_factor
    )
    # Phase 2: patient rows, whose ``assigned_doctor_id`` resolves to phase 1.
    created_patients = _seed_patients(db, fixture=bundle.patients, now=now)
    # Phase 3: patient accounts, which require their patient row to exist because
    # ``user.patient_id`` must be non-NULL exactly when the role is ``patient``.
    created_users += _seed_patient_accounts(
        db, fixture=bundle.users, password=password, now=now, iterations=work_factor
    )
    created_encounters = _seed_encounters(db, fixture=bundle.encounters, now=now)
    encounter_ids = {record.ref: record.id for record in bundle.encounters.encounters}
    created_observations = _seed_observations(
        db,
        fixture=bundle.observations,
        encounter_ids=encounter_ids,
        now=now,
    )
    db.flush()

    return SeedResult(
        users_created=created_users,
        patients_created=created_patients,
        encounters_created=created_encounters,
        observations_created=created_observations,
        cases_loaded=tuple(DEMO_CASES),
    )


def _new_account(record: object, *, password: str, now: datetime, iterations: int) -> User:
    """Build a user row from a fixture record."""
    return User(
        id=record.id,  # type: ignore[attr-defined]
        username=record.username,  # type: ignore[attr-defined]
        display_name=record.display_name,  # type: ignore[attr-defined]
        role=record.role.value,  # type: ignore[attr-defined]
        # A fresh salt per account: two accounts never share a hash.
        password_hash=hash_password(password, iterations=iterations),
        patient_id=record.patient_id,  # type: ignore[attr-defined]
        timezone=record.timezone,  # type: ignore[attr-defined]
        is_active=1,
        created_at=format_utc(now),
        last_login_at=None,
    )


def _seed_staff_accounts(
    db: Session,
    *,
    fixture: UserFixtureFile,
    password: str,
    now: datetime,
    iterations: int,
) -> int:
    """Insert doctor and demo-admin accounts (rows with no patient self scope)."""
    created = 0
    for record in fixture.users:
        if record.role is Role.PATIENT:
            continue
        if db.get(User, record.id) is not None:
            continue
        db.add(_new_account(record, password=password, now=now, iterations=iterations))
        created += 1
    db.flush()
    return created


def _seed_patient_accounts(
    db: Session,
    *,
    fixture: UserFixtureFile,
    password: str,
    now: datetime,
    iterations: int,
) -> int:
    """Insert patient accounts once their patient rows exist."""
    created = 0
    for record in fixture.users:
        if record.role is not Role.PATIENT:
            continue
        if db.get(User, record.id) is not None:
            continue
        db.add(_new_account(record, password=password, now=now, iterations=iterations))
        created += 1
    db.flush()
    return created


def _seed_patients(db: Session, *, fixture: PatientFixtureFile, now: datetime) -> int:
    """Insert missing patients (phase 2: assignment resolves to an account)."""
    created = 0
    for record in fixture.patients:
        if db.get(Patient, record.id) is not None:
            continue
        doctor = _user_by_username(db, record.assigned_doctor_username)
        if doctor is None:
            raise SeedConfigurationError(
                f"patient {record.external_ref} references an unknown doctor account"
            )
        db.add(
            Patient(
                id=record.id,
                display_name=record.display_name,
                date_of_birth=record.date_of_birth,
                sex_at_birth=record.sex_at_birth.value if record.sex_at_birth else None,
                assigned_doctor_id=doctor.id,
                external_ref=record.external_ref,
                data_source=record.data_source,
                created_at=format_utc(now),
                updated_at=format_utc(now),
            )
        )
        created += 1
    db.flush()
    return created


def _seed_encounters(db: Session, *, fixture: EncounterFixtureFile, now: datetime) -> int:
    """Insert missing encounters, resolving patients by ``external_ref``."""
    created = 0
    for record in fixture.encounters:
        if db.get(Encounter, record.id) is not None:
            continue
        patient = _patient_by_external_ref(db, record.patient_external_ref)
        if patient is None:
            raise SeedConfigurationError(f"encounter {record.ref} references an unknown patient")
        db.add(
            Encounter(
                id=record.id,
                patient_id=patient.id,
                encounter_date=record.encounter_date,
                encounter_type=record.encounter_type,
                note=record.note,
                created_at=format_utc(now),
            )
        )
        created += 1
    db.flush()
    return created


def _seed_observations(
    db: Session,
    *,
    fixture: ObservationFixtureFile,
    encounter_ids: dict[str, str],
    now: datetime,
) -> int:
    """Insert missing observations, resolving encounter fixture refs."""
    created = 0
    for record in fixture.observations:
        if db.get(Observation, record.id) is not None:
            continue
        patient = _patient_by_external_ref(db, record.patient_external_ref)
        if patient is None:
            raise SeedConfigurationError(f"observation {record.id} references an unknown patient")
        encounter_id = None
        if record.encounter_ref is not None:
            encounter_id = encounter_ids.get(record.encounter_ref)
            if encounter_id is None:
                raise SeedConfigurationError(
                    f"observation {record.id} references an unknown encounter"
                )
        db.add(
            Observation(
                id=record.id,
                patient_id=patient.id,
                encounter_id=encounter_id,
                measure_type=record.measure_type.value,
                value=float(record.value),
                unit=record.unit.value,
                measured_at=record.measured_at,
                source=record.source.value,
                validation=record.validation.value,
                trust_level=record.trust_level.value,
                verified_by_user_id=None,
                verified_at=None,
                note=record.note,
                created_at=format_utc(now),
                created_by_user_id=None,
            )
        )
        created += 1
    db.flush()
    return created


def _user_by_username(db: Session, username: str) -> User | None:
    return db.execute(select(User).where(User.username == username)).scalar_one_or_none()


def _patient_by_external_ref(db: Session, external_ref: str) -> Patient | None:
    return db.execute(
        select(Patient).where(Patient.external_ref == external_ref)
    ).scalar_one_or_none()


def clear_demo_data(db: Session) -> None:
    """Delete synthetic rows in foreign-key safe order, keeping the audit trail.

    Order: replay records → sessions → observations → (when migrated: P3
    verifications → issues → facts → attempts → page texts → document recovery
    links → documents) → encounters → patient accounts → patients → staff
    accounts. Patient accounts are deleted whole rather than detached from their
    patient, because ``user.patient_id`` must be non-NULL exactly when the role
    is ``patient``. Audit rows and files on disk are untouched.
    """
    inspector = inspect(db.connection())
    present = set(inspector.get_table_names())

    db.execute(delete(CheckinIdempotency))
    db.execute(delete(UserSession))
    db.execute(delete(Observation))
    if "fact_verification" in present:
        db.execute(delete(FactVerification))
    if "verification_issue" in present:
        db.execute(delete(VerificationIssue))
    if "extracted_fact" in present:
        db.execute(delete(ExtractedFact))
    if "extraction_attempt" in present:
        db.execute(delete(ExtractionAttempt))
    if "document_page_text" in present:
        db.execute(delete(DocumentPageText))
    if "document" in present:
        doc_columns = {col["name"] for col in inspector.get_columns("document")}
        if "recovered_from_document_id" in doc_columns:
            db.execute(update(Document).values(recovered_from_document_id=None))
        db.execute(delete(Document))
    db.execute(delete(Encounter))
    db.execute(delete(User).where(User.role == Role.PATIENT.value))
    db.execute(delete(Patient))
    db.execute(delete(User))
    db.flush()


def reset_demo_data(
    db: Session,
    *,
    password: str,
    now: datetime,
    directory: Path | None = None,
    iterations: int | None = None,
) -> SeedResult:
    """Clear synthetic rows and reseed from the fixtures.

    Audit rows survive; everything else is rebuilt from tracked fixtures so the
    identifiers, values and timestamps are identical after every reset.
    """
    clear_demo_data(db)
    return seed_demo_data(
        db, password=password, now=now, directory=directory, iterations=iterations
    )


def seeded_cases(db: Session) -> list[dict[str, object]]:
    """Return which demo cases exist in this database.

    Used by the demo administration service. It reports only identifiers and
    seeded flags — never a measurement value.
    """
    cases: list[dict[str, object]] = []
    for case_id, external_ref in DEMO_CASES.items():
        patient = _patient_by_external_ref(db, external_ref)
        cases.append(
            {
                "case_id": case_id,
                "seeded": patient is not None,
                "patient_id": patient.id if patient is not None else None,
            }
        )
    return cases


#: Schema the bootstrap refuses to seed into without it. Alembic owns DDL; this
#: command only ever inserts rows.
REQUIRED_TABLES: frozenset[str] = frozenset({"user", "patient", "observation", "encounter"})

_TRUTHY: frozenset[str] = frozenset({"1", "true", "yes", "on"})


def _demo_mode_is_on(settings: Settings, env: Mapping[str, str]) -> bool:
    """Return whether demo mode is enabled by settings or by ``DEMO_MODE``."""
    raw = env.get("DEMO_MODE", "")
    return bool(settings.demo_mode) or raw.strip().lower() in _TRUTHY


def bootstrap_demo_accounts(
    *,
    settings: Settings | None = None,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Seed the synthetic demo accounts into an existing database.

    This is the documented, offline first-run bootstrap. It is a **local CLI, not
    an HTTP endpoint**: the API has no registration route, and this command is the
    only way a fresh installation gets its synthetic accounts.

    Refusals (exit code 2) happen before anything is written:

    * ``DEMO_MODE`` is not enabled — so a production-shaped configuration cannot
      create demo credentials by accident.
    * ``DEMO_SEED_PASSWORD`` is missing — credentials are never defaulted or
      committed.
    * The schema is absent — Alembic owns DDL, so the operator is told to run
      ``alembic upgrade head`` first.

    The password is never printed, echoed or logged; only counts and usernames
    reach the operator's terminal.
    """
    environment = dict(env if env is not None else os.environ)
    resolved = settings if settings is not None else Settings()
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr

    if not _demo_mode_is_on(resolved, environment):
        print(
            "refusing to seed: demo mode is off. Set DEMO_MODE=true for this "
            "local demo database and run the command again.",
            file=err,
        )
        return 2

    password = (
        environment.get("DEMO_SEED_PASSWORD")
        or (resolved.demo_seed_password.get_secret_value() if resolved.demo_seed_password else None)
        or ""
    )
    if not password.strip():
        print(
            "refusing to seed: DEMO_SEED_PASSWORD is not set. Supply a local "
            "demo password through the environment; it is stored only as a "
            "salted hash and is never printed.",
            file=err,
        )
        return 2

    engine = create_db_engine(resolved.database_url)
    try:
        present = set(inspect(engine).get_table_names())
        missing = sorted(REQUIRED_TABLES - present)
        if missing:
            print(
                "refusing to seed: schema is not migrated (missing: "
                f"{', '.join(missing)}). Run `alembic upgrade head` first.",
                file=err,
            )
            return 2

        with Session(engine) as session:
            result = seed_demo_data(
                session, password=password, now=now if now is not None else utc_now()
            )
            session.commit()
            accounts = session.execute(
                select(User.username, User.role).order_by(User.username)
            ).all()
    except SeedConfigurationError as exc:
        print(f"refusing to seed: {exc}", file=err)
        return 2
    except Exception as exc:
        print(f"seeding failed: {type(exc).__name__}: {exc}", file=err)
        return 1
    finally:
        engine.dispose()

    print(
        "seeded synthetic demo data: "
        f"{result.users_created} users, {result.patients_created} patients, "
        f"{result.encounters_created} encounters, "
        f"{result.observations_created} observations",
        file=out,
    )
    if accounts:
        print(
            "accounts now available: " + ", ".join(f"{name} ({role})" for name, role in accounts),
            file=out,
        )
    print(
        "password: supplied via DEMO_SEED_PASSWORD (not displayed); "
        "every credential is stored only as a salted hash",
        file=out,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m app.services.seed``."""
    del argv  # the command takes configuration from the environment only
    return bootstrap_demo_accounts()


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main())


__all__ = [
    "DEMO_CASES",
    "REQUIRED_TABLES",
    "SEED_FORMAT",
    "FixtureBundle",
    "SeedConfigurationError",
    "SeedResult",
    "bootstrap_demo_accounts",
    "clear_demo_data",
    "load_fixtures",
    "main",
    "reset_demo_data",
    "seed_demo_data",
    "seeded_cases",
]
