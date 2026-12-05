"""'Goes well with': side dishes matched to recipes; missing ones written by AI (a fake here)."""
import asyncio

import pytest

from app.models import Ingredient, Recipe, RecipeDraft, Step
from app.services.errors import AIError
from app.services.faq import RecipeTips, TipStore
from app.services.side_dishes import match_dish
from tests.test_app import ALICE, BOB, add, make_client


def recipe(title):
    return Recipe(id=title.lower().replace(" ", "-"), title=title, description=None, cuisine=None, diet="veg",
                  tags=[], servings=2, total_minutes=None, notes=None, source_file="x.txt", converted_at="",
                  converted_by="", ingredients=[], steps=[])


def test_matching_dish_names():
    recipes = [recipe("Cucumber Raita"), recipe("Boondi Raita Special"), recipe("Lemon Rice (Chitranna)"),
               recipe("Potato Fry")]
    assert match_dish("Raita", recipes).title == "Cucumber Raita"            # every word in the name; shortest
    assert match_dish("cucumber raita", recipes).title == "Cucumber Raita"
    assert match_dish("Chitranna", recipes).title == "Lemon Rice (Chitranna)"
    assert match_dish("Potato Fy", recipes).title == "Potato Fry"            # close spelling
    assert match_dish("Papad", recipes) is None


class FakeDishWriter:
    """Writes a small recipe for any dish; 'Papad' fails (the allowance ran out). Counts calls."""

    def __init__(self):
        self.calls = []

    async def __call__(self, name, served_with):
        self.calls.append((name, served_with.title if served_with else None))
        await asyncio.sleep(0.05)   # long enough for two requests to overlap
        if name == "Papad":
            raise AIError("Gemini quota / rate limit reached")
        return RecipeDraft(title=name, description="A side dish.", cuisine=None, diet="veg", tags=["side"],
                           servings=2, total_minutes=15, notes=None,
                           ingredients=[Ingredient(name="potato", quantity="2", unit=None, note=None, optional=False)],
                           steps=[Step(text="Fry the potato.", timer_minutes=10)]), "fake-model"


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_client = make_client(tmp_path, monkeypatch)
    writer = FakeDishWriter()
    monkeypatch.setattr("app.main.make_dish_writer", lambda settings: writer)
    monkeypatch.setenv("ADMINS", "alice@example.com")
    with test_client:
        test_client.writer = writer
        test_client.data_dir = tmp_path / "data"
        yield test_client


def side_dishes_for(client, title, names, visibility="shared"):
    """Add a recipe and give it these side dishes (as if its tips were written)."""
    view = add(client, f"{title}.txt", title, visibility=visibility)
    rid = view["recipes"][0]["id"]
    folder = "shared" if visibility == "shared" else "users/alice"
    store = TipStore(client.data_dir / folder / "faq")
    store.save(client.app.state.libraries.shared.library.get_recipe(rid) if visibility == "shared"
               else client.app.state.libraries.private("alice").library.get_recipe(rid),
               RecipeTips(tips=[], goes_with=names))
    return rid


def test_side_dishes_link_to_recipes_and_missing_ones_are_written(client):
    add(client, "raita.txt", "Cucumber Raita", visibility="shared")
    rid = side_dishes_for(client, "Tomato Rice", ["Raita", "Potato Fry", "Papad"])

    links = client.get(f"/api/recipes/shared/{rid}/goes-with", headers=BOB).json()
    assert links == [
        {"name": "Raita", "recipe": {"library": "shared", "id": "cucumber-raita", "title": "Cucumber Raita"},
         "can_write": False},
        {"name": "Potato Fry", "recipe": None, "can_write": True},
        {"name": "Papad", "recipe": None, "can_write": True}]

    # An existing one just opens.
    opened = client.post(f"/api/recipes/shared/{rid}/goes-with", json={"name": "Raita"}, headers=BOB).json()
    assert opened["title"] == "Cucumber Raita" and opened["ai_written"] is False
    assert client.writer.calls == []

    # A missing one is written by AI, added to the shared library and labelled.
    written = client.post(f"/api/recipes/shared/{rid}/goes-with", json={"name": "Potato Fry"}, headers=BOB).json()
    assert written["title"] == "Potato Fry" and written["ai_written"] is True and written["library"] == "shared"
    assert client.writer.calls == [("Potato Fry", "Tomato Rice")]
    assert (client.recipes_dir / "shared" / "ai-written" / "potato-fry.md").read_text("utf-8").startswith("# Potato Fry")
    assert "Potato Fry" in [r["title"] for r in client.get("/api/recipes?scope=all", headers=ALICE).json()]
    again = client.get(f"/api/recipes/shared/{rid}/goes-with", headers=BOB).json()[1]
    assert again["recipe"]["title"] == "Potato Fry"

    # The AI couldn't write it: a reason code, and no retry for a while.
    failed = client.post(f"/api/recipes/shared/{rid}/goes-with", json={"name": "Papad"}, headers=BOB)
    assert failed.status_code == 503 and failed.json()["detail"] == {"reason": "cannot_write_now"}
    assert "quota" not in failed.text
    assert client.get(f"/api/recipes/shared/{rid}/goes-with", headers=BOB).json()[2]["can_write"] is False

    # Only the recipe's own side dishes can be asked for.
    assert client.post(f"/api/recipes/shared/{rid}/goes-with", json={"name": "Chocolate Cake"},
                       headers=BOB).status_code == 404


def test_same_dish_requested_twice_at_once_is_written_once(client):
    rid = side_dishes_for(client, "Tomato Rice", ["Potato Fry"])

    async def both():
        side = client.app.state.side_dishes
        shared = client.app.state.libraries.shared.library
        tomato = shared.get_recipe(rid)
        return await asyncio.gather(side.ensure("Potato Fry", tomato), side.ensure("potato fry", tomato))

    first, second = client.portal.call(both)
    assert first.id == second.id and len(client.writer.calls) == 1


def test_background_writes_missing_side_dishes(client):
    side_dishes_for(client, "Tomato Rice", ["Potato Fry", "Cucumber Raita"])
    spaces = client.app.state.libraries.all_spaces()
    banks = [(s.library.list_recipes(), s.faq.tips) for s in spaces]
    written = client.portal.call(client.app.state.side_dishes.fill_missing, banks, 0)
    assert written == 2 and {name for name, _ in client.writer.calls} == {"Potato Fry", "Cucumber Raita"}
    assert client.portal.call(client.app.state.side_dishes.fill_missing, banks, 0) == 0   # nothing left


def test_admins_can_remove_ai_written_recipes(client):
    rid = side_dishes_for(client, "Tomato Rice", ["Potato Fry"])
    client.post(f"/api/recipes/shared/{rid}/goes-with", json={"name": "Potato Fry"}, headers=ALICE)
    [listed] = client.get("/api/admin/ai-recipes", headers=ALICE).json()
    assert listed["title"] == "Potato Fry"
    assert client.get("/api/admin/ai-recipes", headers=BOB).status_code == 403
    assert client.delete(f"/api/admin/ai-recipes/{rid}", headers=ALICE).status_code == 404   # not AI-written

    assert client.delete(f"/api/admin/ai-recipes/{listed['id']}", headers=ALICE).json() == {"deleted": True}
    assert not (client.recipes_dir / "shared" / "ai-written" / "potato-fry.md").exists()
    assert "Potato Fry" not in [r["title"] for r in client.get("/api/recipes?scope=all", headers=ALICE).json()]
    # Removed: it isn't written again.
    link = client.get(f"/api/recipes/shared/{rid}/goes-with", headers=ALICE).json()[0]
    assert link == {"name": "Potato Fry", "recipe": None, "can_write": False}
    assert client.post(f"/api/recipes/shared/{rid}/goes-with", json={"name": "Potato Fry"},
                       headers=ALICE).status_code == 503
