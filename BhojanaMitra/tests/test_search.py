from app.models import Ingredient, Recipe, Step
from app.services.search import normalize, search


def recipe(title, *ingredients, optional=(), tags=()):
    return Recipe(
        id=title.lower().replace(" ", "-").replace("(", "").replace(")", ""), title=title, description=None,
        cuisine=None, diet="veg", tags=list(tags), servings=2, total_minutes=None, notes=None,
        steps=[Step(text="Cook.", timer_minutes=None)],
        ingredients=[Ingredient(name=n, quantity=None, unit=None, note=None, optional=n in optional)
                     for n in ingredients],
        source_file="x.txt", converted_at="2026-12-03T00:00:00+00:00", converted_by="test",
    )


TOMATO_RICE = recipe("Tomato Rice", "rice", "tomato", "onion", "green chilli", "ginger garlic paste",
                     "curry leaves", "coriander leaves", "salt", "oil", "mustard seeds", tags=("lunch",))
LEMON_RICE = recipe("Lemon Rice (Chitranna)", "cooked rice", "lemon", "peanuts", "green chilli", "salt")
SAMBAR = recipe("Drumstick Sambar", "toor dal", "drumstick", "tomato", "tamarind", "sambar powder", "salt",
                "jaggery", optional=("jaggery",))
TOMATO_CHUTNEY = recipe("Tomato Chutney", "tomato", "onion", "dry red chilli", "garlic", tags=("chutney", "breakfast"))
COCONUT_CHUTNEY = recipe("Coconut Chutney", "coconut", "green chilli", "roasted chana dal", tags=("chutney", "breakfast"))
OMELETTE = recipe("Masala Omelette", "egg", "onion", "green chilli", "coriander leaves", "tomato", "salt",
                  optional=("tomato",), tags=("breakfast",))
ALL = [TOMATO_RICE, LEMON_RICE, SAMBAR, TOMATO_CHUTNEY, COCONUT_CHUTNEY, OMELETTE]


def titles(outcome):
    return [r.recipe.title for r in outcome.results]


def test_normalize_plurals_and_synonyms():
    assert normalize("Tomatoes") == "tomato"
    assert normalize("green chillies") == "green chilli"
    assert normalize("curry leaves") == "curry leaf"
    assert normalize("curd") == normalize("yogurt")
    assert normalize("coriander leaves") == "coriander"


# ---------- dish names ----------

def test_dish_name_shows_only_that_dish():
    outcome = search(ALL, ["tomato rice"])
    assert outcome.mode == "dish"
    assert titles(outcome) == ["Tomato Rice"]
    assert not outcome.results[0].checked   # no ingredients given, so nothing marked missing


def test_misspelt_dish_name():
    assert titles(search(ALL, ["tmoto rice"])) == ["Tomato Rice"]
    assert titles(search(ALL, ["sambr"])) == ["Drumstick Sambar"]        # one word of a longer name
    assert titles(search(ALL, ["coconut chutny"])) == ["Coconut Chutney"]


def test_similar_words_are_not_mistaken_for_dishes():
    potato = search(ALL, ["potato"])            # 0.83 alike to "tomato": not close enough
    assert potato.mode == "none"


def test_dish_name_in_brackets_and_partial_names():
    assert titles(search(ALL, ["chitranna"])) == ["Lemon Rice (Chitranna)"]
    assert titles(search(ALL, ["sambar"])) == ["Drumstick Sambar"]
    assert titles(search(ALL, ["chutney"])) == ["Coconut Chutney", "Tomato Chutney"]
    assert titles(search(ALL, ["omelette"])) == ["Masala Omelette"]


def test_separate_chips_that_spell_a_dish_name():
    # Real case: "tomato" and "rice" ended up as two chips and showed every tomato or rice recipe.
    for terms in (["Tomato", "Rice"], ["tmoto", "rice"], ["Lemon", "Rice"], ["Coconut", "Chutney"]):
        outcome = search(ALL, terms)
        assert outcome.mode == "dish" and len(outcome.results) == 1, terms
    assert titles(search(ALL, ["Lemon", "Rice"])) == ["Lemon Rice (Chitranna)"]


def test_pantry_list_is_not_a_dish_name():
    assert search(ALL, ["tomato", "onion", "rice"]).mode == "ingredients"
    assert search(ALL, ["rice", "tomato"]).mode == "ingredients"   # wrong order: not the dish's name


def test_single_ingredient_is_not_a_dish_name():
    outcome = search(ALL, ["tomato"])   # "Tomato Rice" contains it, but you mean the ingredient
    assert outcome.mode == "ingredients"
    assert len(outcome.results) == 4


def test_dish_name_plus_ingredients_checks_what_you_have():
    outcome = search(ALL, ["tomato rice", "onion", "rice", "tomato"])
    assert outcome.mode == "dish" and titles(outcome) == ["Tomato Rice"]
    result = outcome.results[0]
    assert result.checked and "onion" in result.have
    assert result.missing == ["green chilli", "ginger garlic paste", "curry leaves", "coriander leaves"]


# ---------- ingredients ----------

def test_ingredients_full_match_first_and_basics_not_missing():
    outcome = search(ALL, ["onion", "egg", "green chilli", "coriander"])
    assert outcome.mode == "ingredients"
    assert titles(outcome)[0] == "Masala Omelette" and outcome.results[0].can_make
    assert "salt" in outcome.results[0].have


def test_ranking_uses_more_of_your_ingredients_first():
    # Tomato Rice uses all three; Tomato Chutney (2 of its 4) has a higher share but uses only two.
    outcome = search(ALL, ["tomato", "onion", "rice"])
    assert titles(outcome)[:2] == ["Tomato Rice", "Tomato Chutney"]
    assert round(outcome.results[0].coverage, 2) == 0.43


def test_ranking_ties_broken_by_share_of_recipe_you_have():
    # Both use onion only: Tomato Chutney (1 of 4) before Tomato Rice (1 of 7).
    outcome = search([TOMATO_RICE, TOMATO_CHUTNEY], ["onion"])
    assert titles(outcome) == ["Tomato Chutney", "Tomato Rice"]


def test_missing_and_optional_ingredients():
    sambar = next(r for r in search(ALL, ["dal", "tomato"]).results if r.recipe.title == "Drumstick Sambar")
    assert sambar.matched_terms == ["dal", "tomato"]   # in the order typed
    assert sambar.missing == ["drumstick", "tamarind", "sambar powder"]   # jaggery is optional


def test_word_matching_both_ways_and_product_words():
    assert "Tomato Rice" in titles(search(ALL, ["basmati rice"]))       # recipe needs plain "rice"
    assert titles(search(ALL, ["eggs"])) == ["Masala Omelette"]
    sambar = search([SAMBAR], ["tamarind", "chilli powder"]).results[0]
    assert sambar.matched_terms == ["tamarind"]                         # "chilli powder" is not "sambar powder"
    assert "sambar powder" in sambar.missing


# ---------- similar (semantic) ----------

def fake_similarity(scores):
    return lambda query: scores


def test_ideas_use_the_semantic_index_and_only_close_matches():
    scores = {OMELETTE.id: 0.70, TOMATO_CHUTNEY.id: 0.66, COCONUT_CHUTNEY.id: 0.64, TOMATO_RICE.id: 0.64,
              LEMON_RICE.id: 0.60, SAMBAR.id: 0.55}
    outcome = search(ALL, ["something for breakfast"], similarity=fake_similarity(scores))
    assert outcome.mode == "similar"
    # "breakfast" tag adds a little: 0.75, 0.71, 0.69 stay within 0.06 of the best; the rest drop out
    assert titles(outcome) == ["Masala Omelette", "Tomato Chutney", "Coconut Chutney"]


def test_unrelated_query_finds_nothing():
    scores = {r.id: 0.5 for r in ALL}   # measured: "chocolate cake" scores at most 0.55
    assert search(ALL, ["chocolate cake"], similarity=fake_similarity(scores)).mode == "none"
    assert search(ALL, ["chocolate cake"]).mode == "none"   # without the index too


def test_empty_search():
    assert search(ALL, []).results == []
    assert search([], ["tomato"]).mode == "none"
