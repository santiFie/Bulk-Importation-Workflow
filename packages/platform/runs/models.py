"""
Contrato de runs y eventos compartido por api, worker y web.

Los payloads se validan con Pydantic antes de persistirse, así el worker
no puede escribir un evento que el frontend no sepa mostrar.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    # Reservado para la fase 2: el grafo quedó en un interrupt() esperando un HITL.
    WAITING_APPROVAL = "waiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in (RunStatus.SUCCEEDED, RunStatus.FAILED)


class RunEventType(StrEnum):
    STATUS = "status"        # cambio de estado del run: {"status": ...}
    LOG = "log"              # mensaje libre: {"message": ...}
    PROGRESS = "progress"    # avance: {"step": n, "total": m, "message": ...}
    RESULT = "result"        # resultado final: datos arbitrarios del run
    ERROR = "error"          # error terminal: {"message": ...}


class RunEventOut(BaseModel):
    """Evento tal como lo ve un cliente (JSON o SSE)."""

    id: int
    run_id: UUID
    type: RunEventType
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RunOut(BaseModel):
    id: UUID
    kind: str
    status: RunStatus
    created_by: UUID
    input: dict[str, Any]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
