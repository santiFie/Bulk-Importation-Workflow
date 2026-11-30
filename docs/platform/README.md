# Plataforma web: documentación técnica

Documentación de la aplicación que envuelve al pipeline de importación: API HTTP, frontend Jinja, worker de jobs y base de datos. Es la **Fase 1 («plataforma base»)** del monorepo. Todavía no ejecuta el pipeline ni el agente: deja lista la infraestructura sobre la que se van a montar.

## Por dónde empezar

| Si querés... | Leé |
|---|---|
| Entender qué procesos hay y cómo se comunican | [arquitectura.md](arquitectura.md) |
| Levantar todo en tu máquina | [desarrollo.md](desarrollo.md) |
| Agregar o entender un endpoint | [api.md](api.md) |
| Agregar o entender una tarea de fondo | [worker.md](worker.md) |
| Entender cómo se sigue un run en vivo (SSE) | [runs-y-eventos.md](runs-y-eventos.md) |
| Login, sesiones, permisos, invitaciones | [auth-rbac.md](auth-rbac.md) |
| Agregar una página o un parcial HTMX | [web.md](web.md) |
| Crear una migración o mirar la base | [base-de-datos.md](base-de-datos.md) |
| Saber por qué se decidió algo | [../adr/](../adr/README.md) |

## Mapa del código

```
apps/
  api/        Proceso HTTP (FastAPI): API JSON en /api, SSE, middlewares, CLI
  web/        Templates Jinja, estáticos (HTMX vendorizado) y vistas HTML
  worker/     Proceso worker (Procrastinate): tareas de fondo
packages/
  platform/   Código compartido por api y worker: config, db, auth, rbac,
              runs (estado + eventos), auditoría, cola
core/         Pipeline de importación (sin cambios en esta fase)
```

`apps/web` no es un proceso aparte: el proceso `api` monta sus vistas y sirve sus estáticos.

## Estado por fases

| Fase | Contenido | Estado |
|---|---|---|
| 1. Plataforma base | Postgres, auth + RBAC, API, worker, web Jinja/HTMX, runs con SSE | ✅ esta rama |
| 2. Pipeline como run | `bulk_import_run` en el worker, checkpointer Postgres, bandeja HITL | Pendiente |
| 3. Capa de dominio | Funciones puras (crosswalk, dedup, enriquecimiento, SAF) separadas de los nodos | Pendiente |
| 4. Agente | Supervisor + subagentes, MCP propio, registro de tools con permisos, chat | Pendiente |
| 5. Consolidación | `core` → `packages/bulk_import`, `mcps` → `services/mcps`, S3 | Pendiente |

La justificación de este orden está en [ADR 0001](../adr/0001-monorepo-incremental.md).
