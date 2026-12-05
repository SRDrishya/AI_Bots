"""Cook along: scaled plan with ingredients per step; cooking session and timers saved per person."""
import time

from app.models import Ingredient, Recipe, Step
from app.services.cooking import cook_plan, step_ingredients
from tests.test_app import ALICE, BOB, add, client  # noqa: F401 - client is a fixture


def recipe(servings=2):
    return Recipe(id="tomato-rice", title="Tomato Rice", description=None, cuisine=None, diet="veg", tags=[],
                  servings=servings, total_minutes=None, notes=None, source_file="x.txt", converted_at="",
                  converted_by="",
                  ingredients=[Ingredient(name="rice", quantity="1", unit="cup", note=None, optional=False),
                               Ingredient(name="tomato", quantity="2", unit=None, note="chopped", optional=False),
                               Ingredient(name="green chilli", quantity="2", unit=None, note=None, optional=False),
                               Ingredient(name="chilli powder", quantity="1/2", unit="tsp", note=None, optional=False),
                               Ingredient(name="curry leaves", quantity="a few", unit=None, note=None, optional=True)],
                  steps=[Step(text="Soak the rice for 20 minutes.", timer_minutes=20),
                         Step(text="Fry the green chillies and curry leaves.", timer_minutes=None),
                         Step(text="Add the tomatoes and chilli powder, cook until soft.", timer_minutes=5),
                         Step(text="Serve hot.", timer_minutes=None)])


def test_each_step_lists_its_ingredients():
    # Plurals match ("tomatoes", "chillies"); "chilli powder" doesn't also count as "green chilli".
    assert step_ingredients(recipe()) == [[0], [2, 4], [1, 3], []]


def test_plan_scales_amounts():
    plan = cook_plan(recipe(), 4)
    assert (plan["servings"], plan["people"], plan["scaled"]) == (2, 4, True)
    assert [i["quantity"] for i in plan["ingredients"]] == ["2", "4", "4", "1", "a few"]
    assert plan["ingredients"][4]["to_taste"] is True and plan["ingredients"][0]["to_taste"] is False
    assert plan["steps"][0] == {"text": "Soak the rice for 20 minutes.", "timer_minutes": 20, "ingredients": [0]}

    same = cook_plan(recipe(), None)
    assert same["people"] == 2 and not same["scaled"] and same["ingredients"][3]["quantity"] == "1/2"
    unknown = cook_plan(recipe(servings=None), 6)   # no servings: can't scale
    assert unknown["people"] is None and not unknown["scaled"]


def recipe_id(view):
    return view["recipes"][0]["id"]


def test_cook_api(client):  # noqa: F811
    rid = recipe_id(add(client, "rice.txt", "Tomato Rice"))
    plan = client.get(f"/api/recipes/mine/{rid}/cook?people=4", headers=ALICE).json()
    assert plan["people"] == 4 and plan["ingredients"][0]["quantity"] == "2"   # the fake recipe serves 2
    assert client.get(f"/api/recipes/mine/{rid}/cook", headers=BOB).status_code == 404   # Alice's own recipe
    assert client.get(f"/api/recipes/mine/{rid}/cook?people=0", headers=ALICE).status_code == 422


def test_cooking_session_is_saved_per_person(client):  # noqa: F811
    rid = recipe_id(add(client, "rice.txt", "Tomato Rice"))
    assert client.get("/api/cooking", headers=ALICE).json() is None
    saved = client.put("/api/cooking", headers=ALICE, json={
        "library": "mine", "recipe_id": rid, "title": "anything", "people": 4, "stage": "steps", "step": 1,
        "checked": [0, 1]}).json()
    assert saved["title"] == "Tomato Rice" and saved["updated_at"] > 0   # the title comes from the recipe
    assert client.get("/api/cooking", headers=ALICE).json()["step"] == 1
    assert client.get("/api/cooking", headers=BOB).json() is None
    # Bob can't start cooking Alice's private recipe.
    assert client.put("/api/cooking", headers=BOB, json={"library": "mine", "recipe_id": rid,
                                                         "title": "x"}).status_code == 404
    assert client.delete("/api/cooking", headers=ALICE).json() == {"ended": True}
    assert client.get("/api/cooking", headers=ALICE).json() is None


def test_timers_are_saved_per_person(client):  # noqa: F811
    soon = time.time() * 1000 + 60_000
    timers = [{"id": "t1", "label": "Soak the rice", "seconds": 1200, "ends_at": soon},
              {"id": "t2", "label": "Simmer", "seconds": 300, "remaining_ms": 120_000,
               "recipe": {"library": "shared", "id": "tomato-rice", "title": "Tomato Rice"}}]
    assert [t["id"] for t in client.put("/api/timers", headers=ALICE, json=timers).json()] == ["t1", "t2"]
    assert client.get("/api/timers", headers=ALICE).json()[0]["ends_at"] == soon
    assert client.get("/api/timers", headers=BOB).json() == []
    too_many = [{**timers[0], "id": f"t{n}"} for n in range(13)]
    assert client.put("/api/timers", headers=ALICE, json=too_many).json()["detail"]["reason"] == "too_many_timers"
    assert client.put("/api/timers", headers=ALICE, json=[{**timers[0], "seconds": 0}]).status_code == 422
