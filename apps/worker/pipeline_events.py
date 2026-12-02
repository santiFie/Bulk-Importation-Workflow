"""
Traducción del stream del grafo a eventos de un run (decisión D12).

Funciones puras, sin `core` ni base de datos: las usa `pipeline_runner` y se
prueban con chunks armados a mano.

El worker recorre `graph.astream(..., stream_mode=["updates", "tasks"], subgraphs=True)`:

- `tasks` avisa cuándo empieza y termina cada nodo (también dentro de subgrafos).
  Al terminar un nodo se emite un evento `progress` con nodo, fase, duración,
  paso `n/16` (si el nodo está en `PIPELINE_STEPS`) y su `node_errors`.
  **Nunca** se guarda el estado del grafo en el evento.
- `updates` con la clave `__interrupt__` en el namespace raíz avisa que el
  grafo se pausó en un HITL (N1, ver docs/platform/importaciones.md).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from typing import Any

# Etiqueta de cada subgrafo de core/graph.py (la fase de un nodo).
PHASE_LABELS = {
    "IngestSubgraph": "Ingesta",
    "CrosswalkDedupSubgraph": "Crosswalk y deduplicación",
    "EnrichmentSubgraph": "Enriquecimiento",
    "ExportSubgraph": "Exportación",
}
ROOT_PHASE = "Pipeline"

# Tope de logs que se copian a run_events por tramo, para que un nodo ruidoso
# no llene la tabla.
MAX_LOG_EVENTS_PER_SEGMENT = 200
MAX_LOG_LENGTH = 2000


def is_leaf_node(name: str) -> bool:
    """Los subgrafos también aparecen como tareas: se informan sus nodos, no el subgrafo."""
    return not name.endswith("Subgraph") and not name.startswith("__")


def phase_of(namespace: Sequence[str]) -> str:
    """Fase de un nodo según su namespace, ej. ('CrosswalkDedupSubgraph:<id>', 'EnrichmentSubgraph:<id>')."""
    for part in reversed(namespace):
        label = PHASE_LABELS.get(part.split(":", 1)[0])
        if label:
            return label
    return ROOT_PHASE


def progress_payload(
    *,
    name: str,
    namespace: Sequence[str],
    duration_ms: int,
    result: Any,
    step_names: Sequence[str],
) -> dict[str, Any]:
    """
    Evento `progress` de un nodo terminado.

    `step`/`total` alimentan la barra de progreso de la web. Los nodos que no
    están en `PIPELINE_STEPS` (HITL, ingesta) se informan con `step = None`.
    """
    step = step_names.index(name) + 1 if name in step_names else None
    node_errors = result.get("node_errors") if isinstance(result, dict) else None
    node_error = node_errors.get(name) if isinstance(node_errors, dict) else None
    phase = phase_of(namespace)
    payload: dict[str, Any] = {
        "step": step,
        "total": len(step_names),
        "node": name,
        "phase": phase,
        "duration_ms": duration_ms,
        "message": f"{phase} · {name}",
    }
    if node_error:
        payload["node_error"] = str(node_error)[:MAX_LOG_LENGTH]
    return payload


def root_interrupts(namespace: Sequence[str], chunk: dict[str, Any]) -> list[Any]:
    """
    Interrupts de un chunk `updates`, solo si viene del grafo raíz.

    El mismo interrupt llega dos veces (desde el subgrafo y propagado a la
    raíz, con el mismo id); tomar solo el raíz evita contarlo doble.
    """
    if namespace or "__interrupt__" not in chunk:
        return []
    return list(chunk["__interrupt__"])


def leaf_interrupt_ids(snapshot: Any) -> list[str]:
    """
    Ids de los interrupts realmente activos en los nodos/subgrafos hoja de un snapshot.

    A diferencia de `snapshot.interrupts` (que en el grafo raíz puede seguir
    mostrando un interrupt viejo de un subgrafo tras una falla posterior, ver N1),
    recorrer `tasks` bajando por `task.state` devuelve solo los interrupts que
    siguen pausados en el último checkpoint real del subgrafo.
    """
    if snapshot is None:
        return []
    ids: list[str] = []
    for task in getattr(snapshot, "tasks", ()) or ():
        sub_state = getattr(task, "state", None)
        if sub_state is not None:
            ids.extend(leaf_interrupt_ids(sub_state))
        else:
            for item in getattr(task, "interrupts", ()) or ():
                iid = getattr(item, "id", None)
                if iid:
                    ids.append(iid)
    return list(dict.fromkeys(ids))


class RunLogCollector(logging.Handler):
    """
    Junta los logs `WARNING` o más de `core` mientras corre un tramo (D12.3).

    Los nodos síncronos corren en un thread pool, así que el handler solo
    acumula (con lock); el runner los vuelca a `run_events` desde el event loop.
    """

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self._lock = threading.Lock()
        self._pending: list[dict[str, Any]] = []
        self.dropped = 0
        self._emitted = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - un log mal formado no debe romper el run
            message = str(record.msg)
        with self._lock:
            if self._emitted >= MAX_LOG_EVENTS_PER_SEGMENT:
                self.dropped += 1
                return
            self._emitted += 1
            self._pending.append(
                {"level": record.levelname, "logger": record.name, "message": message[:MAX_LOG_LENGTH]}
            )

    def drain(self) -> list[dict[str, Any]]:
        with self._lock:
            pending, self._pending = self._pending, []
        return pending
