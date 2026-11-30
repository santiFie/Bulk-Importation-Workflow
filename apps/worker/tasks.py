"""
Tareas del worker.

Regla para toda tarea que ejecute un run:
1. El job solo recibe ids (`run_id`, `user_id`); nunca permisos serializados.
2. Al empezar, recarga el usuario desde la base (`load_current_user`): si fue
   desactivado mientras el job esperaba en la cola, el run falla.
3. Cada evento se confirma en su propia transacción, así el SSE lo muestra
   en cuanto ocurre.
4. Cualquier excepción deja el run en `failed` con el mensaje de error y se
   relanza, para que Procrastinate también marque el job como fallido.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from packages.platform.auth.service import load_current_user
from packages.platform.db.session import session_scope
from packages.platform.queue import DIAGNOSTIC_TASK, RUNS_QUEUE, queue_app
from packages.platform.runs import service as runs
from packages.platform.runs.models import RunEventType

logger = logging.getLogger(__name__)


class DiagnosticFailure(RuntimeError):
    """Falla provocada a pedido para probar el camino de error."""


@queue_app.task(name=DIAGNOSTIC_TASK, queue=RUNS_QUEUE)
async def diagnostic_run(run_id: str, user_id: str, steps: int = 5, fail: bool = False) -> None:
    """
    Run de diagnóstico: emite `steps` eventos de progreso (uno por segundo).

    Valida de punta a punta la cola, la bitácora de eventos y el streaming SSE
    sin depender del pipeline. Con `fail=True` falla a mitad de camino.
    """
    run_uuid = uuid.UUID(run_id)

    async with session_scope() as session:
        run = await runs.get_run(session, run_uuid)
        if run is None:
            logger.warning("diagnostic_run: el run %s no existe; se descarta el job", run_id)
            return
        user = await load_current_user(session, uuid.UUID(user_id))
        if user is None:
            await runs.fail_run(session, run, "El usuario que lanzó el run ya no está activo.")
            return
        await runs.mark_running(session, run)
        await runs.append_event(session, run.id, RunEventType.LOG, {"message": f"Iniciado por {user.email}"})

    try:
        for step in range(1, steps + 1):
            await asyncio.sleep(1)
            if fail and step > steps // 2:
                raise DiagnosticFailure(f"Falla simulada en el paso {step} de {steps}")
            async with session_scope() as session:
                await runs.append_event(
                    session,
                    run_uuid,
                    RunEventType.PROGRESS,
                    {"step": step, "total": steps, "message": f"Paso {step} de {steps}"},
                )
    except Exception as exc:
        async with session_scope() as session:
            run = await runs.get_run(session, run_uuid)
            if run is not None:
                await runs.fail_run(session, run, str(exc))
        raise

    async with session_scope() as session:
        run = await runs.get_run(session, run_uuid)
        if run is not None:
            await runs.finish_run(session, run, {"steps": steps})
