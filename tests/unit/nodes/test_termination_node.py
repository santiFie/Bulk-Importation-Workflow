"""
Tests unitarios del nodo de cierre FinalizePipeline y sus helpers
(core/nodes/termination_node.py). Corresponden a TH1.3 del plan de H1.
"""

import pytest

from core.nodes.termination_node import (
    PHASE_OF,
    build_termination,
    finalize_pipeline,
    has_unresolved_errors,
)
from core.subgraphs.crosswalk_dedup import build_crosswalk_dedup_subgraph
from core.subgraphs.export import build_export_subgraph
from core.subgraphs.ingest import build_ingest_subgraph


def test_build_termination_rejects_unknown_kind():
    """El contrato solo admite las tres finalizaciones definidas: un tipo desconocido es un bug."""
    with pytest.raises(ValueError, match="Tipo de finalización inválido"):
        build_termination("timeout", "X", "Ingest", "PDFIngest", "mensaje")


@pytest.mark.parametrize(
    ("node_errors", "expected"),
    [
        (None, False),                         # el estado no tiene node_errors
        ({}, False),                           # el nodo resolvió su error con .pop()
        ({"Deduplicate": ""}, False),          # clave presente pero sin mensaje
        ({"Deduplicate": "FAILED"}, True),     # error pendiente
    ],
    ids=["sin_node_errors", "vacio", "mensaje_vacio", "error_pendiente"],
)
def test_has_unresolved_errors(node_errors, expected):
    """Solo cuenta como error pendiente una clave de node_errors con mensaje."""
    state = {} if node_errors is None else {"node_errors": node_errors}
    assert has_unresolved_errors(state) is expected


def test_finalize_completes_without_errors():
    """Sin finalización ni errores pendientes, el pipeline cierra en "completed"."""
    assert finalize_pipeline({"node_errors": {}}) == {"pipeline_status": "completed"}


def test_finalize_synthesizes_fatal_from_unresolved_errors():
    """
    Con errores pendientes y sin finalización (caso H1), el cierre sintetiza un fatal
    UNRESOLVED_NODE_ERROR con el nodo y la fase del primer error, e incluye todos los mensajes.
    """
    updates = finalize_pipeline({
        "node_errors": {"Deduplicate": "Job FAILED", "PreDedupSanitizer": "Lote en cuarentena"},
    })

    assert updates["pipeline_status"] == "failed"
    assert updates["termination"] == {
        "kind": "fatal",
        "code": "UNRESOLVED_NODE_ERROR",
        "phase": "CrosswalkDedup",
        "node": "Deduplicate",
        "message": "Deduplicate: Job FAILED; PreDedupSanitizer: Lote en cuarentena",
    }


@pytest.mark.parametrize(
    ("kind", "expected_status"),
    [("fatal", "failed"), ("human_abort", "failed"), ("empty_batch", "completed")],
)
def test_finalize_keeps_existing_termination(kind, expected_status):
    """
    Una finalización ya registrada por un nodo no se reescribe, aunque haya errores
    en node_errors; solo determina el estado final ("empty_batch" no es una falla).
    """
    termination = build_termination(kind, "TEST_CODE", "Export", "ImportToDspace", "mensaje")

    updates = finalize_pipeline({"termination": termination, "node_errors": {"Deduplicate": "FAILED"}})

    assert updates == {"pipeline_status": expected_status}


@pytest.mark.asyncio
async def test_phase_of_covers_every_subgraph_node():
    """
    Todo nodo de los subgrafos compilados tiene fase asignada en PHASE_OF, para que
    una finalización sintetizada nunca quede con phase="Unknown" al agregar un nodo nuevo.
    """
    expected_phase = {"Ingest": build_ingest_subgraph, "CrosswalkDedup": build_crosswalk_dedup_subgraph,
                      "Export": build_export_subgraph}

    for phase, build in expected_phase.items():
        subgraph = await build()
        for node in subgraph.nodes:
            if node.startswith("__"):
                continue
            assert PHASE_OF.get(node) == phase, f"'{node}' debería pertenecer a la fase '{phase}'"
