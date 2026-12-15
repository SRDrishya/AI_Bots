"""Turns one recipe file (text, PDF or image) into structured recipes with AI."""
from __future__ import annotations

from pathlib import Path

from app.models import ExtractedRecipes, RecipeDraft
from app.services import ai
from app.services.parser import parse_recipe_text
from app.services.reader import read_source

# Bump this when the prompt or recipe format changes: every file is then converted again
# automatically on the next scan, so old recipes pick up the improvement.
CONVERTER_VERSION = 2

PROMPT = """You are reading a recipe file for a home cooking assistant. The file above may be typed notes, \
a chat message, a cookbook page, a PDF or a photo of a handwritten card. It may hold one recipe, several, or none.

Convert every recipe in it into the given JSON format.

Rules:
- Use only what the file says. Do not add ingredients, steps, quantities or times that are not in it. \
If something is missing, use null (or an empty list).
- Write in clear, tidy English even if the file is casual, all lowercase, or mixes languages (translate it). \
Title in Title Case. Keep dish names as people commonly say them (e.g. "Rasam", "Pongal", "Chitranna").
- Ingredient names: common English names, lowercase, singular where natural ("tomato", "toor dal", \
"curry leaves", "green chilli"). Put preparation like "finely chopped" in `note`, not in the name. \
List ingredients used in tempering or garnish too.
- Steps: one action per step, in order, as a short instruction that starts with a capital letter and \
ends with a full stop. Split long paragraphs into steps. If an ingredient line hides a preparation step \
(e.g. "rice 1 cup, wash and soak 20 mins"), also add it as a step in the right place, usually first.
- Keep every time and doneness cue in the step text ("Fry the onion for 3 minutes until soft."), even \
when you also set timer_minutes. The cook reads the text; the timer is extra.
- timer_minutes: only when a step states a duration ("soak for 20 minutes" -> 20, "1 hour" -> 60, \
"5-6 mins" -> 6). Pressure-cooker whistles are not minutes: keep them in the text and leave the timer null.
- total_minutes: only if the file states the total time (e.g. "takes 45 minutes", or prep + cook times). \
Never add up step timers yourself; otherwise null.
- servings: the number the file gives; for a range like "2-3" use the larger number.
- diet: veg (no meat, fish or egg), egg (egg but no meat or fish), non-veg (meat or fish), vegan \
(no animal products at all, including dairy and ghee). Null if you can't tell.
- tags: a few short lowercase tags such as meal type (breakfast, lunch, snack), dish type (curry, rice, \
chutney) and style (one-pot, quick).
- notes: tips, variations and serving suggestions from the file. Do not repeat what is already in \
another field.
- If the file has no recipe at all, return an empty list.
"""


CODE_READER = "code"   # what converted_by says for recipes read by parser.py (never shown to people)


async def convert_file(path: Path) -> tuple[list[RecipeDraft], str]:
    """-> (recipes found in the file, what read it). Raises UnsupportedFile or AIError.

    Tidy text files are read by code (parser.py: free and instant); anything code isn't confident
    about, and every PDF and photo, is read by AI."""
    source = read_source(path)
    if source.is_text:
        parsed = parse_recipe_text(source.text)
        if parsed:
            return parsed, CODE_READER
    result, model = await ai.extract_json(source=source, prompt=PROMPT, schema=ExtractedRecipes)
    recipes = [r for r in result.recipes if r.title.strip() and (r.ingredients or r.steps)]
    return recipes, model
