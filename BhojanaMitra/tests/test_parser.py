"""Tidy text recipes are read by code (no AI); anything code isn't sure about goes to the AI."""
from pathlib import Path

import pytest

from app.services.converter import CODE_READER, convert_file
from app.services.parser import parse_ingredient_line, parse_recipe_text

STARTERS = Path(__file__).resolve().parent.parent / "recipes" / "shared"


def ingredients(line):
    return [(i.name, i.quantity, i.unit, i.note, i.optional) for i in parse_ingredient_line(line)]


def test_ingredient_lines():
    assert ingredients("chicken 500 g, curry cut, washed and drained") == [
        ("chicken", "500", "g", "curry cut, washed and drained", False)]
    assert ingredients("- Tomatoes - 4 large, roughly chopped") == [("tomatoes", "4", "large", "roughly chopped", False)]
    assert ingredients("1 cup fresh grated coconut") == [("fresh grated coconut", "1", "cup", None, False)]
    assert ingredients("basmati rice 2 cups, washed and soaked 30 minutes") == [
        ("basmati rice", "2", "cups", "washed and soaked 30 minutes", False)]
    assert ingredients("mustard seeds 1/2 tsp, cumin 1/2 tsp, curry leaves few") == [
        ("mustard seeds", "1/2", "tsp", None, False), ("cumin", "1/2", "tsp", None, False),
        ("curry leaves", "a few", None, None, False)]
    assert ingredients("For marinade: curd 1/2 cup, salt") == [
        ("curd", "1/2", "cup", "for marinade", False), ("salt", None, None, "for marinade", False)]
    assert ingredients("lemon juice 1 tsp (optional)") == [("lemon juice", "1", "tsp", None, True)]
    assert ingredients("Kasuri methi (dried fenugreek leaves) - 1 tsp, crushed") == [
        ("kasuri methi", "1", "tsp", "dried fenugreek leaves, crushed", False)]
    assert ingredients("salt to taste") == [("salt", None, None, "to taste", False)]
    assert ingredients("ghee 2 tbsp + oil 2 tbsp") == [("ghee", "2", "tbsp", None, False), ("oil", "2", "tbsp", None, False)]
    assert parse_ingredient_line("Serves 4 | total time about 1 hour") is None


TIDY = """Pepper Chicken Fry (Chettinad style)
A dry, spicy chicken fry. Serves 3. Takes about 40 minutes.

Ingredients
chicken 500 g boneless
onion 2 medium, thinly sliced
black pepper 1 1/2 tbsp, freshly crushed
salt to taste

Method
1. Heat oil and fry the onion till golden, 6 to 7 minutes.
2. Add the chicken and cook covered for 12 minutes.
3. Add the pepper and fry till dry.

Notes: goes well with rasam rice.
"""


def test_a_tidy_recipe():
    [recipe] = parse_recipe_text(TIDY)
    assert recipe.title == "Pepper Chicken Fry (Chettinad Style)"
    assert recipe.description == "A dry, spicy chicken fry."
    assert (recipe.servings, recipe.total_minutes, recipe.diet, recipe.cuisine) == (3, 40, "non-veg", "Chettinad")
    assert [i.name for i in recipe.ingredients] == ["chicken", "onion", "black pepper", "salt"]
    assert [s.timer_minutes for s in recipe.steps] == [7, 12, None]
    assert recipe.steps[0].text == "Heat oil and fry the onion till golden, 6 to 7 minutes."
    assert recipe.notes == "Goes well with rasam rice."


def test_casual_recipe_without_headings():
    text = """tomato rice - quick lunchbox one
rice 1 cup, wash and soak 20 mins
tomatoes 3 big ones chopped
turmeric pinch, chilli powder 1 tsp, salt
oil 2 tbsp
heat oil in cooker, add mustard and cumin, let it splutter.
tomatoes + salt. cook till mushy, 5-6 mins.
fluff up, top with coriander. serves 3.
goes well with raita"""
    [recipe] = parse_recipe_text(text)
    assert recipe.title == "Tomato Rice" and recipe.servings == 3 and recipe.diet == "veg"
    assert len(recipe.ingredients) == 6 and len(recipe.steps) == 3
    assert recipe.steps[1].timer_minutes == 6 and recipe.steps[2].text == "Fluff up, top with coriander."
    assert recipe.notes == "Goes well with raita."


@pytest.mark.parametrize("text", [
    # several recipes in one file
    "TWO CHUTNEYS\n=== Coconut ===\ncoconut 1 cup\nchilli 2\nsalt\nGrind it.\nTemper it.\n=== Tomato ===\n",
    # a chat
    "[07/11/26, 8:14] Amma: 2 eggs, 1 onion, salt\n[07/11/26, 8:15] Amma: beat the eggs\n[07/11/26, 8:16] Amma: fry\n",
    # a paragraph
    "Grandma's rasam\nBoil some tamarind water with tomato and rasam powder, then temper with mustard and curry "
    "leaves and serve hot with rice. Everyone loves it and it takes no time at all to make on a busy day.\n",
    # too few ingredients or steps
    "Toast\nbread 2 slices\nToast it.\n",
])
def test_not_confident_goes_to_ai(text):
    assert parse_recipe_text(text) is None


@pytest.mark.parametrize("name", ["chicken/chicken-curry.txt", "chicken/pepper-chicken-fry.txt", "chicken/chicken-65.txt",
                                  "chicken/chicken-biryani.md", "chicken/butter-chicken.txt", "tomato-rice.txt", "sambar.md"])
def test_starter_recipes_are_read_by_code(name):
    [recipe] = parse_recipe_text((STARTERS / name).read_text(encoding="utf-8"))
    assert recipe.title[0].isupper() and not recipe.title.isupper()
    assert len(recipe.ingredients) >= 6 and len(recipe.steps) >= 5 and recipe.servings


@pytest.mark.parametrize("name", ["chutneys.txt", "masala-omelette-from-whatsapp.txt"])
def test_messy_starters_go_to_ai(name):
    assert parse_recipe_text((STARTERS / name).read_text(encoding="utf-8")) is None


def test_converter_uses_code_first(tmp_path, monkeypatch):
    async def no_ai(**kwargs):
        raise AssertionError("the AI shouldn't be asked")
    monkeypatch.setattr("app.services.converter.ai.extract_json", no_ai)
    path = tmp_path / "pepper.txt"
    path.write_text(TIDY, encoding="utf-8")
    import asyncio
    recipes, reader = asyncio.run(convert_file(path))
    assert reader == CODE_READER and recipes[0].title.startswith("Pepper Chicken Fry")
