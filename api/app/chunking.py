"""Heading-first markdown chunking, then tiktoken windows."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import httpx
import tiktoken
from pypdf import PdfReader

_BPE_URL = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
_BPE_HASH = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
_CACHE_DIR = Path(__file__).resolve().parent / "_tiktoken_cache"


def _encoding() -> tiktoken.Encoding:
    os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(_CACHE_DIR))
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = _CACHE_DIR / hashlib.sha1(_BPE_URL.encode()).hexdigest()
    if not cache_path.exists() or hashlib.sha256(cache_path.read_bytes()).hexdigest() != _BPE_HASH:
        data = httpx.get(_BPE_URL, verify=False, timeout=60.0).content
        if hashlib.sha256(data).hexdigest() != _BPE_HASH:
            raise RuntimeError("tiktoken encoding hash mismatch")
        cache_path.write_bytes(data)
    return tiktoken.get_encoding("cl100k_base")


ENC = _encoding()
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
SYNTHETIC_RE = re.compile(r"^\s*SYNTHETIC\b", re.IGNORECASE)


@dataclass(frozen=True)
class Chunk:
    text: str
    heading_path: str
    chunk_index: int
    token_count: int


def token_count(text: str) -> int:
    return len(ENC.encode(text))


def embeddable_text(heading_path: str, text: str) -> str:
    """Section title plus body so retrieval can match the heading Stage 3 eval scores on."""
    heading = (heading_path or "").strip()
    body = (text or "").strip()
    if heading and body:
        return f"{heading}\n{body}"
    return heading or body


def parse_file(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        reader = PdfReader(BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
        return "\n\n".join(pages).strip()
    if name.endswith((".md", ".txt", ".markdown")):
        return data.decode("utf-8")
    raise ValueError(f"unsupported file type: {filename}")


def strip_synthetic(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not SYNTHETIC_RE.match(ln)]
    return "\n".join(lines).strip()


def title_from_text(text: str, filename: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return Path(filename).stem.replace("-", " ")


def chunk_text(
    text: str,
    *,
    filename: str,
    max_tokens: int = 500,
    overlap: int = 50,
) -> tuple[str, list[Chunk]]:
    cleaned = strip_synthetic(text)
    title = title_from_text(cleaned, filename)
    if filename.lower().endswith(".md") or filename.lower().endswith(".markdown"):
        sections = _markdown_sections(cleaned, title)
    else:
        sections = [(title, cleaned)]

    out: list[Chunk] = []
    for heading_path, body in sections:
        body = body.strip()
        if not body:
            continue
        for piece in _split_section(body, max_tokens=max_tokens, overlap=overlap):
            piece = piece.strip()
            if not piece:
                continue
            out.append(
                Chunk(
                    text=piece,
                    heading_path=heading_path,
                    chunk_index=len(out),
                    token_count=token_count(piece),
                )
            )
    return title, out


def _markdown_sections(text: str, fallback_title: str) -> list[tuple[str, str]]:
    headings: list[str] = [fallback_title]
    sections: list[tuple[str, str]] = []
    buf: list[str] = []
    saw_heading = False

    def path() -> str:
        parts = [h for h in headings if h]
        return " > ".join(parts) if parts else fallback_title

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append((path(), body))
        buf.clear()

    for raw in text.splitlines():
        match = HEADING_RE.match(raw)
        if not match:
            buf.append(raw)
            continue
        flush()
        saw_heading = True
        level = len(match.group(1))
        title = match.group(2).strip()
        headings = headings[: level - 1]
        while len(headings) < level - 1:
            headings.append("")
        headings.append(title)

    flush()
    if not saw_heading and not sections and text.strip():
        sections.append((fallback_title, text.strip()))
    return sections


def _split_section(body: str, *, max_tokens: int, overlap: int) -> list[str]:
    if token_count(body) <= max_tokens:
        return [body]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    packed: list[str] = []
    buf: list[str] = []
    buf_tokens = 0

    def flush_buf() -> None:
        nonlocal buf_tokens
        if buf:
            packed.append("\n\n".join(buf).strip())
            buf.clear()
            buf_tokens = 0

    for para in paragraphs:
        n = token_count(para)
        if n > max_tokens:
            flush_buf()
            packed.extend(_token_windows(para, max_tokens=max_tokens, overlap=overlap))
            continue
        if buf and buf_tokens + n > max_tokens:
            flush_buf()
        buf.append(para)
        buf_tokens += n
    flush_buf()
    return packed


def _token_windows(text: str, *, max_tokens: int, overlap: int) -> list[str]:
    tokens = ENC.encode(text)
    if not tokens:
        return []
    step = max(max_tokens - overlap, 1)
    out: list[str] = []
    start = 0
    while start < len(tokens):
        end = min(start + max_tokens, len(tokens))
        out.append(ENC.decode(tokens[start:end]).strip())
        if end == len(tokens):
            break
        start += step
    return [p for p in out if p]
