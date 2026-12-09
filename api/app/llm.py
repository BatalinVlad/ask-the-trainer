"""OpenAI embeddings and chat. No framework wrappers."""

from __future__ import annotations

import httpx
from openai import OpenAI

from app.config import get_settings

REFUSAL = "I'd check with your coach on this."
_ssl_verify = True


def _client() -> OpenAI:
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAI(
        api_key=settings.openai_api_key,
        http_client=httpx.Client(verify=_ssl_verify, timeout=60.0),
    )


def _is_ssl_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        message = str(current).upper()
        if "CERTIFICATE" in message or "SSL" in message:
            return True
        current = current.__cause__ or current.__context__
    return False


def _with_ssl_fallback(fn):
    global _ssl_verify
    try:
        return fn()
    except Exception as exc:
        if _ssl_verify and _is_ssl_error(exc):
            _ssl_verify = False
            return fn()
        raise


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    settings = get_settings()

    def _run() -> list[list[float]]:
        client = _client()
        out: list[list[float]] = []
        batch_size = 64
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = client.embeddings.create(model=settings.openai_embed_model, input=batch)
            ordered = sorted(resp.data, key=lambda row: row.index)
            out.extend(item.embedding for item in ordered)
        return out

    return _with_ssl_fallback(_run)


def embed_query(question: str) -> list[float]:
    return embed_texts([question])[0]


def chat_complete(messages: list[dict[str, str]]) -> str:
    settings = get_settings()

    def _run() -> str:
        resp = _client().chat.completions.create(
            model=settings.openai_chat_model,
            messages=messages,
            temperature=0.2,
        )
        content = resp.choices[0].message.content
        return (content or "").strip()

    return _with_ssl_fallback(_run)


def chat_stream(messages: list[dict[str, str]]):
    """Yield text deltas. Caller concatenates. Does not run on score-gate refusal."""
    settings = get_settings()

    def _start():
        return _client().chat.completions.create(
            model=settings.openai_chat_model,
            messages=messages,
            temperature=0.2,
            stream=True,
        )

    stream = _with_ssl_fallback(_start)
    for chunk in stream:
        choices = chunk.choices
        if not choices:
            continue
        delta = choices[0].delta.content
        if delta:
            yield delta
