"""
Nodos ValidateDspaceTarget y DspaceTargetReview — destino de la importación (H2).

Antes del dry-run se verifica que las credenciales de DSpace sean válidas y que
la colección destino exista. Si algo falla y el operador puede resolverlo, se
pausa en DspaceTargetReview y después se vuelve a validar:

  ValidateDspaceTarget ──ok──────────────→ DryRunImport
        │  ▲
        │  └── retry / otra colección ──┐
        └── auth / colección inválida → DspaceTargetReview ── abort → human_abort

La validación y el HITL están en nodos separados a propósito: al reanudar un
`interrupt()`, LangGraph re-ejecuta el nodo entero. Si la validación estuviera
en el mismo nodo, una validación que ahora pasa (el operador ya corrigió el
.env) saltearía el `interrupt()` y descartaría su respuesta (H3).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

import requests
from langsmith import traceable

from core.clients.dspace_import_client import (
    classify_dspace_error,
    connect_dspace,
    fetch_collection,
    read_dspace_credentials,
)
from core.nodes.termination_node import build_termination
from core.state import DspaceTargetError
from core.utils.hitl import ask_until_valid

logger = logging.getLogger(__name__)

_PHASE = "Export"
_VALIDATE_NODE = "ValidateDspaceTarget"
_REVIEW_NODE = "DspaceTargetReview"


def is_valid_collection_uuid(value: str) -> bool:
    """Indica si `value` es un UUID en su forma canónica (con guiones)."""
    try:
        return str(uuid.UUID(value)) == value.strip().lower()
    except (ValueError, AttributeError, TypeError):
        return False


def target_error(kind: str, node: str, message: str) -> DspaceTargetError:
    """Construye el error que lleva al HITL de DspaceTargetReview."""
    return DspaceTargetError(kind=kind, node=node, message=message)


def dspace_unavailable(node: str, exc: BaseException) -> dict[str, Any]:
    """Finalización fatal por DSpace no disponible (decisión D6)."""
    return {
        "termination": build_termination(
            kind="fatal",
            code="DSPACE_UNAVAILABLE",
            phase=_PHASE,
            node=node,
            message=f"DSpace no está disponible: {exc}",
        ),
    }


@traceable(name="ValidateDspaceTarget", run_type="chain")
def validate_dspace_target(state: dict) -> dict[str, Any]:
    """
    Valida las credenciales de DSpace y la existencia de la colección destino.

    Es idempotente: solo hace lecturas (login y GET de la colección). Las
    credenciales se leen del .env en cada ejecución.

    Salida:
      - Validación correcta → `dspace_target_error = None`.
      - Credenciales o colección inválidas → `dspace_target_error` (va al HITL).
      - DSpace no disponible (50X, sin conexión) → `termination` fatal.
    """
    collection = (state.get("dspace_collection") or "").strip()
    if not is_valid_collection_uuid(collection):
        message = f"'{collection}' no es un UUID de colección válido."
        logger.warning("[ValidateDspaceTarget] %s", message)
        return {"dspace_target_error": target_error("invalid_collection", _VALIDATE_NODE, message)}

    try:
        client = connect_dspace(read_dspace_credentials())
        fetch_collection(client, collection)
    except (PermissionError, requests.RequestException) as exc:
        kind = classify_dspace_error(exc)
        if kind == "unavailable":
            logger.error("[ValidateDspaceTarget] DSpace no disponible: %s", exc)
            return dspace_unavailable(_VALIDATE_NODE, exc)
        if kind == "auth":
            message = f"DSpace rechazó las credenciales: {exc}"
            error = target_error("auth", _VALIDATE_NODE, message)
        elif kind == "not_found":
            error = target_error(
                "collection_not_found", _VALIDATE_NODE,
                f"La colección '{collection}' no existe en DSpace.",
            )
        elif kind == "rejected":
            error = target_error(
                "invalid_collection", _VALIDATE_NODE,
                f"DSpace rechazó la colección '{collection}': {exc}",
            )
        else:
            raise
        logger.warning("[ValidateDspaceTarget] %s", error["message"])
        return {"dspace_target_error": error}

    logger.info("[ValidateDspaceTarget] Credenciales y colección '%s' válidas.", collection)
    return {"dspace_target_error": None}


@traceable(name="DspaceTargetReview", run_type="chain")
def review_dspace_target(state: dict) -> dict[str, Any]:
    """
    HITL: el operador corrige las credenciales o la colección, o aborta.

    Respuestas aceptadas en `Command(resume=...)`:
      - {"action": "retry"}: el operador corrigió el .env; se vuelve a validar.
      - {"action": "change_collection", "collection": "<uuid>"}: se valida la nueva colección.
      - {"action": "abort"}: finalización `human_abort`.
    """
    error: DspaceTargetError = state["dspace_target_error"]
    payload = {
        "action_required": "dspace_target_review",
        "error_type": error["kind"],
        "observation": error["message"],
        "collection": state.get("dspace_collection", ""),
        "options": [
            {"id": "retry", "label": "Reintentar (después de corregir DSPACE_EMAIL/DSPACE_PASSWORD en el .env)"},
            {"id": "change_collection", "label": "Indicar el UUID de otra colección (campo 'collection')"},
            {"id": "abort", "label": "Cancelar la importación del lote"},
        ],
    }
    logger.info("[DspaceTargetReview] Pausando para revisión humana: %s", error["message"])
    return ask_until_valid(payload, _parse_review_response)


def _parse_review_response(response: Any) -> Optional[dict[str, Any]]:
    """Traduce la respuesta del operador a una actualización del estado (None si es inválida)."""
    if not isinstance(response, dict):
        return None
    action = response.get("action")
    if action == "retry":
        return {}
    if action == "change_collection":
        collection = (response.get("collection") or "").strip()
        return {"dspace_collection": collection} if collection else None
    if action == "abort":
        return {
            "termination": build_termination(
                kind="human_abort",
                code="DSPACE_TARGET_ABORTED",
                phase=_PHASE,
                node=_REVIEW_NODE,
                message="El operador canceló la importación al revisar el destino en DSpace.",
            ),
        }
    return None
