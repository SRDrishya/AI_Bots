"""Claude backend: reads a recipe file (text, PDF or image) or answers a question, as structured JSON."""
from __future__ import annotations

import base64
from functools import lru_cache
from typing import TypeVar

from pydantic import BaseModel

from app.services.errors import AIError
from app.services.reader import SourceContent

T = TypeVar("T", bound=BaseModel)

TIMEOUT = 240.0
MAX_TOKENS = 16_000
EFFORT = "medium"   # careful extraction, not deep reasoning

# Models that accept server-side refusal fallbacks ("default" routing by refusal category).
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}


@lru_cache(maxsize=4)
def _client(api_key: str):
    import anthropic

    return anthropic.AsyncAnthropic(api_key=api_key, max_retries=2)  # SDK retries 429 / 5xx itself


def _source_block(source: SourceContent) -> dict:
    if source.is_text:
        return {"type": "text", "text": f'<recipe_file name="{source.file_name}">\n{source.text}\n</recipe_file>'}
    encoded = base64.standard_b64encode(source.data).decode("ascii")
    block_type = "document" if source.mime_type == "application/pdf" else "image"
    return {"type": block_type, "source": {"type": "base64", "media_type": source.mime_type, "data": encoded}}


def _wrap(exc: Exception, model: str) -> AIError:
    import anthropic

    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return AIError("Claude API key rejected")
    if isinstance(exc, anthropic.NotFoundError):
        return AIError(f"Claude model not available ({model}), check ANTHROPIC_MODEL")
    if isinstance(exc, anthropic.RateLimitError):
        return AIError("Claude rate limit reached")
    if isinstance(exc, anthropic.BadRequestError):
        message = getattr(exc, "message", str(exc))
        if "credit balance" in message.lower():
            return AIError("Claude account has no credit left")
        return AIError(f"Claude rejected the request: {message[:200]}")
    if isinstance(exc, anthropic.APIStatusError):
        return AIError(f"Claude error {exc.status_code}")
    if isinstance(exc, anthropic.APITimeoutError):
        return AIError("Claude timed out")
    if isinstance(exc, anthropic.APIConnectionError):
        return AIError("Couldn't reach Claude (network error)")
    return AIError(f"Claude error: {str(exc)[:200]}")


async def extract_json(*, api_key: str, model: str, source: SourceContent, prompt: str, schema: type[T]) -> T:
    """Reads a recipe file."""
    content = [_source_block(source), {"type": "text", "text": prompt}]
    return await parse_json(api_key=api_key, model=model, content=content, schema=schema)


async def parse_json(*, api_key: str, model: str, content: list[dict], schema: type[T],
                     max_tokens: int = MAX_TOKENS, effort: str = EFFORT, timeout: float = TIMEOUT) -> T:
    """Any request with JSON output in `schema`."""
    import anthropic

    extra = {"betas": [_FALLBACK_BETA], "fallbacks": "default"} if model in _FALLBACK_MODELS else {}
    try:
        response = await _client(api_key).beta.messages.parse(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
            output_config={"effort": effort},
            timeout=timeout,
            **extra,
        )
    except anthropic.AnthropicError as exc:
        raise _wrap(exc, model) from exc
    except ValueError as exc:  # output didn't validate against the schema
        raise AIError("Claude returned JSON that didn't match the expected format") from exc
    if response.stop_reason == "refusal":
        raise AIError("Claude declined the request")
    if response.stop_reason == "max_tokens":
        raise AIError("Claude's answer was cut off (too long)")
    parsed = response.parsed_output
    if not isinstance(parsed, schema):
        raise AIError("Claude returned an empty response")
    return parsed
