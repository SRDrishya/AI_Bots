"""Turns one recipe file (text, PDF or image) into structured recipes with AI."""
from __future__ import annotations

from pathlib import Path

from app.models import ExtractedRecipes, RecipeDraft
from app.services import ai
from app.services.reader import read_source

PROMPT = """You are reading a recipe file for a home cooking assistant. The file above may be typed notes, \
a chat message, a cookbook page, a PDF or a photo of a handwritten card. It may hold one recipe, several, or none.

Convert every recipe in it into the given JSON format.

Rules:
- Use only what the file says. Do not add ingredients, steps, quantities or times that are not in it. \
If something is missing, use null (or an empty list).
- Write in English. Keep dish names as people commonly say them (e.g. "Rasam", "Pongal"). If the file is \
in another language or mixes languages, translate it.
- Ingredient names: common English names, lowercase, singular where natural ("tomato", "toor dal", \
"curry leaves", "green chilli"). Put preparation like "finely chopped" in `note`, not in the name. \
List ingredients used in tempering or garnish too.
- Steps: one action per step, in order, as a short clear instruction. Split long paragraphs into steps.
- timer_minutes: only when a step states a duration ("soak for 20 minutes" -> 20, "1 hour" -> 60, \
"2-3 min" -> 3). Pressure-cooker whistles are not minutes: keep them in the text and leave the timer null.
- total_minutes: only if the file gives it, or every timed step adds up clearly; otherwise null.
- diet: veg (no meat, fish or egg), egg (egg but no meat or fish), non-veg (meat or fish), vegan \
(no animal products at all, including dairy and ghee). Null if you can't tell.
- tags: a few short lowercase tags such as meal type (breakfast, lunch, snack), dish type (curry, rice, \
chutney) and style (one-pot, quick).
- If the file has no recipe at all, return an empty list.
"""


async def convert_file(path: Path) -> tuple[list[RecipeDraft], str]:
    """-> (recipes found in the file, AI model that read it). Raises UnsupportedFile or AIError."""
    source = read_source(path)
    result, model = await ai.extract_json(source=source, prompt=PROMPT, schema=ExtractedRecipes)
    recipes = [r for r in result.recipes if r.title.strip() and (r.ingredients or r.steps)]
    return recipes, model
