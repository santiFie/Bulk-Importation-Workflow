"""
Helpers de HITL (human-in-the-loop) basados en `interrupt()`.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, TypeVar

from langgraph.types import interrupt

T = TypeVar("T")


def ask_until_valid(payload: dict[str, Any], parse: Callable[[Any], Optional[T]]) -> T:
    """
    Pausa con `interrupt(payload)` hasta que el operador dé una respuesta válida.

    `parse` devuelve None si la respuesta es inválida; en ese caso se vuelve a
    preguntar con un campo `feedback`, en lugar de lanzar una excepción (H8).

    Los `interrupt()` se llaman siempre en el mismo orden y sin condiciones
    previas que dependan de efectos externos, así que al reanudar LangGraph
    empareja cada respuesta con su pregunta (H3).
    """
    current = payload
    while True:
        result = parse(interrupt(current))
        if result is not None:
            return result
        current = {**payload, "feedback": "Respuesta inválida. Elegí una de las opciones indicadas."}
