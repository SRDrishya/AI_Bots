import json

from app.models import Ingredient, PublicRecipe, Recipe, Step, title_case


def recipe(total=None, timers=(), title="R"):
    return Recipe(
        id="r", title=title, description=None, cuisine=None, diet="veg", tags=[], servings=2, total_minutes=total,
        notes=None, ingredients=[Ingredient(name="rice", quantity=None, unit=None, note=None, optional=False)],
        steps=[Step(text=f"Step {i}.", timer_minutes=t) for i, t in enumerate(timers)],
        source_file="x.txt", converted_at="2026-12-03T00:00:00+00:00", converted_by="test",
    )


def public(r):
    return PublicRecipe.model_validate(r, from_attributes=True).model_dump()


def test_stated_total_time_wins():
    data = public(recipe(total=45, timers=(8, 10, 5)))
    assert (data["time_minutes"], data["time_source"]) == (45, "stated")


def test_total_from_step_timers_when_not_stated():
    # Real case: tomato rice has 4 + 1 + 6 + 10 minutes of timed steps and no stated total.
    data = public(recipe(timers=(None, 4, 1, 6, None, 10, None)))
    assert (data["time_minutes"], data["time_source"]) == (21, "steps")


def test_part_minutes_are_rounded_and_never_zero():
    assert public(recipe(timers=(0.5,)))["time_minutes"] == 1
    assert public(recipe(timers=(2.5, 2.5, 0.4)))["time_minutes"] == 5


def test_no_time_at_all():
    data = public(recipe(timers=(None, None)))
    assert (data["time_minutes"], data["time_source"]) == (None, None)


def test_title_case():
    assert title_case("tomato rice") == "Tomato Rice"
    assert title_case("Tomato Chutney") == "Tomato Chutney"
    assert title_case("lemon rice (chitranna)") == "Lemon Rice (Chitranna)"
    assert title_case("one-pot  dal") == "One-Pot Dal"
    assert title_case("amma's sambar") == "Amma's Sambar"
    assert title_case("BBQ paneer tikka") == "BBQ Paneer Tikka"   # existing capitals kept
    assert title_case("2 minute maggi") == "2 Minute Maggi"


def test_titles_are_title_case_when_created_and_when_loaded():
    assert recipe(title="masala omelette").title == "Masala Omelette"
    # A recipe saved before this rule (the real "tomato rice") is fixed when it's read back.
    stored = recipe().model_dump() | {"title": "tomato rice"}
    assert Recipe.model_validate_json(json.dumps(stored)).title == "Tomato Rice"
    assert public(Recipe.model_validate(stored))["title"] == "Tomato Rice"


def test_internal_fields_still_hidden():
    data = public(recipe(total=10))
    assert "source_file" not in data and "converted_by" not in data
