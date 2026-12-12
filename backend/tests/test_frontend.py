import shutil

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.main import (
    BACKEND_STATIC,
    _mount_frontend,
    app,
)


client = TestClient(app)


def _frontend_test_app(frontend_dist, backend_static):
    test_app = FastAPI()
    _mount_frontend(test_app, frontend_dist, backend_static)
    return TestClient(test_app)


def test_frontend_fallback_is_served_without_build(tmp_path):
    frontend_dist = tmp_path / "dist"
    backend_static = tmp_path / "fallback"
    shutil.copytree(BACKEND_STATIC, backend_static)
    test_client = _frontend_test_app(frontend_dist, backend_static)

    page = test_client.get("/app/")
    assert page.status_code == 200
    assert "Framework-free app shell" in page.text
    assert "<title>GraphSheet AI</title>" in page.text
    assert '<div id="root"></div>' not in page.text
    assert "/assets/" not in page.text


def test_built_frontend_and_static_assets_are_served(tmp_path):
    frontend_dist = tmp_path / "dist"
    assets = frontend_dist / "assets"
    assets.mkdir(parents=True)
    (frontend_dist / "index.html").write_text(
        '<html><body><div id="root"></div>'
        '<script type="module" src="/assets/app.js"></script></body></html>',
        encoding="utf-8",
    )
    (assets / "app.js").write_text("document.body.dataset.ready = 'true';", encoding="utf-8")
    test_client = _frontend_test_app(frontend_dist, BACKEND_STATIC)

    page = test_client.get("/app/")
    assert page.status_code == 200
    assert '<div id="root"></div>' in page.text

    asset_links = [
        link
        for link in page.text.replace('"', "'").split("'")
        if link.startswith("/assets/")
    ]
    assert asset_links == ["/assets/app.js"]

    for asset_link in asset_links:
        asset = test_client.get(asset_link)
        assert asset.status_code == 200
        assert "document.body.dataset.ready" in asset.text


def test_api_root_contract_is_preserved():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["status"] == "success"
