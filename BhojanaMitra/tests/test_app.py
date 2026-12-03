import time

import pytest
from fastapi.testclient import TestClient

from app.config import FRONTEND_DIST
from app.main import app
from app.models import Ingredient, RecipeDraft, Step
from app.services.errors import AIError
from app.services.recipe_index import RecipeIndex
from tests.fakes import fake_embed


class FakeConverter:
    """Each line of a file is one recipe title; FAIL raises an AI error; NONE finds no recipe."""

    def __init__(self):
        self.fail = False

    async def __call__(self, path):
        text = path.read_text(encoding="utf-8")
        if self.fail or "FAIL" in text:
            raise AIError("Gemini quota / rate limit reached")   # internal detail, must not reach the page
        if "NONE" in text:
            return [], "fake-model"
        return [RecipeDraft(title=line.strip(), description=None, cuisine=None, diet="veg", tags=[], servings=2,
                            total_minutes=None, ingredients=[Ingredient(name="rice", quantity="1", unit="cup",
                                                                        note=None, optional=False)],
                            steps=[Step(text="Cook.", timer_minutes=10)], notes=None)
                for line in text.splitlines() if line.strip()], "fake-model"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RECIPES_DIR", str(tmp_path / "recipes"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SCAN_SECONDS", "3600")   # keep the folder watcher out of the way
    # Use the fake embedder instead of downloading the real model.
    monkeypatch.setattr("app.main.RecipeIndex", lambda data_dir: RecipeIndex(data_dir, embed=fake_embed))
    with TestClient(app) as test_client:
        library = app.state.library
        library.converter = FakeConverter()
        library.ai_ready = lambda: True
        test_client.recipes_dir = tmp_path / "recipes"
        yield test_client


def upload(client, *files):
    return client.post("/api/uploads", files=[("files", f) for f in files])


def wait_done(client, upload_id):
    for _ in range(100):
        view = client.get(f"/api/uploads/{upload_id}").json()
        if view["status"] != "reading":
            return view
        time.sleep(0.02)
    raise AssertionError("upload never finished")


def test_health(client):
    assert client.get("/api/health").json()["app"] == "BhojanaMitra"


def test_home_page(client):
    # Serves the built React app, or one line of plain text when the UI isn't built yet.
    # Page paths handled by React Router (/recipes) get the same app, so links and refreshes work.
    for path in ("/", "/recipes"):
        response = client.get(path)
        if (FRONTEND_DIST / "index.html").exists():
            assert response.status_code == 200 and '<div id="root">' in response.text
        else:
            assert response.status_code == 503 and "npm run build" in response.text


def test_upload_rules(client):
    rules = client.get("/api/uploads/rules").json()
    assert rules["types"][".pdf"] == 30 and rules["types"][".jpg"] == 5 and rules["types"][".txt"] == 1
    assert rules["max_files"] == 20


def test_unknown_routes_are_404(client):
    assert client.get("/api/nothing").status_code == 404
    assert client.get("/api/library").status_code == 404        # folder details are no longer exposed
    assert client.get("/api/recipes/nothing-here").status_code == 404
    assert client.get("/api/uploads/unknown").status_code == 404


def test_upload_saves_file_and_adds_recipe(client):
    result = upload(client, ("my rice.txt", b"Tomato Rice", "text/plain")).json()[0]
    assert result["file_name"] == "my rice.txt"
    view = wait_done(client, result["id"])
    assert view["status"] == "added"
    assert view["recipes"] == [{"id": "tomato-rice", "title": "Tomato Rice"}]
    assert (client.recipes_dir / "uploads" / "my-rice.txt").read_bytes() == b"Tomato Rice"


def test_recipes_hide_internal_details(client):
    wait_done(client, upload(client, ("rice.txt", b"Tomato Rice", "text/plain")).json()[0]["id"])
    recipe = client.get("/api/recipes").json()[0]
    assert recipe["title"] == "Tomato Rice"
    for internal in ("source_file", "converted_by", "converted_at"):
        assert internal not in recipe
    assert (recipe["time_minutes"], recipe["time_source"]) == (10, "steps")   # one 10-minute step
    assert "source_file" not in client.get("/api/recipes/tomato-rice").json()


def test_several_files_in_one_upload(client):
    results = upload(client, ("a.txt", b"Lemon Rice", "text/plain"), ("b.md", b"Sambar", "text/markdown")).json()
    titles = [wait_done(client, r["id"])["recipes"][0]["title"] for r in results]
    assert titles == ["Lemon Rice", "Sambar"]


def test_unsupported_or_empty_files_are_rejected(client):
    results = upload(client, ("notes.docx", b"x", "application/octet-stream"),
                     ("empty.txt", b"", "text/plain")).json()
    assert [(r["status"], r["reason"]) for r in results] == [("rejected", "unsupported_type"), ("rejected", "empty")]
    assert not (client.recipes_dir / "uploads").exists()


def test_same_file_twice_is_stored_once(client):
    first = upload(client, ("rice.txt", b"Tomato Rice", "text/plain")).json()[0]
    wait_done(client, first["id"])
    second = upload(client, ("copy of rice.txt", b"Tomato Rice", "text/plain")).json()[0]
    assert wait_done(client, second["id"])["recipes"] == [{"id": "tomato-rice", "title": "Tomato Rice"}]
    assert len(list((client.recipes_dir / "uploads").iterdir())) == 1


def test_same_name_different_content_gets_its_own_file(client):
    wait_done(client, upload(client, ("rice.txt", b"Tomato Rice", "text/plain")).json()[0]["id"])
    wait_done(client, upload(client, ("rice.txt", b"Lemon Rice", "text/plain")).json()[0]["id"])
    assert sorted(p.name for p in (client.recipes_dir / "uploads").iterdir()) == ["rice-2.txt", "rice.txt"]


def test_failure_shows_friendly_message_and_retry_works(client):
    converter = app.state.library.converter
    converter.fail = True
    result = upload(client, ("rice.txt", b"Tomato Rice", "text/plain")).json()[0]
    view = wait_done(client, result["id"])
    assert (view["status"], view["reason"]) == ("failed", "read_failed")
    assert "Gemini" not in str(view)   # the real AI error stays in the server log

    converter.fail = False
    client.post(f"/api/uploads/{result['id']}/retry")
    assert wait_done(client, result["id"])["status"] == "added"


def test_search_endpoint(client):
    wait_done(client, upload(client, ("rice.txt", b"Tomato Rice\nLemon Rice", "text/plain")).json()[0]["id"])

    dish = client.get("/api/search", params={"terms": ["tomato rice"]}).json()
    assert dish["mode"] == "dish"
    assert [r["recipe"]["title"] for r in dish["results"]] == ["Tomato Rice"]
    assert "source_file" not in dish["results"][0]["recipe"]
    assert dish["results"][0]["checked"] is False

    ingredients = client.get("/api/search", params={"terms": ["Rice", "onion"]}).json()
    assert ingredients["mode"] == "ingredients"
    assert {r["recipe"]["title"] for r in ingredients["results"]} == {"Tomato Rice", "Lemon Rice"}
    assert ingredients["results"][0]["can_make"] is True

    assert client.get("/api/search", params={"terms": ["chocolate"]}).json() == {"mode": "none", "results": []}
    assert client.get("/api/search").json() == {"mode": "none", "results": []}


def test_file_without_recipe(client):
    view = wait_done(client, upload(client, ("list.txt", b"NONE", "text/plain")).json()[0]["id"])
    assert view["status"] == "no_recipe"


def test_too_big_file_reports_the_limit(client):
    result = upload(client, ("huge.txt", b"x" * (1024 * 1024 + 1), "text/plain")).json()[0]
    assert (result["status"], result["reason"], result["limit_mb"]) == ("rejected", "too_big", 1)
