"""Recipe format.

Every recipe file (text, PDF or image) is converted by AI into `Recipe` objects. The structure is
what the later parts build on: ingredient names for "what can I cook with what I have", steps for
cook-along, and `timer_minutes` on a step for kitchen timers.

`RecipeDraft` is what the AI fills in; `Recipe` adds the fields the app sets (id, source file).
All draft fields are required-but-nullable so the same schema works for Gemini and Claude
structured output.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, computed_field

Diet = Literal["veg", "egg", "non-veg", "vegan"]


class Ingredient(BaseModel):
    name: str = Field(description="Common English name, lowercase, e.g. 'tomato', 'toor dal', 'curry leaves'")
    quantity: str | None = Field(description="Amount as written, e.g. '2', '1/2', 'a handful'; null if not given")
    unit: str | None = Field(description="e.g. 'cup', 'tsp', 'g', 'medium'; null if none")
    note: str | None = Field(description="Preparation or detail, e.g. 'finely chopped'; null if none")
    optional: bool = Field(description="True only if the recipe says it is optional")


class Step(BaseModel):
    text: str = Field(description="One cooking step, as a clear instruction")
    timer_minutes: float | None = Field(
        description="Minutes to wait/cook if the step states a duration (e.g. 'soak 20 min' -> 20); "
                    "null if no duration is written")


class RecipeDraft(BaseModel):
    title: str
    description: str | None = Field(description="One-line description, only from the source; null if none")
    cuisine: str | None = Field(description="e.g. 'South Indian', 'Punjabi'; null if unclear")
    diet: Diet | None = Field(description="From the ingredients: veg, egg, non-veg or vegan; null if unclear")
    tags: list[str] = Field(description="Short lowercase tags such as 'breakfast', 'one-pot', 'curry'")
    servings: int | None
    total_minutes: int | None = Field(description="Total time if written or clearly summed from step times")
    ingredients: list[Ingredient]
    steps: list[Step]
    notes: str | None = Field(description="Tips, variations or serving suggestions from the source")


class ExtractedRecipes(BaseModel):
    """AI output for one file: a file can hold zero, one or several recipes."""
    recipes: list[RecipeDraft]


TimeSource = Literal["stated", "steps"]


def recipe_time(recipe: RecipeDraft) -> tuple[int | None, TimeSource | None]:
    """Total time in minutes and where it comes from:
      stated  the recipe gives its total time
      steps   added up from the step timers; steps without a time aren't counted,
              so it's the least the recipe takes ("21+ min")
    (None, None) when the recipe has neither."""
    if recipe.total_minutes:
        return recipe.total_minutes, "stated"
    from_steps = sum(step.timer_minutes or 0 for step in recipe.steps)
    if from_steps:
        return max(1, round(from_steps)), "steps"
    return None, None


class PublicRecipe(RecipeDraft):
    """What the API returns: the recipe without internal details (source file, AI model)."""
    id: str

    @computed_field
    @property
    def time_minutes(self) -> int | None:
        return recipe_time(self)[0]

    @computed_field
    @property
    def time_source(self) -> TimeSource | None:
        return recipe_time(self)[1]


class Recipe(RecipeDraft):
    id: str
    source_file: str        # file name inside the recipes folder
    converted_at: str       # ISO time
    converted_by: str       # which AI model did the conversion


FileStatus = Literal["converted", "failed", "no_recipe", "unsupported"]


class FileRecord(BaseModel):
    """One entry per file in the recipes folder, so the app knows what it has already processed."""
    file: str
    sha256: str
    status: FileStatus
    recipe_ids: list[str] = []
    error: str | None = None
    processed_at: str
    converter_version: int = 1   # files read by an older converter are converted again
