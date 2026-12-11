from fastapi.testclient import TestClient

from backend.app.main import app


client = TestClient(app)


def test_frontend_and_static_assets_are_served():
    page = client.get("/app/")

    assert page.status_code == 200
    assert '<div id="root"></div>' in page.text

    asset_links = [
        link
        for link in page.text.replace('"', "'").split("'")
        if link.startswith("/app/assets/")
    ]
    assert asset_links

    for asset_link in asset_links:
        assert client.get(asset_link).status_code == 200


def test_api_root_contract_is_preserved():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["status"] == "success"
