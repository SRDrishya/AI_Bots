"""Reads tidy text recipes with code, so they don't need AI (free and instant).

Handles the common layouts people type:

    Pepper Chicken Fry                 <- title (first line; "title - description" is split)
    A dry, spicy fry. Serves 3.        <- description, servings, total time
    Ingredients                        <- optional headings (Ingredients / Method / Steps ...)
    chicken 500 g, curry cut           <- "name amount unit, note"
    - Tomatoes - 4 large, chopped      <- "name - amount unit, note", bullets are fine
    1 cup grated coconut               <- "amount unit name"
    For marinade: curd 1/2 cup, ...    <- several ingredients on one line
    salt to taste
    Method
    1. Heat oil in a pan ...           <- steps, numbered or one per line; "5 minutes" -> a timer
    Notes: goes well with raita        <- notes / serving suggestions

parse_recipe_text() returns the recipe only when it's confident: a title, at least MIN_INGREDIENTS
ingredients, most of them with amounts, at least MIN_STEPS steps, one recipe per file, and nothing
that looks out of place. Anything else (chats, several recipes in a file, paragraphs, other
languages, photos, PDFs) goes to the AI as before.
"""
from __future__ import annotations

import re

from app.models import Ingredient, RecipeDraft, Step

MIN_INGREDIENTS = 3
MIN_STEPS = 2
MIN_WITH_AMOUNT = 0.6          # share of ingredients that need an amount (salt "to taste" counts)
MAX_INGREDIENT_LINE = 140

UNITS = ["tablespoons", "tablespoon", "teaspoons", "teaspoon", "tbsp", "tbs", "tsp", "cups", "cup", "grams", "gram",
         "gms", "gm", "g", "kg", "kilograms", "ml", "litres", "litre", "liters", "liter", "l", "pinches", "pinch",
         "pieces", "piece", "pcs", "cloves", "clove", "sprigs", "sprig", "inch", "inches", "cm", "handful", "bunch",
         "sticks", "stick", "leaves", "small", "medium", "large", "big", "nos", "no", "slices", "slice", "drops",
         "cans", "can", "packet", "packets", "glass", "glasses", "bowl", "bowls"]
SIZE_WORDS = {"small", "medium", "large", "big"}
WORD_AMOUNTS = r"a few|few|a handful|handful|a pinch|pinch|a little|little|some|a dash|dash|half"
NUMBER = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|[½¼¾⅓⅔]|\d+[½¼¾])"
AMOUNT = rf"(?:{NUMBER}(?:\s*(?:-|–|to)\s*{NUMBER})?|{WORD_AMOUNTS})"
UNIT = r"(?:" + "|".join(sorted(UNITS, key=len, reverse=True)) + r")\.?"
AMOUNT_RE = re.compile(rf"(?<![\w/])(?P<amount>{AMOUNT})(?:\s*(?P<unit>{UNIT}))?(?:\s+(?P<unit2>{UNIT}))?(?![\w/])",
                       re.IGNORECASE)
NO_AMOUNT_NOTES = re.compile(r"\b(to taste|as needed|as required|as per taste|for garnish(?:ing)?|for (?:deep )?frying|"
                             r"for greasing|for tempering|optional)\b", re.IGNORECASE)
PREP_WORDS = re.compile(r"\b(chopped|sliced|diced|minced|grated|cut|washed|drained|soaked|crushed|slit|peeled|"
                        r"boiled|ground|roasted|beaten|whisked|cubed|halved|torn|finely|roughly|thinly|optional|"
                        r"fresh|or|to taste|for|wash|soak|rinse|chop|slice|pieces?|deseeded|trimmed|cleaned)\b",
                        re.IGNORECASE)
# A comma part that starts like this describes the ingredient before it ("cut into 3-inch pieces").
NOTE_PART = re.compile(r"^(?:cut|chopped|sliced|diced|minced|grated|washed|wash|drained|soaked|soak|crushed|slit|"
                       r"peeled|boiled|ground|roasted|beaten|whisked|cubed|halved|finely|roughly|thinly|small|"
                       r"medium|large|big|bite|about|approx|around|at room|room|kept|deseeded|trimmed|cleaned|"
                       r"rinsed|without|with|in|into|or|and|such as|like|optional|fresh(?:ly)?|preferably)\b",
                       re.IGNORECASE)
DURATION_AFTER = re.compile(r"^\s*(?:hours?|hrs?|minutes?|mins?|min|seconds?|secs?)\b", re.IGNORECASE)
META_LINE = re.compile(r"^(?:serves?|servings?|yield|makes|total time|prep(?:aration)? time|cook(?:ing)? time|"
                       r"time|takes)\b", re.IGNORECASE)

HEADINGS = {
    "ingredients": re.compile(r"^(?:ingredients?|what you need|you will need|items)\s*:?$", re.IGNORECASE),
    "steps": re.compile(r"^(?:method|steps|directions|instructions|preparation|procedure|how to (?:make|cook)(?: it)?)"
                        r"\s*:?$", re.IGNORECASE),
    "notes": re.compile(r"^(?:notes?|tips?|serving suggestions?)\s*:?$", re.IGNORECASE),
}
NOTE_START = re.compile(r"^(?:notes?|tips?|serve (?:it )?(?:hot )?with|serve with|goes well with|goes nicely with|"
                        r"nice with|you can also|leftovers)\b", re.IGNORECASE)
STEP_VERBS = re.compile(
    r"^(?:heat|add|mix|fry|deep fry|cook|drop|drain|serve|pressure|let|fluff|top|marinate|grind|temper|pour|boil|stir|"
    r"soak|wash|rinse|remove|garnish|transfer|keep|take|switch|bring|cover|open|close|put|place|cut|chop|beat|whisk|"
    r"spread|flip|toss|saute|sauté|rest|roast|blend|strain|simmer|season|sprinkle|combine|knead|roll|shape|steam|"
    r"bake|grill|in (?:a|another|the) (?:pan|kadai|bowl|cooker|pot)|once|when|after|now|then|meanwhile|lastly|"
    r"finally|first|next|turn|reduce|increase|lower|check|taste|wait|allow|leave|make|prepare|dry|slice|squeeze|"
    r"switch off|enjoy|tear|crush|pound|layer|arrange|dip|coat|press|melt|warm|reheat)\b", re.IGNORECASE)
NON_VEG = re.compile(r"\b(chicken|mutton|lamb|goat|fish|prawns?|shrimps?|crabs?|beef|pork|meat|keema|kheema|"
                     r"squid|anchov\w*|sardines?|mackerel|tuna|salmon|bacon|ham|sausages?)\b", re.IGNORECASE)
EGG = re.compile(r"\b(eggs?|mutta)\b", re.IGNORECASE)
MULTI_RECIPE = re.compile(r"^\s*(?:={2,}|-{3,}|\*{3,})|={3,}\s*$", re.MULTILINE)
CHAT_LINE = re.compile(r"^\[?\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", re.MULTILINE)
TIME_RE = re.compile(r"(?P<a>\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(?P<b>\d+(?:\.\d+)?))?\s*"
                     r"(?P<unit>hours?|hrs?|minutes?|mins?|min)\b", re.IGNORECASE)
SERVES_RE = re.compile(r"\bserves?\s*:?\s*(\d+)(?:\s*(?:-|–|to)\s*(\d+))?|\b(?:for|feeds)\s+(\d+)\s+(?:people|persons)\b",
                       re.IGNORECASE)
TOTAL_RE = re.compile(r"\b(?:total time|takes(?: about| around)?|ready in|time)\b[^.\n|]*?"
                      r"(?:(\d+)\s*(?:hours?|hrs?))?\s*(?:(\d+)\s*(?:minutes?|mins?))?", re.IGNORECASE)


# ---------- small helpers ----------

def _clean_line(line: str) -> str:
    line = line.strip()
    line = re.sub(r"^#+\s*", "", line)                     # markdown headings
    line = re.sub(r"^>\s*", "", line)                       # quotes
    line = re.sub(r"\*\*(.*?)\*\*|__(.*?)__", lambda m: m.group(1) or m.group(2), line)   # bold
    return line.strip()


def _strip_bullet(line: str) -> tuple[str, bool]:
    """Removes '- ', '* ', '1.', '1)', 'Step 1:' -> (text, was numbered)."""
    numbered = re.match(r"^(?:step\s*)?\d+\s*[.):-]\s*", line, re.IGNORECASE)
    if numbered:
        return line[numbered.end():].strip(), True
    return re.sub(r"^[-*•·]\s+", "", line).strip(), False


def _sentence(text: str) -> str:
    text = " ".join(text.split()).strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def _minutes(text: str) -> float | None:
    """The time a step states ('5-6 mins' -> 6, '1 hour' -> 60); None without one. Whistles aren't minutes."""
    found = None
    for match in TIME_RE.finditer(text):
        value = float(match.group("b") or match.group("a"))
        if match.group("unit").lower().startswith(("hour", "hr")):
            value *= 60
        found = value if found is None else found
    return found


def _split_outside_brackets(text: str, separator: str = ",") -> list[str]:
    parts, depth, current = [], 0, []
    for char in text:
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        if char == separator and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


# ---------- ingredients ----------

def _ingredient(segment: str, group_note: str | None = None) -> Ingredient | None:
    """One ingredient from 'chicken 500 g', 'Tomatoes - 4 large', '1 cup grated coconut', 'salt to taste'."""
    notes = []
    optional = False
    for inner in re.findall(r"\(([^)]*)\)", segment):
        if re.search(r"\boptional\b", inner, re.IGNORECASE):
            optional = True
            inner = re.sub(r"\boptional\b[,;]?\s*", "", inner, flags=re.IGNORECASE).strip(" ,;")
        if inner:
            notes.append(inner)
    text = re.sub(r"\([^)]*\)", " ", segment)
    if re.search(r"\boptional\b", text, re.IGNORECASE):
        optional = True
        text = re.sub(r",?\s*\boptional\b", "", text, flags=re.IGNORECASE)
    text = " ".join(text.replace(" - ", " ").replace(" – ", " ").split()).strip(" ,;:-")
    if not text:
        return None

    quantity = unit = None
    match = AMOUNT_RE.search(text)
    if match and DURATION_AFTER.match(text[match.end():]):
        return None   # "soak 20 mins": a step, not an amount
    if match and match.start() == 0:                 # "1 cup grated coconut"
        quantity, unit = match.group("amount"), _units(match)
        name = text[match.end():].strip()
    elif match:                                       # "chicken 500 g, curry cut"
        quantity, unit = match.group("amount"), _units(match)
        name, rest = text[:match.start()].strip(), text[match.end():].strip()
        if rest:
            rest = re.sub(r"^ones?\b\s*", "", rest)   # "3 big ones chopped"
            if rest:
                notes.insert(0, rest)
    else:                                             # "salt to taste", "coriander leaves for garnish"
        name = text
        special = NO_AMOUNT_NOTES.search(name)
        if special:
            notes.insert(0, name[special.start():].strip())
            name = name[:special.start()].strip()
    name = re.sub(r"^(?:of|the)\s+", "", name, flags=re.IGNORECASE).strip(" ,;:-")
    about = re.search(r"\s+(about|approx\.?|approximately|around|roughly)$", name, re.IGNORECASE)
    if about:
        notes.insert(0, about.group(1).lower())
        name = name[:about.start()]
    name = name.lower()
    if not name or len(name.split()) > 6 or not re.search(r"[a-z]", name):
        return None
    if quantity and quantity.lower() in ("few", "handful", "pinch", "little", "dash"):
        quantity = f"a {quantity.lower()}"
    if group_note:
        notes.append(group_note)
    note = ", ".join(n for n in notes if n) or None
    return Ingredient(name=name, quantity=quantity, unit=unit, note=note, optional=optional)


def _units(match: re.Match) -> str | None:
    units = [u.rstrip(".").lower() for u in (match.group("unit"), match.group("unit2")) if u]
    return " ".join(units) or None


def _has_amount(segment: str) -> bool:
    return bool(AMOUNT_RE.search(re.sub(r"\([^)]*\)", " ", segment)))


def parse_ingredient_line(line: str) -> list[Ingredient] | None:
    """One line -> its ingredients. 'For marinade: curd 1/2 cup, ...' and 'cinnamon 1 piece, cloves 3'
    hold several; 'chicken 500 g, curry cut, washed' is one with a note. None if it isn't a list item."""
    line, _ = _strip_bullet(line)
    if not line or len(line) > MAX_INGREDIENT_LINE * 3:
        return None
    if META_LINE.match(line):
        return None   # "Serves 4 | total time 1 hour": about the recipe, not an ingredient
    group_note = None
    label = re.match(r"^([a-z][a-z ]{1,28})\s*:\s*(.+)$", line, re.IGNORECASE)
    if label and _has_amount(label.group(2)):          # "For marinade: curd 1/2 cup, ..." / "Whole spices: bay leaf 1"
        group_note = label.group(1).strip().lower()
        line = label.group(2)
    elif label:                                         # "Salt: to taste"
        line = f"{label.group(1)} {label.group(2)}"
    segments = [part for segment in _split_outside_brackets(line) for part in re.split(r"\s+\+\s+", segment)]
    items: list[list[str]] = []
    for segment in segments:
        amount = AMOUNT_RE.search(re.sub(r"\([^)]*\)", " ", segment))
        real_amount = bool(amount) and not DURATION_AFTER.match(re.sub(r"\([^)]*\)", " ", segment)[amount.end():])
        if items and (NOTE_PART.match(segment) or not real_amount and PREP_WORDS.search(segment)):
            starts_new = False   # "curry cut", "washed and soaked 30 minutes", "medium pieces"
        else:
            starts_new = real_amount or not items or (len(segment.split()) <= 2 and not PREP_WORDS.search(segment))
        if starts_new:
            items.append([segment])
        else:
            items[-1].append(segment)   # "curry cut", "washed and drained": notes of the one before
    found = []
    for parts in items:
        ingredient = _ingredient(parts[0], group_note)
        if ingredient is None:
            return None
        extra = [p for p in parts[1:] if p]
        if extra:
            ingredient.note = ", ".join([ingredient.note, *extra] if ingredient.note else extra)
        found.append(ingredient)
    return found or None


# Words that start steps but also ingredient names ("dry red chillies 2", "top sirloin"): with an amount
# right after the name, the line is an ingredient.
AMBIGUOUS_VERBS = {"dry", "top", "rest", "press", "steam", "roll", "dip", "coat", "layer", "crush", "slice", "taste",
                   "warm", "check", "first", "next", "turn", "make"}


def _looks_like_step(line: str) -> bool:
    text, numbered = _strip_bullet(line)
    if numbered:
        return True
    verb = STEP_VERBS.match(text)
    if verb:
        first = text.split()[0].lower().strip(",.")
        if first in AMBIGUOUS_VERBS and _has_amount(text) and "." not in text.rstrip("."):
            return False
        return True
    return len(text) > MAX_INGREDIENT_LINE and "." in text


# ---------- the whole recipe ----------

def parse_recipe_text(text: str) -> list[RecipeDraft] | None:
    """The recipe in a tidy text file, or None when code can't be sure (then the AI reads it)."""
    if MULTI_RECIPE.search(text) or len(CHAT_LINE.findall(text)) >= 2:
        return None   # several recipes in one file, or a chat: needs the AI
    lines = [_clean_line(line) for line in text.replace("\r\n", "\n").split("\n")]
    lines = [line for line in lines if line]
    if len(lines) < MIN_INGREDIENTS + MIN_STEPS + 1:
        return None

    title_line = lines[0]
    description = None
    title = title_line
    split = re.match(r"^(.{3,60}?)\s+[-–|:]\s+(.+)$", title_line)
    if split and len(split.group(1).split()) <= 6:
        title, description = split.group(1).strip(), split.group(2).strip()
    words = re.findall(r"[A-Za-z]+", title)
    if title.isupper() or (len(words) > 1 and sum(w.isupper() for w in words) >= len(words) / 2):
        title = re.sub(r"[A-Za-z]+", lambda m: m.group().capitalize() if m.group().isupper() else m.group(), title)
    title = title.strip(" .:-")
    if not re.search(r"[A-Za-z]", title) or len(title) > 80 or HEADINGS["ingredients"].match(title):
        return None

    section = "intro"
    intro: list[str] = []
    ingredients: list[Ingredient] = []
    steps: list[Step] = []
    notes: list[str] = []
    for line in lines[1:]:
        heading = next((name for name, pattern in HEADINGS.items() if pattern.match(line.rstrip(":").strip())
                        or pattern.match(line)), None)
        if heading:
            section = heading
            continue
        if section != "steps" and section != "notes" and NOTE_START.match(line) and ingredients and steps:
            section = "notes"
        if section in ("steps",) and NOTE_START.match(_strip_bullet(line)[0]):
            section = "notes"
        if section == "notes":
            notes.append(re.sub(r"^(?:notes?|tips?)\s*:\s*", "", line, flags=re.IGNORECASE))
            continue
        if section in ("intro", "ingredients"):
            if section == "intro" and _looks_like_step(line) and ingredients:
                section = "steps"
            elif section == "ingredients" and _looks_like_step(line):
                section = "steps"
            elif META_LINE.match(line) and section == "intro":
                intro.append(line)
                continue
            else:
                found = parse_ingredient_line(line)
                if found and len(line) <= MAX_INGREDIENT_LINE * 3 and not (section == "intro" and _is_intro_sentence(line)):
                    ingredients.extend(found)
                    if section == "intro":
                        section = "ingredients"
                    continue
                if section == "intro" and not ingredients:
                    intro.append(line)
                    continue
                if section == "ingredients" and not _looks_like_step(line):
                    return None   # a line that's neither an ingredient nor a step: not sure
                section = "steps"
        if section == "steps":
            body, _ = _strip_bullet(line)
            if NOTE_START.match(body):
                notes.append(body)
                section = "notes"
                continue
            serves_here = SERVES_RE.search(body)
            if serves_here and len(body) - serves_here.end() < 3:   # "... serves 3-4." at the end of a step
                intro.append(body[serves_here.start():])
                body = body[:serves_here.start()].strip(" .,")
            if body:
                steps.append(Step(text=_sentence(body), timer_minutes=_minutes(body)))

    if len(ingredients) < MIN_INGREDIENTS or len(steps) < MIN_STEPS:
        return None
    with_amount = sum(1 for i in ingredients if i.quantity or (i.note and NO_AMOUNT_NOTES.search(i.note))
                      or i.name in ("salt", "water", "oil"))
    if with_amount / len(ingredients) < MIN_WITH_AMOUNT:
        return None

    intro_text = " ".join(intro)
    servings = _servings(" ".join([intro_text, *notes, title_line]))
    total = _total_minutes(intro_text)
    if intro:
        sentences = [s for s in intro if not SERVES_RE.fullmatch(s.strip(" .")) and not s.lower().startswith("serves")]
        first = next((s for s in sentences if len(s.split()) >= 3), None)
        if first and not description:
            description = re.split(r"(?<=[.!?])\s+(?=serves|takes|total)", first, flags=re.IGNORECASE)[0].strip()
    all_text = " ".join(i.name for i in ingredients)
    diet = "non-veg" if NON_VEG.search(all_text) or NON_VEG.search(title) else "egg" if EGG.search(all_text) else "veg"
    return [RecipeDraft(title=title, description=_sentence(description) if description else None, cuisine=_cuisine(text),
                        diet=diet, tags=_tags(title), servings=servings, total_minutes=total,
                        ingredients=ingredients, steps=steps,
                        notes=" ".join(_sentence(n) for n in notes) or None)]


def _is_intro_sentence(line: str) -> bool:
    """'A simple everyday curry. Serves 4.' is a description, not an ingredient."""
    return len(line.split()) >= 7 and bool(re.search(r"[.!?]\s|[.!?]$", line)) and not re.search(r"\d+\s*(?:g|kg|ml|cup|tsp|tbsp)\b", line)


def _servings(text: str) -> int | None:
    match = SERVES_RE.search(text)
    if not match:
        return None
    numbers = [int(n) for n in match.groups() if n]
    return max(numbers) if numbers else None


def _total_minutes(text: str) -> int | None:
    match = re.search(r"\b(?:total time|takes|ready in)\b[^\n|.]*", text, re.IGNORECASE)
    if not match:
        return None
    part = match.group(0)
    hours = re.search(r"(\d+)\s*(?:hours?|hrs?)", part, re.IGNORECASE)
    minutes = re.search(r"(\d+)\s*(?:minutes?|mins?)", part, re.IGNORECASE)
    total = (int(hours.group(1)) * 60 if hours else 0) + (int(minutes.group(1)) if minutes else 0)
    return total or None


def _cuisine(text: str) -> str | None:
    for name in ("Chettinad", "South Indian", "North Indian", "Punjabi", "Hyderabadi", "Kerala", "Andhra",
                 "Bengali", "Gujarati", "Mughlai", "Indo-Chinese", "Karnataka"):
        if re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE):
            return name
    return None


def _tags(title: str) -> list[str]:
    lower = title.lower()
    tags = []
    for tag, pattern in (("rice", r"\b(rice|biryani|pulao)\b"), ("curry", r"\b(curry|gravy|masala|makhani)\b"),
                         ("fry", r"\bfry\b"), ("starter", r"\b(starter|65|kebab|tikka)\b"),
                         ("chutney", r"\bchutney\b"), ("breakfast", r"\bbreakfast\b"), ("lunch", r"\blunch(?:box)?\b"),
                         ("one-pot", r"\bone[- ]pot\b"), ("quick", r"\bquick\b")):
        if re.search(pattern, lower):
            tags.append(tag)
    return tags[:5]
