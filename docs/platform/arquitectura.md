# Arquitectura de la plataforma

[← Índice](README.md)

## 1. Resumen

La plataforma es un **monolito modular con dos procesos**: un solo código base del que salen dos procesos con responsabilidades distintas. Los dos comparten PostgreSQL:

| Proceso | Qué hace | Qué NO hace | Entrada |
|---|---|---|---|
| **api** | Atiende HTTP: páginas Jinja, API JSON, streams SSE. Valida sesión y permisos. Encola jobs. | No ejecuta trabajo largo. Un request nunca espera a que termine un run. | `apps/api/main.py` |
| **worker** | Toma jobs de la cola y los ejecuta (hoy el diagnóstico, en la fase 2 el pipeline). Escribe el estado y los eventos del run. | No atiende HTTP ni tiene puertos abiertos. | `apps/worker/main.py` |
| **postgres** | Guarda los datos de la app, la cola de jobs y, a partir de la fase 2, los checkpoints de LangGraph. También es el canal de señalización (`LISTEN/NOTIFY`). | — | `docker-compose.platform.yml` |

```mermaid
graph LR
  B[Navegador<br/>Jinja + HTMX] -- "HTML / form POST<br/>cookie de sesión" --> API
  B -- "SSE (EventSource)" --> API
  C[Cliente JSON<br/>curl, scripts] -- "/api/* + Origin" --> API

  subgraph "Proceso api (FastAPI)"
    API[routers JSON<br/>vistas web<br/>SSE]
  end
  subgraph "Proceso worker (Procrastinate)"
    W[tareas<br/>diagnostic_run]
  end

  API -- "INSERT job (defer)" --> PG[(PostgreSQL<br/>app · procrastinate)]
  PG -- "NOTIFY job nuevo" --> W
  W -- "UPDATE runs / INSERT run_events<br/>+ NOTIFY run_events" --> PG
  PG -- "NOTIFY run_events" --> API
```

**Regla central:** la `api` y el `worker` **no se hablan directamente**. Toda la coordinación pasa por la base:

- La **cola de Procrastinate** lleva el pedido de trabajo de la api al worker.
- Las tablas **`runs` y `run_events`** llevan el resultado y el progreso del worker a la api.
- **`LISTEN/NOTIFY`** es el timbre que avisa a los dos lados que hay novedades, así no hace falta hacer polling.

Esto permite reiniciar la `api` (por un deploy) sin cortar los runs en curso, y sumar réplicas del `worker` sin tocar la `api`.

## 2. Capas del código

```mermaid
graph TD
  subgraph apps
    WEB[apps/web/views<br/>HTML]
    ROUTES[apps/api/routes<br/>JSON]
    FLOWS[apps/api/flows.py<br/>casos de uso]
    SSE[apps/api/sse.py]
    TASKS[apps/worker/tasks.py]
  end
  subgraph packages/platform
    AUTH[auth]
    RBAC[rbac]
    RUNS[runs]
    AUDIT[audit]
    QUEUE[queue]
    DB[db: modelos + migraciones]
  end
  WEB --> FLOWS
  ROUTES --> FLOWS
  WEB --> SSE
  ROUTES --> SSE
  FLOWS --> AUTH & RBAC & RUNS & AUDIT & QUEUE
  SSE --> RUNS
  TASKS --> RUNS & AUTH & QUEUE
  AUTH & RBAC & RUNS & AUDIT --> DB
```

| Capa | Responsabilidad | Ejemplo |
|---|---|---|
| **Vistas web** (`apps/web/views`) | Traducen formularios a llamadas a flujos y renderizan templates. | `POST /runs/diagnostic` → `flows.launch_diagnostic` → redirección 303 |
| **Routers JSON** (`apps/api/routes`) | Traducen JSON a llamadas a flujos y devuelven modelos Pydantic. | `POST /api/runs/diagnostic` → `flows.launch_diagnostic` → 202 + `RunOut` |
| **Flujos** (`apps/api/flows.py`) | Casos de uso. Validan, llaman a los servicios, auditan y hacen `commit`. Tanto la web como la API los usan, así que se comportan igual. | `create_user_with_invite`, `login`, `launch_diagnostic` |
| **Servicios** (`packages/platform/*/service.py`) | Operaciones sobre la base. No hacen commit y no saben nada de HTTP. | `runs.append_event`, `auth.resolve_session` |
| **Modelos** (`packages/platform/db/models`) | Tablas SQLAlchemy del schema `app`. | `User`, `Run`, `RunEvent` |

La dependencia siempre apunta hacia abajo: `packages/platform` no importa nada de `apps/`.

## 3. Ciclo de vida de un run (vista general)

```mermaid
sequenceDiagram
  autonumber
  participant B as Navegador
  participant A as api
  participant DB as PostgreSQL
  participant W as worker

  B->>A: POST /runs/diagnostic (cookie)
  A->>DB: valida sesión + permiso runs:diagnostic.run
  A->>DB: INSERT runs (queued) + run_events(status) ; COMMIT
  A->>DB: INSERT procrastinate_jobs (defer) → NOTIFY
  A-->>B: 303 → /runs/{id}
  B->>A: GET /runs/{id} (HTML con los eventos actuales)
  B->>A: GET /runs/{id}/stream?after=N (SSE)
  A->>DB: LISTEN run_events
  DB-->>W: NOTIFY: hay un job
  W->>DB: toma el job (FOR UPDATE SKIP LOCKED)
  loop cada paso
    W->>DB: INSERT run_events + NOTIFY ; COMMIT
    DB-->>A: NOTIFY run_events (run_id)
    A->>DB: SELECT eventos con id > cursor
    A-->>B: event: run-event / run-progress (HTML)
  end
  W->>DB: UPDATE runs (succeeded) + evento final ; COMMIT
  A-->>B: event: close → la página se recarga una vez
```

El detalle de cada paso está en [worker.md](worker.md) y [runs-y-eventos.md](runs-y-eventos.md).

## 4. Frontera con el pipeline (`core/`)

En esta fase la plataforma **no importa nada de `core/`**, y `core/` no cambió. El pipeline sigue corriendo como antes (`make up` + `langgraph dev`). En la fase 2:

- El worker suma una tarea `bulk_import_run` que compila el grafo de `core.graph` con un checkpointer de Postgres y traduce su streaming a `run_events`.
- Los `interrupt()` del pipeline (contrato `HitlRequest` de `core/utils/hitl.py`) dejan el run en `waiting_approval` y crean una fila en una tabla `approval_requests`. La web los muestra como formularios.
- El `CurrentUser` llega a los nodos por el *runtime context* de LangGraph, nunca por el `State`.

El estado `waiting_approval` y la columna `runs.thread_id` ya existen pensando en esa fase.

## 5. Decisiones relacionadas

- [ADR 0001: monorepo incremental](../adr/0001-monorepo-incremental.md)
- [ADR 0002: Jinja + HTMX](../adr/0002-jinja-htmx.md)
- [ADR 0003: Procrastinate como cola](../adr/0003-procrastinate.md)
- [ADR 0004: sesiones opacas en Postgres](../adr/0004-sesiones-postgres.md)
- Análisis previo (local, fuera del control de versiones): `docs/architecture/`.
