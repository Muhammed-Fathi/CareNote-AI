"""Demo administration (``API_CONTRACT.md`` §2.6).

Only ``POST /api/v1/demo/reset`` exists. It is guarded inside a single SQLite
``BEGIN IMMEDIATE`` write transaction owned by :mod:`app.services.demo`:

1. the raw bearer token is extracted from ``Authorization`` before any database
   read or write; the injectable :func:`live_clock` callable (returning
   :func:`app.core.clock.utc_now` in production — no new wall-clock primitive)
   is sampled **after** ``BEGIN IMMEDIATE`` succeeds and **before** querying
   live stored ``session`` and ``user`` rows, preventing stale request-start
   timestamps from validating sessions that expire while waiting for the writer
   lock (preserving the uniform ``401 E_UNAUTHENTICATED`` contract and
   ``Security(bearer_scheme)`` OpenAPI metadata),
2. the live caller must hold the ``demo_admin`` role and ``DEMO_MODE`` must be
   ``true`` — otherwise ``403 E_FORBIDDEN`` or ``403 E_DEMO_MODE_REQUIRED``,
3. any persisted migration-``0008`` workflow history refuses the reset with
   ``409 E_DEMO_RESET_BLOCKED`` (and incomplete ``0008`` refusal schema fails
   closed with ``500 E_INTERNAL``),
4. verified SQLite lock contention returns ``503 E_DATABASE_BUSY`` with
   ``Retry-After: 1``,
5. ``DEMO_SEED_PASSWORD`` must be configured locally — otherwise a ``500`` that
   never echoes configuration.

The reset rebuilds the synthetic dataset in the database from the tracked
fixtures and keeps unrelated audit rows (appending a ``demo.reset`` row) and
every file on disk.

``GET /api/v1/demo/status`` is **not implemented** (``OQ-P2-01``): the accepted
response schema requires a drafting-provider status whose enum only admits
components introduced in P5, and answering it in P2 would assert a component that
does not exist. ``POST /api/v1/demo/seed`` does not exist in any phase; first-run
accounts are created by the local ``python -m app.services.seed`` bootstrap.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Security

from app.api.v1.auth.dependencies import (
    AppSettings,
    DbSession,
    RequestId,
    _bearer_token,
    bearer_scheme,
)
from app.core.clock import utc_now
from app.schemas.patient import DemoResetResponse
from app.services.demo import ClockCallable, reset_demo_authenticated

router = APIRouter(
    prefix="/api/v1/demo",
    tags=["demo"],
    dependencies=[Security(bearer_scheme)],
)

ROUTE_RESET = "POST /api/v1/demo/reset"


def live_clock() -> ClockCallable:
    """Provide the live UTC clock callable sampled after acquiring the write lock.

    Production returns :func:`app.core.clock.utc_now` without introducing a new
    wall-clock primitive. Tests inject a deterministic callable via
    ``app.dependency_overrides[live_clock]``. Unrelated auth dependencies
    (``app.api.v1.auth.dependencies.current_time``) are left untouched.
    """
    return utc_now


#: Injectable live UTC clock callable dependency for locked demo reset.
LiveClock = Annotated[ClockCallable, Depends(live_clock)]


@router.post(
    "/reset",
    response_model=DemoResetResponse,
    summary="Reset the synthetic demo dataset",
    description=(
        "Admin-only and demo-mode-only. Acquires the SQLite write lock before "
        "sampling the live authentication clock and verifying live session "
        "authority, deletes eligible application rows, reseeds the tracked "
        "fixtures, and keeps unrelated audit rows. Refused with 409 "
        "E_DEMO_RESET_BLOCKED when any workflow history exists. Never deletes "
        "files on disk or the database file."
    ),
    responses={
        401: {"description": "Not authenticated (uniform body)"},
        403: {"description": "Not a demo admin, or demo mode is disabled"},
        409: {
            "description": "Persisted workflow history prevents demo reset (E_DEMO_RESET_BLOCKED)"
        },
        503: {
            "description": (
                "Database temporarily busy due to SQLite lock contention "
                "(E_DATABASE_BUSY; includes Retry-After: 1)"
            ),
            "headers": {
                "Retry-After": {
                    "description": "Suggested retry delay in seconds.",
                    "schema": {"type": "string", "example": "1"},
                }
            },
        },
    },
)
def reset(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    clock: LiveClock,
    request_id: RequestId,
) -> DemoResetResponse:
    """Reset the demo dataset under a locked transaction and report what loaded."""
    raw_token = _bearer_token(request)
    password = (
        settings.demo_seed_password.get_secret_value() if settings.demo_seed_password else None
    )
    outcome = reset_demo_authenticated(
        db,
        raw_token=raw_token,
        demo_mode=settings.demo_mode,
        seed_password=password,
        clock=clock,
        request_id=request_id,
    )
    return DemoResetResponse(
        reset_at=outcome.reset_at,
        cases_loaded=list(outcome.cases_loaded),
        disclaimer=("Synthetic demo data only. Educational use; not for clinical decisions."),
    )


__all__ = ["ROUTE_RESET", "ClockCallable", "LiveClock", "live_clock", "router"]
