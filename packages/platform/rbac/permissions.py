"""
Catálogo de permisos atómicos y roles de sistema.

Taxonomía (ver docs/platform/auth-rbac.md):
- `admin:*`    administración de la plataforma
- `runs:*`     ejecuciones en el worker
- `workflow:*` workflows de negocio (el pipeline de importación)
- `hitl:*`     bandeja de aprobaciones: un permiso por tipo de HITL
- `tool:*`     tools del agente (fase 4)

Agregar un permiso: sumarlo acá y crear una migración Alembic que llame a
`seed_permissions()` (es idempotente). El código siempre chequea códigos de
permiso, nunca nombres de rol.
"""

from __future__ import annotations

ADMIN_USERS_MANAGE = "admin:users.manage"
ADMIN_ROLES_MANAGE = "admin:roles.manage"
ADMIN_AUDIT_READ = "admin:audit.read"
RUNS_DIAGNOSTIC_RUN = "runs:diagnostic.run"
RUNS_VIEW_ALL = "runs:view_all"
WORKFLOW_BULK_IMPORT_RUN = "workflow:bulk_import.run"
HITL_VALIDATE_REGEX = "hitl:validate_regex"
HITL_DEDUP_REVIEW = "hitl:dedup_review"
HITL_DSPACE_TARGET = "hitl:dspace_target"
HITL_APPROVE_IMPORT = "hitl:approve_import"

HITL_PERMISSIONS = [HITL_VALIDATE_REGEX, HITL_DEDUP_REVIEW, HITL_DSPACE_TARGET, HITL_APPROVE_IMPORT]

PERMISSIONS: dict[str, str] = {
    ADMIN_USERS_MANAGE: "Crear, invitar, desactivar usuarios y asignarles roles",
    ADMIN_ROLES_MANAGE: "Editar los permisos de cada rol",
    ADMIN_AUDIT_READ: "Consultar la bitácora de auditoría",
    RUNS_DIAGNOSTIC_RUN: "Lanzar runs de diagnóstico de la cola y el streaming",
    RUNS_VIEW_ALL: "Ver los runs de todos los usuarios (no solo los propios)",
    WORKFLOW_BULK_IMPORT_RUN: "Lanzar importaciones masivas a SEDICI",
    HITL_VALIDATE_REGEX: "Revisar el regex del separador del crosswalk de origen",
    HITL_DEDUP_REVIEW: "Resolver errores de la deduplicación (propuesta o CSV corregido)",
    HITL_DSPACE_TARGET: "Revisar el destino en DSpace (credenciales o colección)",
    HITL_APPROVE_IMPORT: "Aprobar la importación definitiva a DSpace",
}

# Roles creados por la migración de seed. `admin` recibe siempre todo el catálogo.
SYSTEM_ROLES: dict[str, tuple[str, list[str]]] = {
    "admin": ("Administración completa de la plataforma", list(PERMISSIONS)),
    "catalogador": (
        "Lanza y sigue sus propias importaciones y resuelve sus HITL",
        [RUNS_DIAGNOSTIC_RUN, WORKFLOW_BULK_IMPORT_RUN, *HITL_PERMISSIONS],
    ),
    "revisor": ("Revisa ejecuciones de todo el equipo y resuelve sus HITL", [RUNS_VIEW_ALL, *HITL_PERMISSIONS]),
}
