import time

import pytest
from fastapi.testclient import TestClient

from app.config import FRONTEND_DIST
from app.main import app
from app.models import Ingredient, RecipeDraft, Step
from app.services.auth import Authenticator
from app.services.errors import AIError
from app.services.libraries import Libraries
from tests.fakes import fake_embed

# Fake Firebase: these tokens sign in these people.
TOKENS = {
    "alice-token": {"sub": "alice", "name": "Alice", "email": "alice@example.com", "exp": time.time() + 3600},
    "bob-token": {"sub": "bob", "phone_number": "+919800000000", "exp": time.time() + 3600},
}
ALICE = {"Authorization": "Bearer alice-token"}
BOB = {"Authorization": "Bearer bob-token"}


def fake_verifier(token):
    if token not in TOKENS:
        raise ValueError("bad token")
    return TOKENS[token]


class FakeConverter:
    """Each line of a file is one recipe title; FAIL raises an AI error; NONE finds no recipe."""

    def __init__(self):
        self.fail = False

    @staticmethod
    def diet(title):
        lower = title.lower()
        return "non-veg" if "chicken" in lower else "egg" if "egg" in lower else "vegan" if "vegan" in lower else "veg"

    async def __call__(self, path):
        text = path.read_text(encoding="utf-8")
        if self.fail or "FAIL" in text:
            raise AIError("Gemini quota / rate limit reached")   # internal detail, must not reach the page
        if "NONE" in text:
            return [], "fake-model"
        return [RecipeDraft(title=line.strip(), description=None, cuisine=None, diet=self.diet(line), tags=[], servings=2,
                            total_minutes=None, ingredients=[Ingredient(name="rice", quantity="1", unit="cup",
                                                                        note=None, optional=False)],
                            steps=[Step(text="Cook.", timer_minutes=10)], notes=None)
                for line in text.splitlines() if line.strip()], "fake-model"


def make_client(tmp_path, monkeypatch, verifier=fake_verifier):
    monkeypatch.setenv("RECIPES_DIR", str(tmp_path / "recipes"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SCAN_SECONDS", "3600")   # keep the folder watcher out of the way
    converter = FakeConverter()
    monkeypatch.setattr("app.main.make_authenticator", lambda settings: Authenticator(verifier))
    monkeypatch.setattr("app.main.make_tip_writer", lambda settings: None)   # no AI calls in tests
    monkeypatch.setattr("app.main.make_answerer", lambda settings: None)
    monkeypatch.setattr("app.main.make_dish_writer", lambda settings: None)
    monkeypatch.setattr("app.main.make_libraries", lambda settings: Libraries(
        tmp_path / "recipes", tmp_path / "data", fake_embed, converter=converter, ai_ready=lambda: True))
    client = TestClient(app)
    client.converter = converter
    client.recipes_dir = tmp_path / "recipes"
    return client


@pytest.fixture
def client(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as test_client:
        yield test_client


def upload(client, *files, visibility="private", headers=ALICE):
    return client.post("/api/uploads", files=[("files", f) for f in files], data={"visibility": visibility},
                       headers=headers)


def wait_done(client, upload_id, headers=ALICE):
    for _ in range(100):
        view = client.get(f"/api/uploads/{upload_id}", headers=headers).json()
        if view["status"] != "reading":
            return view
        time.sleep(0.02)
    raise AssertionError("upload never finished")


def add(client, name, text, visibility="private", headers=ALICE):
    result = upload(client, (name, text.encode(), "text/plain"), visibility=visibility, headers=headers).json()[0]
    return wait_done(client, result["id"], headers)


def titles(client, headers=ALICE):
    return [(r["title"], r["library"]) for r in client.get("/api/recipes", headers=headers).json()]


# ---------- basics ----------

def test_health_needs_no_sign_in(client):
    assert client.get("/api/health").json()["app"] == "BhojanaMitra"


def test_pages_are_served(client):
    # Page paths handled by React Router (/login, /recipes) get the same app, so links and refreshes work.
    for path in ("/", "/login", "/recipes", "/browse", "/review", "/cook/shared/tomato-rice"):
        response = client.get(path)
        if (FRONTEND_DIST / "index.html").exists():
            assert response.status_code == 200 and '<div id="root">' in response.text
        else:
            assert response.status_code == 503 and "npm run build" in response.text


def test_unknown_routes_are_404(client):
    assert client.get("/api/nothing").status_code == 404
    assert client.get("/api/library").status_code == 404        # folder details are not exposed
    assert client.get("/api/recipes/shared/nothing-here", headers=ALICE).status_code == 404
    assert client.get("/api/uploads/unknown", headers=ALICE).status_code == 404


def test_upload_rules(client):
    rules = client.get("/api/uploads/rules").json()
    assert rules["types"][".pdf"] == 30 and rules["types"][".jpg"] == 5 and rules["types"][".txt"] == 1
    assert rules["max_files"] == 20 and rules["visibility"] == ["private", "shared"]


# ---------- sign-in ----------

def test_api_needs_sign_in(client):
    for method, path in (("get", "/api/recipes"), ("get", "/api/search"), ("get", "/api/me"),
                         ("post", "/api/uploads")):
        response = getattr(client, method)(path)
        assert response.status_code == 401 and response.json()["detail"] == {"reason": "not_signed_in"}
    bad = client.get("/api/recipes", headers={"Authorization": "Bearer forged"})
    assert bad.status_code == 401


def test_me(client):
    assert client.get("/api/me", headers=ALICE).json() == {"name": "Alice", "email": "alice@example.com", "phone": None,
                                                         "is_admin": False}
    assert client.get("/api/me", headers=BOB).json()["phone"] == "+919800000000"


def test_sign_in_not_set_up(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch, verifier=None) as client:
        response = client.get("/api/recipes", headers=ALICE)
        assert response.status_code == 503 and response.json()["detail"] == {"reason": "sign_in_unavailable"}


# ---------- shared and private libraries ----------

def test_private_recipes_are_only_for_their_owner(client):
    add(client, "rice.txt", "Tomato Rice", visibility="private")
    assert titles(client, ALICE) == [("Tomato Rice", "mine")]
    assert titles(client, BOB) == []
    assert client.get("/api/recipes/mine/tomato-rice", headers=BOB).status_code == 404
    assert (client.recipes_dir / "users" / "alice" / "uploads" / "rice.txt").is_file()


def test_shared_recipes_are_for_everyone(client):
    add(client, "sambar.txt", "Drumstick Sambar", visibility="shared")
    assert titles(client, ALICE) == [("Drumstick Sambar", "shared")]   # in My recipes: she shared it
    assert titles(client, BOB) == []                                  # Bob finds it by searching
    found = client.get("/api/search", params={"terms": ["sambar"]}, headers=BOB).json()["results"]
    assert [r["recipe"]["title"] for r in found] == ["Drumstick Sambar"]
    assert (client.recipes_dir / "shared" / "uploads" / "sambar.txt").is_file()
    # who shared it is only told to them, as added_by_me
    alice_view = client.get("/api/recipes/shared/drumstick-sambar", headers=ALICE).json()
    bob_view = client.get("/api/recipes/shared/drumstick-sambar", headers=BOB).json()
    assert alice_view["added_by_me"] is True and bob_view["added_by_me"] is False
    assert "uploaded_by" not in bob_view and "source_file" not in bob_view


def test_same_recipe_name_in_both_libraries(client):
    add(client, "a.txt", "Tomato Rice", visibility="shared")
    add(client, "b.txt", "Tomato Rice", visibility="private")
    assert titles(client, ALICE) == [("Tomato Rice", "shared"), ("Tomato Rice", "mine")]
    results = client.get("/api/search", params={"terms": ["tomato rice"]}, headers=ALICE).json()["results"]
    assert sorted(r["recipe"]["library"] for r in results) == ["mine", "shared"]


def test_search_covers_shared_and_own_but_not_others(client):
    add(client, "a.txt", "Lemon Rice", visibility="shared")
    add(client, "b.txt", "Tomato Rice", visibility="private", headers=BOB)
    alice = client.get("/api/search", params={"terms": ["rice"]}, headers=ALICE).json()
    bob = client.get("/api/search", params={"terms": ["rice"]}, headers=BOB).json()
    assert [r["recipe"]["title"] for r in alice["results"]] == ["Lemon Rice"]
    assert sorted(r["recipe"]["title"] for r in bob["results"]) == ["Lemon Rice", "Tomato Rice"]


def test_browse_lists_everything_you_can_see(client):
    add(client, "a.txt", "Lemon Rice", visibility="shared")
    add(client, "b.txt", "Tomato Rice", visibility="private")
    add(client, "c.txt", "Curd Rice", visibility="private", headers=BOB)

    def browse(headers):
        return [(r["title"], r["library"]) for r in
                client.get("/api/recipes", params={"scope": "all"}, headers=headers).json()]

    assert browse(BOB) == [("Curd Rice", "mine"), ("Lemon Rice", "shared")]   # not Alice's private one
    assert browse(ALICE) == [("Lemon Rice", "shared"), ("Tomato Rice", "mine")]
    assert titles(client, BOB) == [("Curd Rice", "mine")]                        # My recipes: only his
    assert client.get("/api/recipes", params={"scope": "everyone"}, headers=BOB).status_code == 400


def test_save_shared_recipe_to_my_recipes(client):
    add(client, "sambar.txt", "Drumstick Sambar", visibility="shared")
    saved = client.put("/api/saved/drumstick-sambar", headers=BOB)
    assert saved.status_code == 200 and saved.json()["saved"] is True
    assert titles(client, BOB) == [("Drumstick Sambar", "shared")]
    assert client.get("/api/recipes", headers=BOB).json()[0]["saved"] is True
    # Saving is per person
    assert client.get("/api/recipes/shared/drumstick-sambar", headers=ALICE).json()["saved"] is False
    # Search results say it's saved too
    found = client.get("/api/search", params={"terms": ["sambar"]}, headers=BOB).json()["results"]
    assert found[0]["recipe"]["saved"] is True
    # Saving twice is fine; removing takes it out of My recipes but not the shared library
    assert client.put("/api/saved/drumstick-sambar", headers=BOB).status_code == 200
    assert client.delete("/api/saved/drumstick-sambar", headers=BOB).json()["saved"] is False
    assert titles(client, BOB) == []
    assert titles(client, ALICE) == [("Drumstick Sambar", "shared")]


def test_only_shared_recipes_can_be_saved(client):
    add(client, "rice.txt", "Tomato Rice", visibility="private")
    assert client.put("/api/saved/tomato-rice", headers=BOB).status_code == 404   # Alice's private recipe
    assert client.put("/api/saved/no-such-recipe", headers=ALICE).status_code == 404
    assert client.put("/api/saved/drumstick-sambar").status_code == 401


def test_recipes_carry_veg_or_non_veg(client):
    add(client, "a.txt", "Tomato Rice\nVegan Lemon Rice\nEgg Fried Rice\nChicken Rice", visibility="private")
    groups = {r["title"]: r["diet_group"] for r in client.get("/api/recipes", headers=ALICE).json()}
    assert groups == {"Tomato Rice": "veg", "Vegan Lemon Rice": "veg", "Egg Fried Rice": "non-veg",
                      "Chicken Rice": "non-veg"}


def test_search_can_suggest_only_veg_or_non_veg(client):
    add(client, "a.txt", "Tomato Rice\nVegan Lemon Rice\nEgg Fried Rice\nChicken Rice", visibility="shared")

    def found(diet=None):
        params = {"terms": ["rice"]} | ({"diet": diet} if diet else {})
        return sorted(r["recipe"]["title"] for r in
                      client.get("/api/search", params=params, headers=BOB).json()["results"])

    assert found() == ["Chicken Rice", "Egg Fried Rice", "Tomato Rice", "Vegan Lemon Rice"]
    assert found("veg") == ["Tomato Rice", "Vegan Lemon Rice"]
    assert found("non-veg") == ["Chicken Rice", "Egg Fried Rice"]
    # A dish search respects it too: no chicken for a vegetarian
    veg_chicken = client.get("/api/search", params={"terms": ["chicken rice"], "diet": "veg"}, headers=BOB).json()
    assert all(r["recipe"]["diet_group"] == "veg" for r in veg_chicken["results"])
    bad = client.get("/api/search", params={"terms": ["rice"], "diet": "fish"}, headers=BOB)
    assert bad.status_code == 400 and bad.json()["detail"] == {"reason": "bad_diet"}


def test_bad_visibility_is_refused(client):
    response = upload(client, ("a.txt", b"Rice", "text/plain"), visibility="public")
    assert response.status_code == 400 and response.json()["detail"] == {"reason": "bad_visibility"}


def test_others_cannot_follow_my_upload(client):
    result = upload(client, ("a.txt", b"Rice", "text/plain")).json()[0]
    assert client.get(f"/api/uploads/{result['id']}", headers=BOB).status_code == 404
    assert client.post(f"/api/uploads/{result['id']}/retry", headers=BOB).status_code == 404


# ---------- uploads ----------

def test_upload_saves_file_and_adds_recipe(client):
    result = upload(client, ("my rice.txt", b"Tomato Rice", "text/plain")).json()[0]
    assert result["file_name"] == "my rice.txt" and result["library"] == "mine"
    view = wait_done(client, result["id"])
    assert view["status"] == "added"
    assert view["recipes"] == [{"id": "tomato-rice", "title": "Tomato Rice"}]
    assert (client.recipes_dir / "users" / "alice" / "uploads" / "my-rice.txt").read_bytes() == b"Tomato Rice"


def test_recipes_hide_internal_details(client):
    add(client, "rice.txt", "Tomato Rice")
    recipe = client.get("/api/recipes", headers=ALICE).json()[0]
    assert recipe["title"] == "Tomato Rice"
    for internal in ("source_file", "converted_by", "converted_at", "uploaded_by"):
        assert internal not in recipe
    assert (recipe["time_minutes"], recipe["time_source"]) == (10, "steps")   # one 10-minute step


def test_several_files_in_one_upload(client):
    results = upload(client, ("a.txt", b"Lemon Rice", "text/plain"), ("b.md", b"Sambar", "text/markdown")).json()
    assert [wait_done(client, r["id"])["recipes"][0]["title"] for r in results] == ["Lemon Rice", "Sambar"]


def test_unsupported_or_empty_files_are_rejected(client):
    results = upload(client, ("notes.docx", b"x", "application/octet-stream"), ("empty.txt", b"", "text/plain")).json()
    assert [(r["status"], r["reason"]) for r in results] == [("rejected", "unsupported_type"), ("rejected", "empty")]
    assert not (client.recipes_dir / "users" / "alice" / "uploads").exists()


def test_too_big_file_reports_the_limit(client):
    result = upload(client, ("huge.txt", b"x" * (1024 * 1024 + 1), "text/plain")).json()[0]
    assert (result["status"], result["reason"], result["limit_mb"]) == ("rejected", "too_big", 1)


def test_same_file_twice_is_stored_once(client):
    add(client, "rice.txt", "Tomato Rice")
    assert add(client, "copy of rice.txt", "Tomato Rice")["recipes"] == [{"id": "tomato-rice", "title": "Tomato Rice"}]
    assert len(list((client.recipes_dir / "users" / "alice" / "uploads").iterdir())) == 1


def test_failure_shows_a_code_and_retry_works(client):
    client.converter.fail = True
    result = upload(client, ("rice.txt", b"Tomato Rice", "text/plain")).json()[0]
    view = wait_done(client, result["id"])
    assert (view["status"], view["reason"]) == ("failed", "read_failed")
    assert "Gemini" not in str(view)   # the real AI error stays in the server log
    client.converter.fail = False
    client.post(f"/api/uploads/{result['id']}/retry", headers=ALICE)
    assert wait_done(client, result["id"])["status"] == "added"


def test_file_without_recipe(client):
    assert add(client, "list.txt", "NONE")["status"] == "no_recipe"


# ---------- search ----------

def test_search_modes(client):
    add(client, "rice.txt", "Tomato Rice\nLemon Rice", visibility="shared")
    dish = client.get("/api/search", params={"terms": ["tomato rice"]}, headers=ALICE).json()
    assert dish["mode"] == "dish" and [r["recipe"]["title"] for r in dish["results"]] == ["Tomato Rice"]
    assert dish["results"][0]["checked"] is False and "source_file" not in dish["results"][0]["recipe"]

    ingredients = client.get("/api/search", params={"terms": ["Rice", "onion"]}, headers=ALICE).json()
    assert ingredients["mode"] == "ingredients"
    assert {r["recipe"]["title"] for r in ingredients["results"]} == {"Tomato Rice", "Lemon Rice"}
    assert ingredients["results"][0]["can_make"] is True

    assert client.get("/api/search", params={"terms": ["chocolate"]}, headers=ALICE).json() == {"mode": "none", "results": []}
    assert client.get("/api/search", headers=ALICE).json() == {"mode": "none", "results": []}
