"""Fixtures for the owner-authorized isolated academic demo workflow suite.

Uses real Alembic migrations, real ``seed_demo_data`` and real ``prepare_demo_cases``
(upload -> extract -> doctor verify -> patient check-in) in a disposable temp
directory. No wall-clock assertions, no network access, and every engine is
disposed on teardown so Windows tempdir cleanup never fails with ``WinError 32``.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from demo_test_support import DemoEnv, MutableClock, build_demo_env
from fastapi.testclient import TestClient

from app.api.v1.auth.dependencies import clear_limiter_cache, current_time
from app.core.config import reset_settings_cache
from app.db.session import dispose_engines
from app.main import create_app


@pytest.fixture(scope="module")
def demo_env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[DemoEnv]:
    env = build_demo_env(tmp_path_factory.mktemp("demo_workflow_api"))
    try:
        yield env
    finally:
        dispose_engines(env.app_url)


@pytest.fixture()
def demo_client(
    monkeypatch: pytest.MonkeyPatch, demo_env: DemoEnv
) -> Iterator[tuple[TestClient, MutableClock]]:
    monkeypatch.setenv("DATABASE_URL", demo_env.app_url)
    monkeypatch.setenv("DEMO_WORKFLOW_DATABASE_URL", demo_env.demo_url)
    monkeypatch.setenv("UPLOAD_DIR", str(demo_env.upload_dir))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("TESSERACT_CMD", "")
    monkeypatch.setenv("PASSWORD_ITERATIONS", "1000")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    reset_settings_cache()
    clear_limiter_cache()

    from app.api.v1.demo.router import live_clock

    clock = MutableClock()
    app = create_app()
    app.dependency_overrides[current_time] = clock
    app.dependency_overrides[live_clock] = lambda: clock
    try:
        with TestClient(app) as client:
            yield client, clock
    finally:
        app.dependency_overrides.clear()
        cache = getattr(app.state, "_demo_workflow_runtime", {})
        for service in cache.values():
            service.store.dispose()
        dispose_engines(demo_env.app_url)
        clear_limiter_cache()
        reset_settings_cache()
