"""Gemini backend: reads a recipe file (text, PDF or image) and returns structured JSON.

Tries the configured model, then GEMINI_FALLBACK_MODELS (Gemini models are often overloaded).
"""
from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from typing import TypeVar

from pydantic import BaseModel

from app.services.errors import AIError
from app.services.reader import SourceContent

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
TIMEOUT = 180.0
RETRY_PAUSE = 4.0   # seconds before the second try on the main model


@lru_cache(maxsize=4)
def _client(api_key: str):
    from google import genai

    return genai.Client(api_key=api_key)


def _classify(exc: Exception) -> tuple[bool, str]:
    """-> (worth trying another model, message)"""
    text = str(exc).lower()
    if "api key not valid" in text or "api_key_invalid" in text or "permission_denied" in text:
        return False, "Gemini API key rejected"
    if "resource_exhausted" in text or "429" in text or "quota" in text:
        return False, "Gemini quota / rate limit reached"
    if "503" in text or "unavailable" in text or "overloaded" in text:
        return True, "Gemini is overloaded right now"
    if "404" in text or "not_found" in text:
        return True, "Gemini model not available"
    return True, f"Gemini error: {str(exc)[:200]}"


async def extract_json(*, api_key: str, models: list[str], source: SourceContent, prompt: str,
                       schema: type[T]) -> tuple[T, str]:
    """-> (parsed result, model that produced it)"""
    from google.genai import types

    if source.is_text:
        contents = [f'<recipe_file name="{source.file_name}">\n{source.text}\n</recipe_file>', prompt]
    else:
        contents = [types.Part.from_bytes(data=source.data, mime_type=source.mime_type), prompt]
    config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=schema,
                                         temperature=0.1)
    last_error = "Gemini failed"
    # The main model gets a second try after a short pause before falling back: an overloaded
    # main model is usually back within seconds and reads recipes better than the lite fallback.
    attempts = [models[0], models[0], *models[1:]] if models else []
    for number, model in enumerate(attempts):
        if number == 1:
            await asyncio.sleep(RETRY_PAUSE)
        try:
            response = await asyncio.wait_for(
                _client(api_key).aio.models.generate_content(model=model, contents=contents, config=config),
                timeout=TIMEOUT,
            )
        except asyncio.TimeoutError:
            last_error = "Gemini timed out"
            continue
        except Exception as exc:  # google-genai raises several unrelated error types
            retry, last_error = _classify(exc)
            log.warning("Gemini %s failed: %s", model, last_error)
            if not retry:
                break
            continue
        if isinstance(response.parsed, schema):
            return response.parsed, model
        if response.text:
            try:
                return schema.model_validate_json(response.text), model
            except ValueError:
                last_error = "Gemini returned JSON that didn't match the recipe format"
                continue
        last_error = "Gemini returned an empty response"
    raise AIError(last_error)
