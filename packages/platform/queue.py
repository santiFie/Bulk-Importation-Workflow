"""
Instancia única de Procrastinate, compartida por la api (que encola) y el
worker (que ejecuta).

Las tablas de Procrastinate viven en el schema `procrastinate` (ver la
migración 0002), por eso su connector fija ese `search_path`.
"""

from __future__ import annotations

import procrastinate
from psycopg.conninfo import make_conninfo

from packages.platform.config import get_settings

PROCRASTINATE_SCHEMA = "procrastinate"

# Contrato entre quien encola (api) y quien ejecuta (worker). La api encola por
# nombre, sin importar el módulo de tareas (que en la fase 2 cargará el pipeline).
RUNS_QUEUE = "runs"
DIAGNOSTIC_TASK = "diagnostic_run"


def _connector() -> procrastinate.PsycopgConnector:
    conninfo = make_conninfo(
        get_settings().psycopg_conninfo,
        options=f"-c search_path={PROCRASTINATE_SCHEMA}",
    )
    return procrastinate.PsycopgConnector(conninfo=conninfo)


# `import_paths` le dice al worker dónde están registradas las tareas.
queue_app = procrastinate.App(connector=_connector(), import_paths=["apps.worker.tasks"])
