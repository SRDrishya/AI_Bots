"""Provider router: the main AI provider first (AI_PROVIDER, default Gemini), the other as fallback."""
from __future__ import annotations

import logging
from typing import TypeVar

from pydantic import BaseModel

from app.config import AI_PROVIDERS, get_settings
from app.services import claude, gemini
from app.services.errors import AIError
from app.services.reader import SourceContent

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
NO_KEY_HINT = "Add GEMINI_API_KEY or ANTHROPIC_API_KEY to BhojanaMitra/.env"


def providers() -> list[str]:
    settings = get_settings()
    have = {"gemini": bool(settings.gemini_api_key), "anthropic": bool(settings.anthropic_api_key)}
    order = [settings.ai_provider, *(p for p in AI_PROVIDERS if p != settings.ai_provider)]
    return [p for p in order if have[p]]


def ai_available() -> bool:
    return bool(providers())


async def extract_json(*, source: SourceContent, prompt: str, schema: type[T]) -> tuple[T, str]:
    """-> (parsed result, label of the model that produced it)"""
    settings = get_settings()
    chain = providers()
    if not chain:
        raise AIError(f"No AI key configured. {NO_KEY_HINT}")
    errors: list[str] = []
    for provider in chain:
        try:
            if provider == "gemini":
                models = list(dict.fromkeys([settings.gemini_model, *settings.gemini_fallback_models]))
                result, model = await gemini.extract_json(api_key=settings.gemini_api_key, models=models,
                                                          source=source, prompt=prompt, schema=schema)
                return result, model
            result = await claude.extract_json(api_key=settings.anthropic_api_key, model=settings.anthropic_model,
                                               source=source, prompt=prompt, schema=schema)
            return result, settings.anthropic_model
        except AIError as exc:
            errors.append(str(exc))
            if provider != chain[-1]:
                log.warning("%s failed (%s); trying the other AI provider", provider, exc)
    raise AIError("; ".join(errors))
