"""Provider router: the main AI provider first (AI_PROVIDER, default Gemini), the other as fallback."""
from __future__ import annotations

import logging
from typing import Awaitable, Callable, TypeVar

from pydantic import BaseModel

from app.config import AI_PROVIDERS, Settings, get_settings
from app.services import claude, gemini
from app.services.errors import AIError
from app.services.reader import SourceContent

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
NO_KEY_HINT = "Add GEMINI_API_KEY or ANTHROPIC_API_KEY to BhojanaMitra/.env"

ASK_TEMPERATURE = 0.3      # answers: a little more natural than file reading, still close to the recipe
ASK_MAX_TOKENS = 4_000
ASK_EFFORT = "low"         # short answers from recipes we hand over; no deep reasoning needed
ASK_TIMEOUT = 40.0         # seconds per model: someone is waiting for the answer


def providers() -> list[str]:
    settings = get_settings()
    have = {"gemini": bool(settings.gemini_api_key), "anthropic": bool(settings.anthropic_api_key)}
    order = [settings.ai_provider, *(p for p in AI_PROVIDERS if p != settings.ai_provider)]
    return [p for p in order if have[p]]


def ai_available() -> bool:
    return bool(providers())


async def _first_that_works(gemini_call: Callable[[Settings, list[str]], Awaitable[tuple[T, str]]],
                            claude_call: Callable[[Settings], Awaitable[T]],
                            only: str | None = None) -> tuple[T, str]:
    """Tries each provider in order (or just `only`). -> (result, label of the model that produced it)"""
    settings = get_settings()
    chain = [p for p in providers() if only is None or p == only]
    if not chain:
        raise AIError(f"No AI key configured. {NO_KEY_HINT}")
    errors: list[str] = []
    for provider in chain:
        try:
            if provider == "gemini":
                models = list(dict.fromkeys([settings.gemini_model, *settings.gemini_fallback_models]))
                return await gemini_call(settings, models)
            return await claude_call(settings), settings.anthropic_model
        except AIError as exc:
            errors.append(str(exc))
            if provider != chain[-1]:
                log.warning("%s failed (%s); trying the other AI provider", provider, exc)
    raise AIError("; ".join(errors))


async def extract_json(*, source: SourceContent, prompt: str, schema: type[T]) -> tuple[T, str]:
    """Reads a recipe file. -> (parsed result, label of the model that produced it)"""
    return await _first_that_works(
        lambda s, models: gemini.extract_json(api_key=s.gemini_api_key, models=models, source=source,
                                              prompt=prompt, schema=schema),
        lambda s: claude.extract_json(api_key=s.anthropic_api_key, model=s.anthropic_model, source=source,
                                      prompt=prompt, schema=schema),
    )


async def ask_json(*, prompt: str, schema: type[T], only: str | None = None,
                   patient: bool = False) -> tuple[T, str]:
    """A text-only request. only="gemini" uses just that provider (e.g. to stay in its free allowance).
    patient=True (background work nobody waits for) retries an overloaded model and allows long
    answers; otherwise each model gets ASK_TIMEOUT. -> (parsed result, model label)"""
    timeout = gemini.TIMEOUT if patient else ASK_TIMEOUT
    return await _first_that_works(
        lambda s, models: gemini.generate_json(api_key=s.gemini_api_key, models=models, contents=[prompt],
                                               schema=schema, temperature=ASK_TEMPERATURE,
                                               timeout=timeout, retry_main=patient),
        lambda s: claude.parse_json(api_key=s.anthropic_api_key, model=s.anthropic_model,
                                    content=[{"type": "text", "text": prompt}], schema=schema,
                                    max_tokens=ASK_MAX_TOKENS, effort=ASK_EFFORT,
                                    timeout=claude.TIMEOUT if patient else ASK_TIMEOUT),
        only=only,
    )
