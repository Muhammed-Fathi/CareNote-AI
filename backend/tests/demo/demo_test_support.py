"""Shared non-fixture helpers for the isolated demo workflow tests.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.clock import parse_utc
from app.core.config import Settings
from app.core.paths import REPO_ROOT
from app.db.base import Base
from app.db.models import Observation
from app.db.session import create_db_engine
from app.services.demo_setup import CaseSetupResult, prepare_demo_cases
from app.services.seed import seed_demo_data

ALEMBIC_INI = REPO_ROOT / "backend" / "migrations" / "alembic.ini"


@dataclass(frozen=True)
class DemoEnv:
    root: Path
    app_url: str
    demo_url: str
    upload_dir: Path
    password: str
    cases: dict[str, CaseSetupResult]

    def settings(self, **overrides: object) -> Settings:
        base: dict[str, object] = {
            "app_env": "test",
            "demo_mode": True,
            "demo_workflow_enabled": True,
            "database_url": self.app_url,
            "demo_workflow_database_url": self.demo_url,
            "upload_dir": str(self.upload_dir),
            "tesseract_cmd": "",
            "password_iterations": 1000,
        }
        base.update(overrides)
        return Settings(**base)  # type: ignore[arg-type]


class MutableClock:
    """Deterministic injectable request clock (starts at a fixed UTC instant)."""

    def __init__(self, start: str = "2026-12-06T12:00:00Z") -> None:
        self.current: datetime = parse_utc(start)

    def __call__(self) -> datetime:
        return self.current

    def tick(self, seconds: int = 1) -> datetime:
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


def build_demo_env(root: Path) -> DemoEnv:
    """Migrate, seed and prepare Cases A/B/C through the real services."""
    root.mkdir(parents=True, exist_ok=True)
    app_url = f"sqlite:///{(root / 'app.db').as_posix()}"
    demo_url = f"sqlite:///{(root / 'demo_workflow.db').as_posix()}"
    upload_dir = root / "uploads"

    config = Config(str(ALEMBIC_INI))
    config.cmd_opts = None  # type: ignore[attr-defined]
    config.attributes["configure_logger"] = False
    config.set_main_option("sqlalchemy.url", app_url)
    command.upgrade(config, "head")

    import app.db.models  # noqa: F401

    assert Base.metadata.tables, "application metadata must be populated"
    password = secrets.token_urlsafe(18)
    engine = create_db_engine(app_url)
    try:
        with Session(engine) as db:
            seed_demo_data(
                db,
                password=password,
                now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
                iterations=1000,
            )
            db.commit()
        settings = Settings(
            app_env="test",
            demo_mode=True,
            demo_workflow_enabled=True,
            database_url=app_url,
            demo_workflow_database_url=demo_url,
            upload_dir=str(upload_dir),
            tesseract_cmd="",
            password_iterations=1000,
        )
        results = prepare_demo_cases(
            settings,
            app_engine=engine,
            password=password,
            now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        )
        return DemoEnv(
            root=root,
            app_url=app_url,
            demo_url=demo_url,
            upload_dir=upload_dir,
            password=password,
            cases={item.case: item for item in results},
        )
    finally:
        engine.dispose()


def login_headers(
    client: TestClient, env: DemoEnv, username: str, clock: MutableClock | None = None
) -> dict[str, str]:
    if clock is not None:
        clock.tick(1)
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": env.password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def observation_count(app_url: str, patient_id: str) -> int:
    engine = create_engine(app_url)
    try:
        with Session(engine) as db:
            return int(
                db.scalar(
                    select(func.count())
                    .select_from(Observation)
                    .where(Observation.patient_id == patient_id)
                )
                or 0
            )
    finally:
        engine.dispose()
