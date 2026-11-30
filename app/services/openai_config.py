from __future__ import annotations

import os
import re
from functools import lru_cache

from openai import AsyncOpenAI, OpenAI


DEFAULT_OPENAI_TIMEOUT_SECONDS = 120.0
_CONNECTION_POOL_RE = re.compile(r"\bHTTPS?ConnectionPool\([^)]*\):\s*", re.IGNORECASE)


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def get_openai_api_key() -> str:
    return (
        os.getenv("OPENAI_API_KEY")
        or os.getenv("AZURE_OPENAI_API_KEY")
        or os.getenv("UO_AZURE_OPENAI_API_KEY")
        or ""
    ).strip()


def get_openai_base_url() -> str:
    endpoint = (
        os.getenv("OPENAI_BASE_URL")
        or os.getenv("AZURE_OPENAI_ENDPOINT")
        or os.getenv("AZURE_OPENAI_BASE_URL")
        or ""
    ).strip().rstrip("/")
    if not endpoint:
        return ""
    if endpoint.endswith("/openai/v1"):
        return f"{endpoint}/"
    return f"{endpoint}/openai/v1/"


def get_batch_translate_deployment() -> str:
    return (
        os.getenv("BATCH_TRANSLATE_DEPLOYMENT")
        or os.getenv("AZURE_BATCH_MODEL")
        or "batch-o3-mini"
    ).strip()


def get_doc_translate_deployment() -> str:
    return (
        os.getenv("DOC_TRANSLATE_DEPLOYMENT")
        or os.getenv("DOC_TRANSLATE_MODEL")
        or ""
    ).strip()


def get_pdf_realtime_translate_deployment() -> str:
    return (
        os.getenv("PDF_REALTIME_TRANSLATE_DEPLOYMENT")
        or os.getenv("DOC_TRANSLATE_DEPLOYMENT")
        or os.getenv("DOC_TRANSLATE_MODEL")
        or ""
    ).strip()


def get_word_translate_deployment() -> str:
    return (
        os.getenv("WORD_TRANSLATE_DEPLOYMENT")
        or os.getenv("WORD_TRANSLATE_MODEL")
        or os.getenv("AZURE_OPENAI_TRANSLATION_DEPLOYMENT")
        or os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT")
        or "gpt-4o-mini"
    ).strip()


def get_word_quality_deployment() -> str:
    return (
        os.getenv("WORD_QUALITY_DEPLOYMENT")
        or os.getenv("WORD_TRANSLATE_QUALITY_MODEL")
        or os.getenv("AZURE_OPENAI_QUALITY_DEPLOYMENT")
        or os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT")
        or ""
    ).strip()


def get_openai_timeout_seconds() -> float:
    return max(
        0.1,
        _float_env(
            "AZURE_OPENAI_TIMEOUT_SECONDS",
            _float_env("OPENAI_TIMEOUT_SECONDS", DEFAULT_OPENAI_TIMEOUT_SECONDS),
        ),
    )


def format_request_error(exc: Exception) -> str:
    message = _CONNECTION_POOL_RE.sub("", str(exc).strip() or exc.__class__.__name__).strip()
    exc_name = exc.__class__.__name__.lower()
    lowered = message.lower()
    if "timeout" not in exc_name and "timed out" not in lowered and "timeout" not in lowered:
        return message

    timeout_seconds = get_openai_timeout_seconds()
    return f"Request timed out. (read timeout={timeout_seconds:g}s)"


@lru_cache(maxsize=1)
def create_sync_client() -> OpenAI:
    api_key = get_openai_api_key()
    base_url = get_openai_base_url()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured.")
    if not base_url:
        raise RuntimeError("OPENAI_BASE_URL is not configured.")
    return OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=get_openai_timeout_seconds(),
    )


@lru_cache(maxsize=1)
def create_async_client() -> AsyncOpenAI:
    api_key = get_openai_api_key()
    base_url = get_openai_base_url()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured.")
    if not base_url:
        raise RuntimeError("OPENAI_BASE_URL is not configured.")
    return AsyncOpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=get_openai_timeout_seconds(),
    )


async def create_chat_completion(create, **kwargs):
    """Retry with the newer output limit only when the provider requires it."""
    try:
        return await create(**kwargs)
    except Exception as exc:
        body = getattr(exc, "body", None)
        error = body.get("error", body) if isinstance(body, dict) else {}
        structured_match = (
            isinstance(error, dict)
            and error.get("code") == "unsupported_parameter"
            and error.get("param") == "max_tokens"
        )
        message = str(exc).lower()
        message_match = (
            "unsupported parameter" in message
            and "max_tokens" in message
            and "max_completion_tokens" in message
        )
        if "max_tokens" not in kwargs or not (structured_match or message_match):
            raise
        retry_kwargs = dict(kwargs)
        retry_kwargs["max_completion_tokens"] = retry_kwargs.pop("max_tokens")
        return await create(**retry_kwargs)
