"""Ask about recipes: ready-made Q&A, scaling, recipe ideas, tips, saved chats (no AI calls)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from fractions import Fraction

import pytest

from app.models import Ingredient, Recipe, Step
from app.services.ask import suggestion_terms
from app.services.errors import AIError
from app.services.learning import NewAnswer
from app.services.faq import (RecipeTips, TipDraft, TipStore, fact_qas, fill_tips, parse_knowledge, parse_people, scale_quantity,
                              scale_recipe)
from tests.test_app import ALICE, BOB, add, make_client

KNOWLEDGE = """# Fixes

## How do I fix a curry that is too salty? | My curry is too salty
Add more of the unsalted base and simmer.

## What can I use instead of tamarind?
Lemon juice, added at the end.
"""


def recipe(title="Tomato Rice", servings=3, diet="veg", notes=None):
    return Recipe(id="tomato-rice", title=title, description=None, cuisine=None, diet=diet, tags=[], servings=servings,
                  total_minutes=None, notes=notes, source_file="x.txt", converted_at="", converted_by="",
                  ingredients=[Ingredient(name="rice", quantity="1", unit="cup", note="washed", optional=False),
                               Ingredient(name="tomato", quantity="2-3", unit=None, note=None, optional=False),
                               Ingredient(name="chilli powder", quantity="1/2", unit="tsp", note=None, optional=False),
                               Ingredient(name="curry leaves", quantity="a few", unit=None, note=None, optional=True)],
                  steps=[Step(text="Soak the rice.", timer_minutes=20), Step(text="Cook.", timer_minutes=None)])


# ---------- ready-made answers (code) ----------

def test_recipe_facts():
    answers = {qa.id.split("#")[1]: qa.answer for qa in fact_qas(recipe())}
    assert answers["time"].startswith("The recipe doesn't give a total time. The timed steps add up to 20 minutes")
    assert answers["servings"] == "Tomato Rice serves 3."
    assert answers["ingredient-0"] == "Tomato Rice uses 1 cup rice, washed."
    assert answers["ingredient-3"] == "Tomato Rice uses a few curry leaves. It's optional."
    assert answers["optional"] == "The recipe marks these as optional: curry leaves."
    assert answers["steps"] == "1. Soak the rice.\n2. Cook."
    assert answers["diet"].startswith("Yes, Tomato Rice is vegetarian")
    assert "notes" not in answers
    time_qa = next(qa for qa in fact_qas(recipe()) if qa.id.endswith("#time"))
    assert time_qa.generic == "How long does it take to make?"


def test_people_in_a_question():
    assert parse_people("Can I make it for 6 people?") == 6
    assert parse_people("enough to serve ten") == 10
    assert parse_people("tomato rice for 4") == 4
    assert parse_people("make it for six members") == 6
    assert parse_people("cook it for 2 minutes") is None
    assert parse_people("how long does it take") is None


def test_scaling_amounts():
    assert scale_quantity("1", Fraction(2)) == "2"
    assert scale_quantity("1/2", Fraction(3)) == "1½"
    assert scale_quantity("2-3", Fraction(2)) == "4-6"
    assert scale_quantity("1 1/2", Fraction(1, 2)) == "¾"
    assert scale_quantity("½", Fraction(1)) == "½"
    assert scale_quantity("a few", Fraction(2)) is None
    text = scale_recipe(recipe(), 6)
    assert text.startswith("Tomato Rice for 6 (the recipe is for 3):")
    assert "- 2 cup rice, washed" in text and "- 4-6 tomato" in text and "- 1 tsp chilli powder" in text
    assert "- a few curry leaves (optional) (adjust to taste)" in text
    assert "doesn't say how many people" in scale_recipe(recipe(servings=None), 6)
    assert "already serves 3" in scale_recipe(recipe(), 3)


def test_knowledge_files():
    qas = parse_knowledge(KNOWLEDGE, "fixes")
    assert [(qa.id, qa.question) for qa in qas] == [
        ("fixes#0.0", "How do I fix a curry that is too salty?"), ("fixes#0.1", "My curry is too salty"),
        ("fixes#1.0", "What can I use instead of tamarind?")]
    assert qas[0].answer == "Add more of the unsalted base and simmer." and qas[0].kind == "general"


def test_recipe_idea_questions():
    assert suggestion_terms("What can I make with rava and curd?") == ["rava", "curd"]
    assert suggestion_terms("what can i cook with some tomato, onion") == ["tomato", "onion"]
    assert suggestion_terms("Suggest something for breakfast") == ["breakfast"]
    assert suggestion_terms("Any recipes for dinner?") == ["dinner"]
    assert suggestion_terms("How long does tomato rice take?") is None
    assert suggestion_terms("What can I make?") is None


# ---------- tips (AI once per recipe, in the background) ----------

def test_tips_are_written_once_per_recipe_version(tmp_path):
    store = TipStore(tmp_path / "faq")
    calls = []

    async def writer(r):
        calls.append(r.title)
        return RecipeTips(tips=[TipDraft(question=f"What goes with {r.title}?",
                                         other_wordings=[f"Side dish for {r.title}"], answer="Raita.")],
                          goes_with=["Cucumber Raita"])

    tomato = recipe()
    assert asyncio.run(fill_tips([([tomato], store)], writer, pause=0)) == 1
    assert [(qa.id, qa.kind, qa.question, qa.generic) for qa in store.qas(tomato)] == [
        ("tomato-rice#tip-0.0", "tip", "What goes with Tomato Rice?", "What goes with it?"),
        ("tomato-rice#tip-0.1", "tip", "Side dish for Tomato Rice", "Side dish for it")]
    assert store.goes_with("tomato-rice") == ["Cucumber Raita"]
    assert asyncio.run(fill_tips([([tomato], store)], writer, pause=0)) == 0   # nothing new
    changed = recipe(notes="Serve hot.")
    assert asyncio.run(fill_tips([([changed], store)], writer, pause=0)) == 1  # the recipe changed
    assert calls == ["Tomato Rice", "Tomato Rice"]

    asyncio.run(fill_tips([([], store)], writer, pause=0))   # the recipe was removed: its tips go too
    assert store.qas(tomato) == []


def test_failed_tips_wait_before_trying_again(tmp_path):
    store = TipStore(tmp_path / "faq")

    async def failing(r):
        raise AIError("Gemini quota / rate limit reached")

    tomato = recipe()
    assert asyncio.run(fill_tips([([tomato], store)], failing, pause=0)) == 0
    assert not store.needs_tips(tomato)                    # not straight away
    later = datetime.now(timezone.utc) + timedelta(minutes=31)
    assert store.needs_tips(tomato, now=later)             # but after a while


# ---------- the API ----------

class FakeAnswerer:
    """Stands in for the AI: 'cricket' is off topic, 'FAIL' fails. Counts its calls."""

    def __init__(self):
        self.calls = []

    async def __call__(self, question, recipe):
        self.calls.append((question, recipe.title if recipe else None))
        if "FAIL" in question:
            raise AIError("Gemini quota / rate limit reached")   # internal detail, must not reach the page
        if "cricket" in question.lower():
            return NewAnswer(on_topic=False, answer="", faq_question="")
        about = f" for {recipe.title}" if recipe else ""
        return NewAnswer(on_topic=True, answer=f"Answer{about}.", faq_question=f"Tidy: {question}")


@pytest.fixture
def client(tmp_path, monkeypatch):
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    (knowledge / "fixes.md").write_text(KNOWLEDGE, encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_DIR", str(knowledge))
    monkeypatch.setenv("ADMINS", "Alice@Example.com, +91 99999 00000")
    test_client = make_client(tmp_path, monkeypatch)
    answerer = FakeAnswerer()
    monkeypatch.setattr("app.main.make_answerer", lambda settings: answerer)
    with test_client:
        test_client.data_dir = tmp_path / "data"
        test_client.answerer = answerer
        yield test_client


def ask(client, question, headers=ALICE, **extra):
    response = client.post("/api/ask", json={"question": question, **extra}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def last_answer(chat):
    return chat["messages"][-1]


def recipe_id(view, title):
    return next(r["id"] for r in view["recipes"] if r["title"] == title)


def test_ask_about_one_recipe(client):
    view = add(client, "rice.txt", "Tomato Rice\nLemon Rice")
    tomato = {"library": "mine", "id": recipe_id(view, "Tomato Rice")}

    chat = ask(client, "  How long does it   take to make? ", recipe=tomato)
    assert chat["kind"] == "recipe" and chat["title"] == "Tomato Rice"
    assert chat["messages"][0] == {**chat["messages"][0], "role": "user", "text": "How long does it take to make?"}
    answer = last_answer(chat)
    assert answer["kind"] == "recipe" and answer["matched_question"] == "How long does Tomato Rice take to make?"
    assert "10 minutes" in answer["text"]
    assert answer["recipes"] == [{**tomato, "title": "Tomato Rice"}]

    # Same recipe again: the chat continues. "For 6 people" is worked out from the recipe.
    again = ask(client, "Can I make it for 6 people?", recipe=tomato)
    assert again["id"] == chat["id"] and len(again["messages"]) == 4
    assert last_answer(again)["kind"] == "scaled" and "- 3 cup rice" in last_answer(again)["text"]
    assert client.get(f"/api/chats/for-recipe/mine/{tomato['id']}", headers=ALICE).json()["id"] == chat["id"]
    assert client.get("/api/chats/for-recipe/mine/nothing", headers=ALICE).json() is None

    # General kitchen knowledge works inside a recipe too.
    assert last_answer(ask(client, "My curry is too salty", recipe=tomato))["kind"] == "general"


def test_general_questions(client):
    add(client, "shared.txt", "Tomato Rice\nChicken Curry", visibility="shared")

    answer = last_answer(ask(client, "How many people does Chicken Curry serve?"))
    assert answer["kind"] == "recipe" and answer["text"] == "Chicken Curry serves 2."
    assert [r["title"] for r in answer["recipes"]] == ["Chicken Curry"]

    general = ask(client, "What can I use instead of tamarind?")
    assert general["kind"] == "general" and general["recipe"] is None
    assert last_answer(general) == {**last_answer(general), "kind": "general", "recipes": [],
                                    "text": "Lemon juice, added at the end."}

    # Recipe ideas come from the recipe search; the veg / non-veg choice applies.
    ideas = last_answer(ask(client, "What can I make with rice?"))
    assert ideas["kind"] == "suggest" and {r["title"] for r in ideas["recipes"]} == {"Tomato Rice", "Chicken Curry"}
    veg = last_answer(ask(client, "What can I make with rice?", diet="veg"))
    assert [r["title"] for r in veg["recipes"]] == ["Tomato Rice"]

    # "For 4 people" needs a recipe: named, or the one the last answer was about.
    assert last_answer(ask(client, "Make it for 4 people"))["kind"] == "need_recipe"
    chat = ask(client, "How many people does Tomato Rice serve?")
    follow_up = last_answer(ask(client, "and for 4 people?", chat_id=chat["id"]))
    assert follow_up["kind"] == "scaled" and follow_up["text"].startswith("Tomato Rice for 4")


def review(client, headers=ALICE):
    return client.get("/api/admin/review", headers=headers)


def test_new_questions_are_answered_and_wait_for_review(client):
    add(client, "rice.txt", "Tomato Rice", visibility="shared")
    question = "Can I use brown rice in Tomato Rice?"
    answer = last_answer(ask(client, question))
    assert answer["kind"] == "ai" and answer["text"] == "Answer for Tomato Rice."
    assert [r["title"] for r in answer["recipes"]] == ["Tomato Rice"]
    [item] = review(client).json()
    assert item == {**item, "question": f"Tidy: {question}", "asked_as": question, "answer": "Answer for Tomato Rice.",
                    "recipe_id": "tomato-rice", "recipe_title": "Tomato Rice", "asked": 1, "status": "pending"}

    # Asked again (by anyone) before review: the same answer, no second AI call.
    again = last_answer(ask(client, question, headers=BOB))
    assert again["kind"] == "ai" and again["review_id"] == item["id"] and len(client.answerer.calls) == 1
    assert review(client).json()[0]["asked"] == 2

    # Approved (after an edit): from now on it's a stored answer for everyone.
    approved = client.post(f"/api/admin/review/{item['id']}/approve", headers=ALICE,
                           json={"question": question, "answer": "Yes, cook it a little longer."}).json()
    assert approved["recipe_id"] == "tomato-rice" and review(client).json() == []
    stored = last_answer(ask(client, question, headers=BOB))
    assert stored["kind"] == "tip" and stored["text"] == "Yes, cook it a little longer."
    assert [i["question"] for i in client.get("/api/admin/learned", headers=ALICE).json()] == [question]

    # Removed again: back to unknown.
    assert client.delete(f"/api/admin/learned/{approved['id']}", headers=ALICE).json() == {"deleted": True}
    assert last_answer(ask(client, question, headers=BOB))["kind"] == "ai"


def test_general_new_question_and_rejection(client):
    answer = last_answer(ask(client, "How do I keep bananas from going brown?"))
    assert answer["kind"] == "ai" and answer["text"] == "Answer." and answer["recipes"] == []
    [item] = review(client).json()
    assert item["recipe_id"] is None
    assert client.post(f"/api/admin/review/{item['id']}/reject", headers=ALICE).json() == {"rejected": True}
    assert review(client).json() == []
    # Asked again later: answered, but not listed again.
    assert last_answer(ask(client, "How do I keep bananas from going brown?"))["kind"] == "ai"
    assert review(client).json() == []


def test_private_recipe_questions_stay_private(client):
    view = add(client, "mine.txt", "Grandma Rasam")
    rasam = {"library": "mine", "id": recipe_id(view, "Grandma Rasam")}
    answer = last_answer(ask(client, "Can I add garlic to it?", recipe=rasam))
    assert answer["kind"] == "ai" and answer["text"] == "Answer for Grandma Rasam."
    assert review(client).json() == []   # never on the shared list
    # Kept in Alice's own Q&A: next time it's a stored answer.
    again = last_answer(ask(client, "Tidy: Can I add garlic to it?", recipe=rasam))
    assert again["kind"] == "tip" and again["text"] == "Answer for Grandma Rasam."
    assert len(client.answerer.calls) == 1


def test_off_topic_and_ai_failures(client):
    off = last_answer(ask(client, "Who won the cricket match?"))
    assert off["kind"] == "off_topic" and off["text"] is None
    assert review(client).json() == []   # not kept

    failed = ask(client, "FAIL: how do I temper spices?")
    assert last_answer(failed)["kind"] == "unanswered"
    assert "Gemini" not in json.dumps(failed) and "quota" not in json.dumps(failed)
    [item] = review(client).json()          # on the list for the admin to answer
    assert item["answer"] is None and item["asked_as"] == "FAIL: how do I temper spices?"


def feedback(client, chat, helpful, headers=ALICE, index=1):
    return client.post(f"/api/chats/{chat['id']}/messages/{index}/feedback", json={"helpful": helpful},
                       headers=headers)


def test_thumbs_up_teaches_a_wording_and_down_blocks_it(client):
    from app.services.learning import Wordings
    wordings = Wordings(client.data_dir / "shared" / "wordings.json")

    # Same words as the stored question: a 👍 is remembered but there's nothing new to learn.
    exact = ask(client, "What can I use instead of tamarind?")
    assert feedback(client, exact, True).json()["messages"][1]["feedback"] == "up"
    assert wordings.read()["add"] == {}

    # Asked in other words and matched: 👍 adds those words to the shared Q&A (for matching only).
    reworded = ask(client, "What can I use instead of tamarind please?")
    answer = last_answer(reworded)
    assert answer["kind"] == "general" and answer["qa_ref"] == {"store": "shared", "id": "kb:fixes#1.0"}
    feedback(client, reworded, True)
    assert wordings.read()["add"] == {"kb:fixes#1.0": ["What can I use instead of tamarind please?"]}
    feedback(client, reworded, False)   # only the first feedback counts
    assert wordings.read()["not"] == {}

    # A learned wording is shown to others as the original question.
    learned = last_answer(ask(client, "What can I use instead of tamarind please?", headers=BOB))
    assert learned["matched_question"] == "What can I use instead of tamarind?"
    assert learned["qa_ref"] == {"store": "shared", "id": "kb:fixes#1.0"}

    # 👎: that wording no longer matches that answer (and isn't kept as a wording).
    feedback(client, ask(client, "What can I use instead of tamarind please?", headers=BOB), False, headers=BOB)
    assert wordings.blocked("kb:fixes#1.0", "what can i use instead of tamarind please")
    assert wordings.read()["add"]["kb:fixes#1.0"] == []
    assert last_answer(ask(client, "What can I use instead of tamarind please?"))["kind"] == "ai"

    # Feedback on someone else's chat, or on a question, is refused.
    assert feedback(client, reworded, True, headers=BOB).status_code == 404
    assert feedback(client, reworded, True, index=0).status_code == 404


def test_feedback_on_new_answers_is_counted_for_review(client):
    chat = ask(client, "How do I keep bananas from going brown?")
    feedback(client, chat, False)
    assert review(client).json()[0]["not_helpful"] == 1


def test_only_admins_can_review(client):
    assert client.get("/api/me", headers=ALICE).json()["is_admin"] is True
    assert client.get("/api/me", headers=BOB).json()["is_admin"] is False
    for method, path in (("get", "/api/admin/review"), ("get", "/api/admin/learned"),
                         ("post", "/api/admin/review/x/reject"), ("delete", "/api/admin/learned/x")):
        response = getattr(client, method)(path, headers=BOB)
        assert response.status_code == 403 and response.json()["detail"] == {"reason": "not_admin"}
    assert client.post("/api/admin/review/x/approve", json={"question": "q", "answer": "a"},
                       headers=BOB).status_code == 403
    assert client.post("/api/admin/review/nothing/approve", json={"question": "q", "answer": "a"},
                       headers=ALICE).status_code == 404


def test_suggested_questions(client):
    view = add(client, "rice.txt", "Tomato Rice")
    general = client.get("/api/ask/questions", headers=ALICE).json()
    assert general == ["How do I fix a curry that is too salty?", "What can I use instead of tamarind?"]
    for_recipe = client.get(f"/api/ask/questions?library=mine&recipe_id={recipe_id(view, 'Tomato Rice')}",
                            headers=ALICE).json()
    assert "How long does Tomato Rice take to make?" in for_recipe
    assert "Can I make Tomato Rice for 6 people?" in for_recipe
    assert client.get("/api/ask/questions?library=mine&recipe_id=nothing", headers=ALICE).status_code == 404


def test_chats_are_saved_per_person(client):
    first = ask(client, "What can I use instead of tamarind?")
    second = ask(client, "My curry is too salty")
    chats = client.get("/api/chats", headers=ALICE).json()
    assert [c["id"] for c in chats] == [second["id"], first["id"]]     # most recent first
    assert chats[0]["questions"] == 1 and "messages" not in chats[0]
    assert client.get(f"/api/chats/{first['id']}", headers=ALICE).json()["messages"][0]["text"] == \
        "What can I use instead of tamarind?"

    # Bob can't see or delete Alice's chats.
    assert client.get("/api/chats", headers=BOB).json() == []
    assert client.get(f"/api/chats/{first['id']}", headers=BOB).status_code == 404
    assert client.delete(f"/api/chats/{first['id']}", headers=BOB).status_code == 404
    assert client.post("/api/ask", json={"question": "Hi", "chat_id": first["id"]}, headers=BOB).status_code == 404

    assert client.delete(f"/api/chats/{first['id']}", headers=ALICE).json() == {"deleted": True}
    assert [c["id"] for c in client.get("/api/chats", headers=ALICE).json()] == [second["id"]]


def test_ask_error_codes(client):
    def reason(**body):
        return client.post("/api/ask", json=body, headers=ALICE).json()["detail"]

    assert reason(question="   ") == {"reason": "empty_question"}
    assert reason(question="x" * 501)["reason"] == "question_too_long"
    assert reason(question="hi", diet="fish") == {"reason": "bad_diet"}
    assert reason(question="hi", recipe={"library": "shared", "id": "nothing"}) == {"reason": "not_found"}
    assert client.post("/api/ask", json={"question": "hi"}).status_code == 401
