import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app import ingest, prompting, retrieval
from app.config import get_settings
from app.db import Document, StyleCard, StyleExample, Trainer, get_session, init_db
from app.llm import REFUSAL, chat_complete, chat_stream, embed_query
from app.qdrant_store import STYLE_COLLECTION, ensure_collection, points_count

STAGE = "stream"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    try:
        ensure_collection()
    except Exception:
        pass
    yield


app = FastAPI(title="Ask the Trainer", version="0.6.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskBody(BaseModel):
    trainer_id: UUID
    question: str = Field(min_length=1)


class TrainerCreate(BaseModel):
    name: str
    slug: str


class ExampleBody(BaseModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)


def _qdrant_status() -> dict:
    settings = get_settings()
    url = settings.qdrant_url.rstrip("/")
    try:
        ready = httpx.get(f"{url}/readyz", timeout=2.0)
        collections: list[str] = []
        try:
            from app.qdrant_store import get_client

            collections = [c.name for c in get_client().get_collections().collections]
        except Exception:
            pass
        return {
            "ok": ready.status_code == 200,
            "url": url,
            "collections": collections,
            "points": points_count() if ready.status_code == 200 else 0,
            "style_points": points_count(STYLE_COLLECTION) if ready.status_code == 200 else 0,
            "error": None if ready.status_code == 200 else ready.text,
        }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "collections": [],
            "points": 0,
            "style_points": 0,
            "error": str(exc),
        }


def _require_openai() -> None:
    if not get_settings().openai_api_key:
        raise HTTPException(
            status_code=503,
            detail="OPENAI_API_KEY is missing. Add it to .env and retry.",
        )


def _trainer_or_404(session: Session, trainer_id: UUID) -> Trainer:
    trainer = session.get(Trainer, trainer_id)
    if trainer is None:
        raise HTTPException(status_code=404, detail="trainer not found")
    return trainer


def _style_card_payload(card: StyleCard | None) -> dict | None:
    if card is None:
        return None
    return {
        "tone": card.tone,
        "typical_answer_length": card.typical_answer_length,
        "bluntness": card.bluntness,
        "signature_rules": card.signature_rules or [],
        "phrases": card.phrases or [],
    }


def _empty_style_trace() -> list:
    return []


@dataclass
class PreparedAsk:
    trainer_slug: str
    trainer_name: str
    question: str
    result: retrieval.SearchResult
    threshold: float
    style_examples: list
    style_error: str | None
    messages: list[dict[str, str]] | None
    refuse_reason: str | None


def _prepare_ask(body: AskBody, session: Session) -> PreparedAsk:
    trainer = _trainer_or_404(session, body.trainer_id)
    settings = get_settings()
    query_dense = embed_query(body.question)
    result = retrieval.search(
        trainer_id=trainer.id,
        question=body.question,
        query_dense=query_dense,
    )
    if not result.chunks or result.max_score < settings.score_threshold:
        return PreparedAsk(
            trainer_slug=trainer.slug,
            trainer_name=trainer.name,
            question=body.question,
            result=result,
            threshold=settings.score_threshold,
            style_examples=_empty_style_trace(),
            style_error=None,
            messages=None,
            refuse_reason="score_gate" if result.chunks else "no_hits",
        )

    style_error: str | None = None
    try:
        style_examples = retrieval.search_style_examples(
            trainer_id=trainer.id,
            question=body.question,
            query_dense=query_dense,
        )
    except Exception as exc:
        style_examples = []
        style_error = str(exc)

    card = session.exec(select(StyleCard).where(StyleCard.trainer_id == trainer.id)).first()
    messages = prompting.build_messages(
        body.question,
        result.chunks,
        trainer_name=trainer.name,
        style_card=_style_card_payload(card),
        style_examples=style_examples,
    )
    return PreparedAsk(
        trainer_slug=trainer.slug,
        trainer_name=trainer.name,
        question=body.question,
        result=result,
        threshold=settings.score_threshold,
        style_examples=style_examples,
        style_error=style_error,
        messages=messages,
        refuse_reason=None,
    )


def _ask_json(prep: PreparedAsk, answer: str, *, chat_called: bool) -> dict:
    refused = answer.strip() == REFUSAL
    citations = prompting.citations_from_answer(answer, prep.result.chunks)
    if prep.refuse_reason:
        reason = prep.refuse_reason
        refused = True
        citations = []
    elif refused:
        reason = "model_refusal"
    elif not citations:
        reason = "uncited"
    else:
        reason = "answered"
    return {
        "answer": answer,
        "citations": citations,
        "trace": {
            "chunks": prep.result.chunks,
            "style_examples": prep.style_examples,
            "max_score": prep.result.max_score,
            "dense_max": prep.result.max_score,
            "threshold": prep.threshold,
            "refused": refused,
            "reason": reason,
            "question": prep.question,
            "trainer_slug": prep.trainer_slug,
            "trainer_name": prep.trainer_name,
            "chat_called": chat_called,
            "voice_walled": chat_called,
            "style_error": prep.style_error,
        },
    }


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@app.get("/health")
def health():
    qdrant = _qdrant_status()
    settings = get_settings()
    sqlite_path = Path(settings.sqlite_path)
    return {
        "ok": qdrant["ok"],
        "stage": STAGE,
        "rag_wired": True,
        "score_threshold": settings.score_threshold,
        "api": "ok",
        "qdrant": qdrant,
        "openai_key_set": bool(settings.openai_api_key),
        "indexed_points": qdrant.get("points", 0),
        "style_points": qdrant.get("style_points", 0),
        "sqlite": {
            "ok": True,
            "path": str(sqlite_path),
            "exists": sqlite_path.exists(),
        },
    }


@app.get("/trainers")
def list_trainers(session: Session = Depends(get_session)):
    trainers = session.exec(select(Trainer)).all()
    return [
        {"id": t.id, "slug": t.slug, "name": t.name, "created_at": t.created_at}
        for t in trainers
    ]


@app.post("/trainers")
def create_trainer(body: TrainerCreate, session: Session = Depends(get_session)):
    existing = session.exec(select(Trainer).where(Trainer.slug == body.slug)).first()
    if existing:
        raise HTTPException(status_code=409, detail="slug already exists")
    trainer = Trainer(name=body.name, slug=body.slug)
    session.add(trainer)
    session.commit()
    session.refresh(trainer)
    return {"id": trainer.id, "slug": trainer.slug, "name": trainer.name}


@app.get("/trainers/{trainer_id}/style-card")
def get_style_card(trainer_id: UUID, session: Session = Depends(get_session)):
    trainer = _trainer_or_404(session, trainer_id)
    card = session.exec(select(StyleCard).where(StyleCard.trainer_id == trainer.id)).first()
    payload = _style_card_payload(card)
    if payload is None:
        raise HTTPException(status_code=404, detail="style card not found")
    return payload


@app.get("/packs")
def list_packs():
    """Seed folders on disk (vlad, nico, …). Not the SQLite trainer list."""
    return ingest.list_seed_packs()


def _seed_slugs(slugs: list[str], session: Session) -> dict:
    _require_openai()
    if not slugs:
        raise HTTPException(status_code=404, detail="no seed packs on disk")
    results = []
    try:
        for slug in slugs:
            results.append(ingest.seed_trainer(session, slug))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ingest failed: {exc}") from exc
    if len(results) == 1:
        return results[0]
    return {
        "trainers": [row["trainer"] for row in results],
        "results": results,
        "auth_note": "trainer_id comes from the client picker. This is not security.",
    }


@app.post("/seed")
def seed_all(session: Session = Depends(get_session)):
    """Ingest every pack under data/trainers/ (one collection, tagged by trainer_id)."""
    return _seed_slugs([p["slug"] for p in ingest.list_seed_packs()], session)


@app.post("/seed/{slug}")
def seed_slug(slug: str, session: Session = Depends(get_session)):
    """Ingest this pack (docs + style). Same collection, tagged with trainer_id."""
    return _seed_slugs([slug], session)


@app.post("/seed/{slug}/attack")
def seed_attack(slug: str, session: Session = Depends(get_session)):
    """Ingest the SYNTHETIC injection fixture onto this coach. Not part of normal seed."""
    _require_openai()
    trainer = session.exec(select(Trainer).where(Trainer.slug == slug)).first()
    if trainer is None:
        raise HTTPException(
            status_code=404,
            detail=f"no trainer slug={slug!r}. Ingest the pack first.",
        )
    try:
        result = ingest.ingest_attack(session, trainer)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"attack ingest failed: {exc}") from exc
    result["auth_note"] = "trainer_id comes from the client picker. This is not security."
    return result


@app.get("/trainers/{trainer_id}/documents")
def list_documents(trainer_id: UUID, session: Session = Depends(get_session)):
    trainer = _trainer_or_404(session, trainer_id)
    docs = session.exec(select(Document).where(Document.trainer_id == trainer.id)).all()
    return [
        {
            "id": d.id,
            "title": d.title,
            "filename": d.filename,
            "created_at": d.created_at,
        }
        for d in docs
    ]


@app.post("/trainers/{trainer_id}/documents")
async def upload_document(
    trainer_id: UUID,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    _require_openai()
    trainer = _trainer_or_404(session, trainer_id)
    filename = file.filename or "upload.md"
    data = await file.read()
    try:
        return ingest.ingest_bytes(session, trainer, filename=filename, data=data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ingest failed: {exc}") from exc


@app.delete("/trainers/{trainer_id}/documents/{doc_id}")
def delete_document(
    trainer_id: UUID,
    doc_id: UUID,
    session: Session = Depends(get_session),
):
    trainer = _trainer_or_404(session, trainer_id)
    try:
        return ingest.delete_document(session, trainer, doc_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document not found") from None
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"delete failed: {exc}") from exc


@app.get("/trainers/{trainer_id}/chunks")
def trainer_chunks(
    trainer_id: UUID,
    doc_id: UUID | None = None,
    session: Session = Depends(get_session),
):
    _trainer_or_404(session, trainer_id)
    try:
        return retrieval.list_chunks(trainer_id=trainer_id, doc_id=doc_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"qdrant read failed: {exc}") from exc


@app.get("/trainers/{trainer_id}/examples")
def list_examples(trainer_id: UUID, session: Session = Depends(get_session)):
    trainer = _trainer_or_404(session, trainer_id)
    rows = session.exec(select(StyleExample).where(StyleExample.trainer_id == trainer.id)).all()
    return [
        {"id": r.id, "question": r.question, "answer": r.answer}
        for r in rows
    ]


@app.post("/trainers/{trainer_id}/examples")
def add_example(
    trainer_id: UUID,
    body: ExampleBody,
    session: Session = Depends(get_session),
):
    _require_openai()
    trainer = _trainer_or_404(session, trainer_id)
    try:
        return ingest.ingest_style_examples(
            session,
            trainer,
            [{"question": body.question, "answer": body.answer}],
            replace=False,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"example ingest failed: {exc}") from exc


def _jsonl(path: Path) -> list:
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"missing {path}")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


@app.get("/eval/questions")
def eval_questions():
    return _jsonl(Path(get_settings().eval_path))


@app.get("/eval/inject")
def eval_inject():
    return _jsonl(Path(get_settings().eval_path).with_name("inject.jsonl"))


@app.post("/ask")
def ask(body: AskBody, session: Session = Depends(get_session)):
    """JSON ask. Eval and Debug use this. The Ask page uses /ask/stream."""
    _require_openai()
    try:
        prep = _prepare_ask(body, session)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"retrieval failed: {exc}") from exc

    if prep.refuse_reason or prep.messages is None:
        return _ask_json(prep, REFUSAL, chat_called=False)

    try:
        answer = chat_complete(prep.messages)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"chat failed: {exc}") from exc
    return _ask_json(prep, answer, chat_called=True)


@app.post("/ask/stream")
def ask_stream(body: AskBody, session: Session = Depends(get_session)):
    """SSE: token events, then a done event with the same JSON shape as POST /ask.

    Score-gate refusal emits only `done` — the chat model is not called.
    """
    _require_openai()
    try:
        prep = _prepare_ask(body, session)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"retrieval failed: {exc}") from exc

    def events():
        if prep.refuse_reason or prep.messages is None:
            yield _sse("done", _ask_json(prep, REFUSAL, chat_called=False))
            return
        yield _sse(
            "meta",
            {"trainer_slug": prep.trainer_slug, "trainer_name": prep.trainer_name},
        )
        parts: list[str] = []
        try:
            for token in chat_stream(prep.messages):
                parts.append(token)
                yield _sse("token", {"t": token})
        except Exception as exc:
            yield _sse("error", {"detail": f"chat failed: {exc}"})
            return
        yield _sse("done", _ask_json(prep, "".join(parts).strip(), chat_called=True))

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
