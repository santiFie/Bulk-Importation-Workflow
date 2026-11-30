# Pruebas Unitarias de la Plataforma — `tests/unit/platform/`

[← Volver a Pruebas Unitarias](../README.md)

---

## 🎯 Propósito

Verifican la plataforma web (`apps/` + `packages/platform/`) **sin base de datos, sin Docker y sin red**. La app FastAPI se crea con `create_app()` y se ejercita con `TestClient`, sin ejecutar su `lifespan`: no se abre el pool de Procrastinate. La sesión de base y el usuario actual se reemplazan con `app.dependency_overrides`. Si una vista intenta usar la base, el test falla con un mensaje explícito.

## 🔍 Qué se evalúa

| Archivo | Qué cubre |
|---|---|
| `test_passwords.py` | Hash Argon2id, verificación *dummy* cuando la cuenta no existe, política de contraseñas, tokens opacos y su SHA-256 |
| `test_throttle.py` | Límite de intentos de login por IP (ventana de 60 s) y bloqueo exponencial por cuenta |
| `test_origin_middleware.py` | Protección CSRF: las requests mutantes exigen `Origin`/`Referer` permitido; las seguras pasan |
| `test_sse.py` | Formato de mensajes SSE (multilínea, `id`, `event`) y cálculo del cursor de replay |
| `test_permissions.py` | Taxonomía del catálogo de permisos, roles de sistema y `require_permission` (401/403/200; se chequean permisos, no nombres de rol) |
| `test_web_pages.py` | Páginas Jinja: login, redirección a `/login` (también con HTMX), errores HTML vs. JSON, navegación según permisos, estáticos vendorizados y `safe_next` contra redirecciones abiertas |

## 🧩 Fixtures (`conftest.py`)

- `app` / `client`: la app sin base de datos y un `TestClient` que manda el header `Origin` permitido y no sigue redirecciones.
- `make_user(*permisos, roles=())`: crea un `CurrentUser`.
- `login_as(usuario | None)`: simula la sesión. Igual que en producción, deja el usuario en `request.state`, de donde lo leen los templates.

## 🚀 Cómo ejecutar

```bash
pytest tests/unit/platform -q
```

La documentación de la plataforma está en `docs/platform/` del repositorio.
