"""Folder watcher tests with a fake converter (no AI calls)."""
import asyncio
import os
import time
from pathlib import Path

import pytest

from app.models import Ingredient, RecipeDraft, Step
from app.services.errors import AIError
from app.services.library import RecipeLibrary, slugify


def draft(title: str) -> RecipeDraft:
    return RecipeDraft(
        title=title, description=None, cuisine=None, diet="veg", tags=[], servings=2, total_minutes=None,
        ingredients=[Ingredient(name="rice", quantity="1", unit="cup", note=None, optional=False)],
        steps=[Step(text="Cook the rice", timer_minutes=15)], notes=None,
    )


class FakeConverter:
    """Each line of a file is one recipe title; a file containing FAIL raises an AI error."""

    def __init__(self):
        self.calls: list[str] = []

    async def __call__(self, path: Path):
        self.calls.append(path.name)
        text = path.read_text(encoding="utf-8")
        if "FAIL" in text:
            raise AIError("AI is down")
        return [draft(line.strip()) for line in text.splitlines() if line.strip()], "fake-model"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    old = time.time() - 60   # look "settled", not mid-copy
    os.utime(path, (old, old))


@pytest.fixture
def setup(tmp_path):
    converter = FakeConverter()
    library = RecipeLibrary(tmp_path / "recipes", tmp_path / "data", converter=converter, ai_ready=lambda: True)
    return library, converter, tmp_path / "recipes"


def scan(library, **kwargs):
    return asyncio.run(library.scan(**kwargs))


def test_new_file_is_converted(setup):
    library, converter, folder = setup
    write(folder / "rice.txt", "Tomato Rice")
    assert scan(library)["new"] == 1
    recipes = library.list_recipes()
    assert [r.id for r in recipes] == ["tomato-rice"]
    assert recipes[0].source_file == "rice.txt"
    assert recipes[0].steps[0].timer_minutes == 15


def test_unchanged_file_is_not_converted_again(setup):
    library, converter, folder = setup
    write(folder / "rice.txt", "Tomato Rice")
    scan(library)
    scan(library)
    assert converter.calls == ["rice.txt"]


def test_manifest_survives_restart(setup, tmp_path):
    library, converter, folder = setup
    write(folder / "rice.txt", "Tomato Rice")
    scan(library)
    restarted = RecipeLibrary(folder, tmp_path / "data", converter=converter, ai_ready=lambda: True)
    scan(restarted)
    assert converter.calls == ["rice.txt"]


def test_changed_file_replaces_its_recipes(setup):
    library, converter, folder = setup
    write(folder / "rice.txt", "Tomato Rice")
    scan(library)
    write(folder / "rice.txt", "Lemon Rice")
    assert scan(library)["updated"] == 1
    assert [r.id for r in library.list_recipes()] == ["lemon-rice"]


def test_deleted_file_removes_its_recipes(setup):
    library, converter, folder = setup
    write(folder / "rice.txt", "Tomato Rice")
    scan(library)
    (folder / "rice.txt").unlink()
    assert scan(library)["removed"] == 1
    assert library.list_recipes() == []


def test_one_file_can_hold_several_recipes_and_ids_stay_unique(setup):
    library, converter, folder = setup
    write(folder / "chutneys.txt", "Coconut Chutney\nTomato Chutney")
    write(folder / "more/chutney.txt", "Coconut Chutney")
    scan(library)
    ids = sorted(r.id for r in library.list_recipes())
    assert ids == ["coconut-chutney", "coconut-chutney-2", "tomato-chutney"]


def test_failed_file_is_not_retried_on_every_scan(setup):
    library, converter, folder = setup
    write(folder / "bad.txt", "FAIL")
    assert scan(library)["failed"] == 1
    scan(library)
    assert converter.calls == ["bad.txt"]            # not retried on the next scan
    scan(library, retry_failed=True)
    assert converter.calls == ["bad.txt", "bad.txt"]  # retried on "Check folder now"
    record = library.file_records()[0]
    assert record.status == "failed" and record.error == "AI is down"


def test_failed_file_is_retried_by_itself_after_a_while(setup):
    # e.g. the AI's daily allowance ran out: the file is converted once it's back, without anyone acting.
    library, converter, folder = setup
    write(folder / "bad.txt", "FAIL")
    scan(library)
    record = library._records["bad.txt"]
    record.processed_at = "2000-01-01T00:00:00+00:00"   # failed long ago
    scan(library)
    assert converter.calls == ["bad.txt", "bad.txt"]


def test_unsupported_and_hidden_files(setup):
    library, converter, folder = setup
    write(folder / "notes.docx", "x")
    write(folder / ".hidden.txt", "Secret Rice")
    scan(library)
    assert converter.calls == []
    assert [(r.file, r.status) for r in library.file_records()] == [("notes.docx", "unsupported")]


def test_file_still_being_copied_is_skipped(setup):
    library, converter, folder = setup
    (folder / "new.txt").write_text("Fresh Rice", encoding="utf-8")   # modified just now
    scan(library)
    assert converter.calls == []


def test_files_wait_until_ai_is_set_up(tmp_path):
    converter = FakeConverter()
    key_added = False
    library = RecipeLibrary(tmp_path / "recipes", tmp_path / "data", converter=converter,
                            ai_ready=lambda: key_added)
    write(tmp_path / "recipes" / "card.jpg", "Tomato Rice")   # a photo needs the AI
    write(tmp_path / "recipes" / "rice.txt", "Lemon Rice")    # text: code may read it without AI
    assert scan(library)["waiting"] == 1
    assert library.waiting == ["card.jpg"] and converter.calls == ["rice.txt"]
    key_added = True
    assert scan(library)["new"] == 1              # picked up on its own, no manual retry needed
    assert library.waiting == [] and converter.calls == ["rice.txt", "card.jpg"]


def test_improved_converter_reconverts_existing_files(tmp_path):
    converter = FakeConverter()
    folder, data = tmp_path / "recipes", tmp_path / "data"
    write(folder / "rice.txt", "Tomato Rice")
    scan(RecipeLibrary(folder, data, converter=converter, ai_ready=lambda: True, converter_version=1))
    scan(RecipeLibrary(folder, data, converter=converter, ai_ready=lambda: True, converter_version=1))
    assert converter.calls == ["rice.txt"]
    scan(RecipeLibrary(folder, data, converter=converter, ai_ready=lambda: True, converter_version=2))
    assert converter.calls == ["rice.txt", "rice.txt"]


def test_slugify():
    assert slugify("Paneer Butter Masala!") == "paneer-butter-masala"
    assert slugify("???") == "recipe"
