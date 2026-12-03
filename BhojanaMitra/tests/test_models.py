from app.models import Ingredient, PublicRecipe, Recipe, Step


def recipe(total=None, timers=()):
    return Recipe(
        id="r", title="R", description=None, cuisine=None, diet="veg", tags=[], servings=2, total_minutes=total,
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


def test_internal_fields_still_hidden():
    data = public(recipe(total=10))
    assert "source_file" not in data and "converted_by" not in data
