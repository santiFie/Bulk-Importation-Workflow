"""Traducción del stream del grafo a eventos del run (apps/worker/pipeline_events.py, D12 y N1)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

from apps.worker.pipeline_events import (
    MAX_LOG_EVENTS_PER_SEGMENT,
    ROOT_PHASE,
    RunLogCollector,
    is_leaf_node,
    leaf_interrupt_ids,
    phase_of,
    progress_payload,
    root_interrupts,
)

STEPS = ["SetupWorkspace", "Deduplicate", "ImportToDspace", "FinalizePipeline"]


def test_subgraphs_are_not_reported_as_nodes():
    assert not is_leaf_node("CrosswalkDedupSubgraph")
    assert not is_leaf_node("__start__")
    assert is_leaf_node("Deduplicate")


def test_phase_is_the_innermost_known_subgraph():
    assert phase_of(()) == ROOT_PHASE
    assert phase_of(("IngestSubgraph:abc",)) == "Ingesta"
    assert phase_of(("CrosswalkDedupSubgraph:a", "EnrichmentSubgraph:b")) == "Enriquecimiento"


def test_progress_payload_has_step_and_never_the_state():
    payload = progress_payload(
        name="Deduplicate",
        namespace=("CrosswalkDedupSubgraph:a",),
        duration_ms=1234,
        result={"dedup_output_csv_path": "/data/x.csv", "node_errors": {}},
        step_names=STEPS,
    )
    assert payload["step"] == 2 and payload["total"] == 4
    assert payload["phase"] == "Crosswalk y deduplicación"
    assert payload["duration_ms"] == 1234
    assert "node_error" not in payload
    assert "/data/x.csv" not in str(payload)


def test_nodes_outside_pipeline_steps_have_no_step():
    payload = progress_payload(name="SeparatorRegexReview", namespace=(), duration_ms=5, result=None, step_names=STEPS)
    assert payload["step"] is None


def test_node_error_of_the_node_is_reported():
    payload = progress_payload(
        name="Deduplicate", namespace=(), duration_ms=1,
        result={"node_errors": {"Deduplicate": "fecha inválida", "Otro": "x"}}, step_names=STEPS,
    )
    assert payload["node_error"] == "fecha inválida"


def test_progress_payload_ignores_non_dict_result():
    payload = progress_payload(
        name="Deduplicate", namespace=(), duration_ms=1,
        result=["no-dict"], step_names=STEPS,
    )
    assert payload["step"] == 2
    assert "node_error" not in payload


def test_interrupts_are_taken_only_from_the_root_namespace():
    interrupt = SimpleNamespace(id="abc", value={"kind": "approve_import"})
    chunk = {"__interrupt__": (interrupt,)}
    assert root_interrupts(("ExportSubgraph:x",), chunk) == []
    assert root_interrupts((), chunk) == [interrupt]
    assert root_interrupts((), {"Deduplicate": {}}) == []


def test_leaf_interrupt_ids_ignores_stale_root_subgraph_interrupt():
    # Subgrafo que ya avanzó (sin interrupts hoja), aunque la tarea padre todavía muestre el viejo (N1)
    stale_root = SimpleNamespace(
        tasks=(
            SimpleNamespace(
                interrupts=(SimpleNamespace(id="old-id"),),
                state=SimpleNamespace(tasks=(SimpleNamespace(interrupts=(), state=None),)),
            ),
        )
    )
    assert leaf_interrupt_ids(stale_root) == []

    # Subgrafo realmente pausado en un HITL hoja
    paused = SimpleNamespace(
        tasks=(
            SimpleNamespace(
                interrupts=(SimpleNamespace(id="active-id"),),
                state=SimpleNamespace(
                    tasks=(SimpleNamespace(interrupts=(SimpleNamespace(id="active-id"),), state=None),)
                ),
            ),
        )
    )
    assert leaf_interrupt_ids(paused) == ["active-id"]


def test_log_collector_keeps_warnings_and_caps_the_volume():
    collector = RunLogCollector()
    logger = logging.getLogger("core.test_collector")
    logger.addHandler(collector)
    try:
        logger.info("no se copia")
        logger.warning("columna %s ausente", "issn")
        assert collector.drain() == [{"level": "WARNING", "logger": "core.test_collector", "message": "columna issn ausente"}]
        for i in range(MAX_LOG_EVENTS_PER_SEGMENT + 5):
            logger.error("error %d", i)
        assert len(collector.drain()) == MAX_LOG_EVENTS_PER_SEGMENT - 1
        assert collector.dropped == 6
    finally:
        logger.removeHandler(collector)
