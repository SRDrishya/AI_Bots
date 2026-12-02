import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RECIPES_DIR", str(tmp_path / "recipes"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["app"] == "BhojanaMitra"


def test_home_page(client):
    # Serves the built React app, or a "build the UI" help page when it isn't built yet.
    response = client.get("/")
    assert response.status_code == 200
    assert "BhojanaMitra" in response.text


def test_unknown_api_route_is_404_not_the_page(client):
    assert client.get("/api/nothing").status_code == 404


def test_empty_library(client):
    assert client.get("/api/recipes").json() == []
    status = client.get("/api/library").json()
    assert status["files"] == []
    assert ".pdf" in status["supported"]


def test_unknown_recipe_is_404(client):
    assert client.get("/api/recipes/nothing-here").status_code == 404
    assert client.get("/api/recipes/..%2Fsecret").status_code == 404
