"""
Catálogo de permisos atómicos y roles de sistema.

Taxonomía (ver docs/platform/auth-rbac.md):
- `admin:*`    administración de la plataforma
- `runs:*`     ejecuciones en el worker
- `workflow:*` workflows de negocio (el pipeline de importación, fase 2)
- `hitl:*`     bandeja de aprobaciones (fase 2)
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

PERMISSIONS: dict[str, str] = {
    ADMIN_USERS_MANAGE: "Crear, invitar, desactivar usuarios y asignarles roles",
    ADMIN_ROLES_MANAGE: "Editar los permisos de cada rol",
    ADMIN_AUDIT_READ: "Consultar la bitácora de auditoría",
    RUNS_DIAGNOSTIC_RUN: "Lanzar runs de diagnóstico de la cola y el streaming",
    RUNS_VIEW_ALL: "Ver los runs de todos los usuarios (no solo los propios)",
}

# Roles creados por la migración de seed. `admin` recibe siempre todo el catálogo.
SYSTEM_ROLES: dict[str, tuple[str, list[str]]] = {
    "admin": ("Administración completa de la plataforma", list(PERMISSIONS)),
    "catalogador": ("Lanza y sigue sus propias ejecuciones", [RUNS_DIAGNOSTIC_RUN]),
    "revisor": ("Revisa ejecuciones de todo el equipo", [RUNS_VIEW_ALL]),
}
