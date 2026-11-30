"""Catálogo de permisos, roles de sistema y `require_permission`."""

import re

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from packages.platform.auth.dependencies import get_optional_user, require_permission
from packages.platform.rbac.permissions import PERMISSIONS, SYSTEM_ROLES

pytestmark = pytest.mark.unit

CODE_PATTERN = re.compile(r"^(admin|runs|workflow|hitl|tool):[a-z_]+(\.[a-z_]+)*$")


def test_permission_codes_follow_the_taxonomy():
    for code in PERMISSIONS:
        assert CODE_PATTERN.match(code), code


def test_admin_role_has_every_permission_and_roles_only_use_known_codes():
    assert set(SYSTEM_ROLES["admin"][1]) == set(PERMISSIONS)
    for _, codes in SYSTEM_ROLES.values():
        assert set(codes) <= set(PERMISSIONS)


@pytest.fixture
def guarded_app() -> FastAPI:
    app = FastAPI()

    @app.get("/guarded")
    def guarded(user=Depends(require_permission("runs:view_all"))):
        return {"email": user.email}

    return app


def test_require_permission_without_session_returns_401(guarded_app):
    guarded_app.dependency_overrides[get_optional_user] = lambda: None
    assert TestClient(guarded_app).get("/guarded").status_code == 401


def test_require_permission_without_the_permission_returns_403(guarded_app, make_user):
    # Tener un rol llamado "admin" no alcanza: se chequean permisos, no nombres de rol.
    guarded_app.dependency_overrides[get_optional_user] = lambda: make_user("runs:diagnostic.run", roles=("admin",))
    assert TestClient(guarded_app).get("/guarded").status_code == 403


def test_require_permission_with_the_permission_passes(guarded_app, make_user):
    guarded_app.dependency_overrides[get_optional_user] = lambda: make_user("runs:view_all")
    assert TestClient(guarded_app).get("/guarded").status_code == 200
