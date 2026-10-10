import pytest
from fastapi.testclient import TestClient

from alaka.api.main import create_app
from alaka.core.config import Config


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text('<!doctype html><div id="root"></div><script type="module" src="/assets/index-abc.js"></script>')
    (d / "assets" / "index-abc.js").write_text("console.log('app')")
    return d


def client(dist, **kw):
    return TestClient(create_app(Config(**kw), web_dist=dist), base_url="https://alaka.hariharan.uk", raise_server_exceptions=False)


@pytest.mark.parametrize("path", ["/", "/spending", "/net-worth", "/budgets", "/review", "/some/deep/client/route"])
def test_client_routes_get_the_app(dist, path):
    r = client(dist).get(path)
    assert r.status_code == 200 and 'id="root"' in r.text and r.headers["content-type"].startswith("text/html")


def test_index_is_never_cached_so_a_new_deploy_is_picked_up(dist):
    assert client(dist).get("/").headers["cache-control"] == "no-cache"


def test_hashed_assets_are_served_and_cached_forever(dist):
    r = client(dist).get("/assets/index-abc.js")
    assert r.status_code == 200 and "console.log" in r.text
    assert "immutable" in r.headers["cache-control"] and "max-age=31536000" in r.headers["cache-control"]


def test_unknown_api_paths_404_as_json_not_html(dist):
    from alaka.api import deps
    app = create_app(Config(), web_dist=dist)
    app.dependency_overrides[deps.get_current_user_id] = lambda: 1     # sign-in is tested in test_auth.py; this is about routing
    c = TestClient(app, base_url="https://alaka.hariharan.uk", raise_server_exceptions=False)
    r = c.get("/api/does-not-exist")
    assert r.status_code == 404 and "root" not in r.text
    assert c.get("/api/health").json() == {"ok": True}


def test_missing_asset_is_a_404_not_the_app(dist):
    assert client(dist).get("/assets/nope.js").status_code == 404


def test_server_rendered_pages_and_static_files_still_win(dist):
    c = client(dist)
    assert "Connect accounts" in c.get("/link").text and "Connect accounts" in c.get("/oauth-return").text
    assert c.get("/static/link.js").status_code == 200


def test_post_to_a_client_route_is_not_swallowed(dist):
    assert client(dist, env="local").post("/spending").status_code in (404, 405)


def test_path_traversal_cannot_read_files_outside_dist(dist, tmp_path):
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    for p in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt"):
        r = client(dist).get(p)
        assert "TOP SECRET" not in r.text


def test_security_headers_apply_to_the_app_shell_too(dist):
    h = client(dist, env="production").get("/").headers
    assert "content-security-policy" in h and h["x-frame-options"] == "DENY" and h["strict-transport-security"] == "max-age=31536000"


def test_without_a_build_the_api_still_works_and_other_paths_404(tmp_path):
    c = client(tmp_path / "missing")
    assert c.get("/api/health").status_code == 200 and c.get("/").status_code == 404


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"])
def test_reserved_server_paths_404_in_production_rather_than_returning_the_app(dist, path):
    r = client(dist, env="production").get(path)
    assert r.status_code == 404 and "root" not in r.text


@pytest.fixture
def pwa_dist(dist):
    (dist / "sw.js").write_text("self.addEventListener('fetch', () => {})")
    (dist / "manifest.webmanifest").write_text('{"name": "alaka"}')
    (dist / "icons").mkdir()
    (dist / "icons" / "icon-192.png").write_bytes(b"\x89PNG fake")
    return dist


@pytest.mark.parametrize("path, media", [("/sw.js", "text/javascript"), ("/manifest.webmanifest", "application/manifest+json"),
                                         ("/icons/icon-192.png", "image/png")])
def test_installable_app_files_are_served_as_themselves_and_always_revalidated(pwa_dist, path, media):
    r = client(pwa_dist).get(path)
    assert r.status_code == 200 and r.headers["content-type"].startswith(media) and 'id="root"' not in r.text
    assert r.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/sw.js", "/manifest.webmanifest", "/icons/missing.png"])
def test_missing_installable_app_files_404_instead_of_returning_the_app_page(dist, path):
    assert client(dist).get(path).status_code == 404


@pytest.mark.parametrize("path", ["/icons/../index.html", "/icons/sub/icon.png", "/icons/icon-192.txt"])
def test_only_flat_png_icons_are_served_from_the_icons_folder(pwa_dist, path):
    r = client(pwa_dist).get(path)
    assert r.status_code in (200, 404) and not r.headers["content-type"].startswith("image/")
