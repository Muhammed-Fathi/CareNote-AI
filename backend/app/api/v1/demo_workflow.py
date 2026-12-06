"""Isolated academic demo workflow HTTP routes (``/api/v1/demo/workflow``).

Mounted by ``create_app`` **only** when ``settings.demo_workflow_active`` is true
(``DEMO_MODE=true`` + ``DEMO_WORKFLOW_ENABLED=true`` + ``APP_ENV in {local,test}``).
Every route re-checks ``demo_workflow_active`` at request time as well, so a
manually mounted inactive router still answers ``404``.

ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import re
import threading
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy import Engine

from app.agents.demo_graph import DemoGraphRunner
from app.api.v1.auth.dependencies import (
    AppSettings,
    DbSession,
    Now,
    PrincipalDep,
    RequestId,
)
from app.core.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.policies import Principal
from app.db.session import get_engine
from app.schemas.demo_workflow import (
    DemoDecisionRequest,
    DemoDocumentListResponse,
    DemoRunCreateRequest,
    DemoRunListResponse,
    DemoRunView,
    DemoWorkflowStatusResponse,
    EmptyBody,
    FollowUpListResponse,
    PatientReadinessResponse,
    TaskCompleteResponse,
    TaskListResponse,
)
from app.services.demo_store import DemoStore
from app.services.demo_workflow import DemoWorkflowService

router = APIRouter(
    prefix="/demo/workflow",
    tags=["demo-workflow"],
    responses={
        401: {"description": "Not authenticated (uniform body)"},
        403: {"description": "Role or patient scope refusal"},
        404: {"description": "Resource not available in caller scope"},
        409: {"description": "Lifecycle, verification or idempotency conflict"},
    },
)

_REQUEST_KEY = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_RUNTIME_LOCK = threading.Lock()
_RUNTIME_ATTR = "_demo_workflow_runtime"


def _require_active(settings: Settings) -> None:
    if not settings.demo_workflow_active:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Resource not found.")


def demo_principal(principal: PrincipalDep, db: DbSession) -> Principal:
    """Commit P2's ``session.last_used_at`` flush before any fresh-session write.

    ``resolve_session`` flushes ``last_used_at`` on the request-scoped session
    whenever the second-resolution timestamp changes, holding a SQLite RESERVED
    write lock until teardown. F0, F1 and ``sync_app_run_status`` legitimately
    open separate sessions with ``BEGIN IMMEDIATE``; committing this auth
    bookkeeping immediately prevents a single request from deadlocking itself.
    """
    db.commit()
    return principal


DemoPrincipal = Annotated[Principal, Depends(demo_principal)]


def get_demo_service(request: Request, settings: AppSettings) -> DemoWorkflowService:
    """Return a per-app, per-(app_db, demo_db) service bound to isolated stores."""
    _require_active(settings)
    app_engine: Engine = get_engine()
    key = (str(app_engine.url), settings.demo_workflow_database_url)
    with _RUNTIME_LOCK:
        cache: dict[tuple[str, str], DemoWorkflowService] = getattr(
            request.app.state, _RUNTIME_ATTR, {}
        )
        service = cache.get(key)
        if service is None:
            store = DemoStore(settings)
            runner = DemoGraphRunner(settings=settings, store=store)
            service = DemoWorkflowService(
                settings=settings, app_engine=app_engine, store=store, runner=runner
            )
            cache[key] = service
            setattr(request.app.state, _RUNTIME_ATTR, cache)
        return service


DemoService = Annotated[DemoWorkflowService, Depends(get_demo_service)]


@router.get(
    "/status",
    response_model=DemoWorkflowStatusResponse,
    summary="Demo workflow capabilities, model configuration and limitations",
)
def workflow_status(principal: DemoPrincipal, service: DemoService) -> DemoWorkflowStatusResponse:
    return service.status(principal=principal)


@router.get(
    "/documents",
    response_model=DemoDocumentListResponse,
    summary="List patient documents (patient-self or assigned doctor)",
)
def workflow_documents(
    principal: DemoPrincipal,
    db: DbSession,
    service: DemoService,
    patient_id: Annotated[str | None, Query(min_length=36, max_length=36)] = None,
) -> DemoDocumentListResponse:
    return service.list_documents(db, principal=principal, patient_id=patient_id)


@router.get(
    "/patients/{patient_id}/readiness",
    response_model=PatientReadinessResponse,
    summary="Document preflight, verification blockers and suggested observations",
)
def patient_readiness(
    patient_id: str,
    principal: DemoPrincipal,
    db: DbSession,
    service: DemoService,
) -> PatientReadinessResponse:
    return service.readiness(db, principal=principal, patient_id=patient_id)


def _resolve_request_key(idempotency_key: str | None, request_id: str) -> str:
    candidate = (idempotency_key or "").strip() or f"req-{request_id.replace('-', '')}"
    if not _REQUEST_KEY.fullmatch(candidate):
        raise ApiError(
            400,
            ErrorCode.VALIDATION,
            "Idempotency-Key must be 1..64 characters of [A-Za-z0-9_.-].",
        )
    return candidate


@router.post(
    "/runs",
    response_model=DemoRunView,
    status_code=status.HTTP_201_CREATED,
    summary="Create an F0 run and execute LangGraph until approval pause or halt",
)
def create_workflow_run(
    payload: DemoRunCreateRequest,
    response: Response,
    principal: DemoPrincipal,
    service: DemoService,
    now: Now,
    request_id: RequestId,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DemoRunView:
    client_key = _resolve_request_key(idempotency_key, request_id)
    view, replayed = service.create_run(
        principal=principal,
        payload=payload,
        client_request_id=client_key,
        now=now,
        auth_clock=lambda: now,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return view


@router.get(
    "/runs",
    response_model=DemoRunListResponse,
    summary="List demo runs for assigned patients (doctor only)",
)
def list_workflow_runs(
    principal: DemoPrincipal,
    service: DemoService,
    patient_id: Annotated[str | None, Query(min_length=36, max_length=36)] = None,
    run_status: Annotated[str | None, Query(alias="status")] = None,
) -> DemoRunListResponse:
    return service.list_runs(principal=principal, patient_id=patient_id, status=run_status)


@router.get(
    "/runs/{run_id}",
    response_model=DemoRunView,
    summary="Read one demo run including evidence, draft, trace and allowed actions",
)
def get_workflow_run(run_id: str, principal: DemoPrincipal, service: DemoService) -> DemoRunView:
    return service.get_run(principal=principal, run_id=run_id)


@router.post(
    "/runs/{run_id}/revalidate",
    response_model=DemoRunView,
    summary="Re-evaluate F1/F2/draft for a run halted for verification",
)
def revalidate_workflow_run(
    run_id: str,
    _body: EmptyBody,
    principal: DemoPrincipal,
    service: DemoService,
    now: Now,
) -> DemoRunView:
    return service.revalidate_run(principal=principal, run_id=run_id, now=now)


@router.post(
    "/runs/{run_id}/decision",
    response_model=DemoRunView,
    summary="Record the assigned doctor decision and finalize in-app follow-up",
)
def decide_workflow_run(
    run_id: str,
    payload: DemoDecisionRequest,
    principal: DemoPrincipal,
    service: DemoService,
    now: Now,
) -> DemoRunView:
    return service.decide_run(principal=principal, run_id=run_id, payload=payload, now=now)


@router.get(
    "/tasks",
    response_model=TaskListResponse,
    summary="List approved in-app follow-up tasks (assigned doctor or patient-self)",
)
def list_workflow_tasks(
    principal: DemoPrincipal,
    db: DbSession,
    service: DemoService,
    patient_id: Annotated[str | None, Query(min_length=36, max_length=36)] = None,
    task_status: Annotated[str | None, Query(alias="status")] = None,
) -> TaskListResponse:
    return service.list_tasks(db, principal=principal, patient_id=patient_id, status=task_status)


@router.post(
    "/tasks/{task_id}/complete",
    response_model=TaskCompleteResponse,
    summary="Mark an in-app follow-up task completed (idempotent)",
)
def complete_workflow_task(
    task_id: str,
    _body: EmptyBody,
    principal: DemoPrincipal,
    db: DbSession,
    service: DemoService,
    now: Now,
) -> TaskCompleteResponse:
    return service.complete_task(db, principal=principal, task_id=task_id, now=now)


@router.get(
    "/follow-ups",
    response_model=FollowUpListResponse,
    summary="List approved/edited follow-up summaries only (never drafts or rejections)",
)
def list_workflow_follow_ups(
    principal: DemoPrincipal,
    db: DbSession,
    service: DemoService,
    patient_id: Annotated[str | None, Query(min_length=36, max_length=36)] = None,
) -> FollowUpListResponse:
    return service.list_follow_ups(db, principal=principal, patient_id=patient_id)


__all__ = ["get_demo_service", "router"]
