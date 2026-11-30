"""
Páginas Jinja y manejo de errores HTML vs. JSON, sin base de datos.

Solo se prueban vistas que no consultan la base; las que sí lo hacen se
cubren en tests/integration/platform.
"""

import pytest

from apps.web.views.common import safe_next
from packages.platform.rbac.permissions import ADMIN_USERS_MANAGE

pytestmark = pytest.mark.unit

HTML = {"Accept": "text/html"}


def test_login_page_renders(client):
    response = client.get("/login?next=/runs", headers=HTML)
    assert response.status_code == 200
    assert 'name="next" value="/runs"' in response.text
    assert "htmx-2.0.11.min.js" in response.text


def test_login_page_redirects_when_already_logged_in(client, login_as, make_user):
    login_as(make_user())
    response = client.get("/login?next=/runs", headers=HTML)
    assert response.status_code == 303
    assert response.headers["location"] == "/runs"


def test_protected_page_redirects_to_login(client):
    response = client.get("/runs", headers=HTML)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=/runs"


def test_protected_page_with_htmx_uses_hx_redirect(client):
    response = client.get("/runs", headers={**HTML, "HX-Request": "true"})
    assert response.status_code == 204
    assert response.headers["HX-Redirect"] == "/login?next=/runs"


def test_api_returns_json_401(client):
    response = client.get("/api/auth/me", headers=HTML)
    assert response.status_code == 401
    assert response.json() == {"detail": "No autenticado"}


def test_page_without_permission_renders_403(client, login_as, make_user):
    login_as(make_user())
    response = client.get("/admin/users", headers=HTML)
    assert response.status_code == 403
    assert "No tenés permiso" in response.text


def test_unknown_page_renders_404(client, login_as, make_user):
    login_as(make_user())
    response = client.get("/no-existe", headers=HTML)
    assert response.status_code == 404
    assert "No encontramos" in response.text


def test_navigation_shows_only_allowed_sections(client, login_as, make_user):
    login_as(make_user())
    page = client.get("/account/password", headers=HTML).text
    assert 'href="/admin/users"' not in page

    login_as(make_user(ADMIN_USERS_MANAGE))
    page = client.get("/account/password", headers=HTML).text
    assert 'href="/admin/users"' in page


def test_api_me_returns_permissions(client, login_as, make_user):
    login_as(make_user("runs:view_all", roles=("revisor",)))
    body = client.get("/api/auth/me").json()
    assert body["roles"] == ["revisor"]
    assert body["permissions"] == ["runs:view_all"]


def test_static_vendor_files_are_served(client):
    assert client.get("/static/vendor/htmx-2.0.11.min.js").status_code == 200
    assert client.get("/static/vendor/htmx-ext-sse-2.2.4.js").status_code == 200


@pytest.mark.parametrize(
    "value, expected",
    [
        ("/runs", "/runs"),
        ("/runs?x=1", "/runs?x=1"),
        ("//evil.test", "/"),
        ("https://evil.test", "/"),
        ("/\\evil.test", "/"),
        (None, "/"),
        ("", "/"),
    ],
)
def test_safe_next_only_allows_local_paths(value, expected):
    assert safe_next(value) == expected
