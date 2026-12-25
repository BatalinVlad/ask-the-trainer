import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from starlette.middleware.sessions import SessionMiddleware

from app import ingest, prompting, retrieval
from app.accounts import register_demo_users, verify_password
from app.auth import (
    AUTH_NOTE,
    active_trainer,
    bind_session,
    bind_user,
    clear_coach,
    me_payload,
    require_coach,
    require_same_trainer,
    require_session_slug,
    require_user,
    session_payload,
)
from app.config import get_settings
from app.db import Document, StyleCard, StyleExample, Trainer, User, engine, get_session, init_db
from app.llm import REFUSAL, chat_complete, chat_stream, embed_query
from app.qdrant_store import STYLE_COLLECTION, ensure_collection, points_count

STAGE = "aiconnect"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with Session(engine) as db:
        ingest.register_pack_trainers(db)
        register_demo_users(db)
    try:
        ensure_collection()
    except Exception:
        pass
    yield


app = FastAPI(title="Ask Coach Vlad", version="0.9.0", lifespan=lifespan)
# Added last so CORS stays outermost. The cookie holds the user and the coach.
app.add_middleware(
    SessionMiddleware,
    secret_key=get_settings().session_secret,
    session_cookie="att_session",
    same_site="lax",
    https_only=False,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskBody(BaseModel):
    trainer_id: UUID | None = None
    question: str = Field(min_length=1)


class CiteBody(BaseModel):
    trainer_id: UUID | None = None
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    chunks: list[dict] = Field(default_factory=list)
    style_examples: list[dict] = Field(default_factory=list)
    max_score: float = 0.0
    threshold: float | None = None
    style_error: str | None = None


class SessionBody(BaseModel):
    slug: str = Field(min_length=1)


class LoginBody(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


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


def _require_embeddings() -> None:
    """Hybrid retrieval still embeds the question. Chat can run on the visitor's AI."""
    if not get_settings().openai_api_key:
        raise HTTPException(
            status_code=503,
            detail="OPENAI_API_KEY is missing. Retrieval embeddings still need it.",
        )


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


def _coach_for_ask(body: AskBody, request: Request, session: Session) -> Trainer:
    """Session wins. A body id that disagrees is rejected before retrieval."""
    trainer = active_trainer(request, session)
    if body.trainer_id is not None and body.trainer_id != trainer.id:
        raise HTTPException(
            status_code=403,
            detail="trainer_id does not match the session",
        )
    return trainer


def _prepare_ask(trainer: Trainer, question: str, session: Session) -> PreparedAsk:
    settings = get_settings()
    query_dense = embed_query(question)
    result = retrieval.search(
        trainer_id=trainer.id,
        question=question,
        query_dense=query_dense,
    )
    if not result.chunks or result.max_score < settings.score_threshold:
        return PreparedAsk(
            trainer_slug=trainer.slug,
            trainer_name=trainer.name,
            question=question,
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
            question=question,
            query_dense=query_dense,
        )
    except Exception as exc:
        style_examples = []
        style_error = str(exc)

    card = session.exec(select(StyleCard).where(StyleCard.trainer_id == trainer.id)).first()
    messages = prompting.build_messages(
        question,
        result.chunks,
        trainer_name=trainer.name,
        style_card=_style_card_payload(card),
        style_examples=style_examples,
    )
    return PreparedAsk(
        trainer_slug=trainer.slug,
        trainer_name=trainer.name,
        question=question,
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
            "generation": "server" if chat_called else "none",
        },
    }


def _prepare_json(prep: PreparedAsk) -> dict:
    """Retrieval result for AI Connect. The chat model is never called here."""
    if prep.refuse_reason or prep.messages is None:
        payload = _ask_json(prep, REFUSAL, chat_called=False)
        payload["ready"] = False
        payload["messages"] = None
        payload["generation"] = "none"
        return payload
    return {
        "ready": True,
        "messages": prep.messages,
        "answer": None,
        "citations": [],
        "generation": "aiconnect",
        "trace": {
            "chunks": prep.result.chunks,
            "style_examples": prep.style_examples,
            "max_score": prep.result.max_score,
            "dense_max": prep.result.max_score,
            "threshold": prep.threshold,
            "refused": False,
            "reason": "prepared",
            "question": prep.question,
            "trainer_slug": prep.trainer_slug,
            "trainer_name": prep.trainer_name,
            "chat_called": False,
            "voice_walled": True,
            "style_error": prep.style_error,
            "generation": "aiconnect",
        },
    }


def _cite_json(trainer: Trainer, body: CiteBody) -> dict:
    """Map [n] in a visitor-model answer onto the chunks prepare already returned."""
    threshold = body.threshold if body.threshold is not None else get_settings().score_threshold
    prep = PreparedAsk(
        trainer_slug=trainer.slug,
        trainer_name=trainer.name,
        question=body.question,
        result=retrieval.SearchResult(chunks=body.chunks, max_score=body.max_score),
        threshold=threshold,
        style_examples=body.style_examples,
        style_error=body.style_error,
        messages=None,
        refuse_reason=None,
    )
    payload = _ask_json(prep, body.answer, chat_called=True)
    payload["trace"]["generation"] = "aiconnect"
    payload["trace"]["chat_called"] = True
    return payload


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
        "auth": "account",
        "auth_dev_header": settings.auth_dev_header,
        "aiconnect": True,
        "chat_key_required_for_aiconnect": False,
    }


@app.post("/login")
def login(
    body: LoginBody,
    request: Request,
    session: Session = Depends(get_session),
):
    """Prove the human. A coach login also binds that trainer. No retrieval."""
    email = body.email.strip().lower()
    user = session.exec(select(User).where(User.email == email)).first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="login required")
    bind_user(request, user)
    if user.role == "coach" and user.trainer_id is not None:
        trainer = session.get(Trainer, user.trainer_id)
        if trainer is None:
            clear_coach(request)
        else:
            bind_session(request, trainer)
    else:
        clear_coach(request)
    return me_payload(request, user)


@app.get("/me")
def read_me(request: Request, session: Session = Depends(get_session)):
    user = require_user(request, session)
    return me_payload(request, user)


@app.post("/session")
def open_session(
    body: SessionBody,
    request: Request,
    session: Session = Depends(get_session),
):
    """Switch coach. Requires a signed-in user. Does not search."""
    user = require_user(request, session)
    trainer = session.exec(select(Trainer).where(Trainer.slug == body.slug)).first()
    if trainer is None:
        raise HTTPException(status_code=404, detail="trainer not found")
    if user.role == "coach" and user.trainer_id != trainer.id:
        raise HTTPException(status_code=403, detail="coach cannot open another coach")
    bind_session(request, trainer)
    return session_payload(trainer)


@app.get("/session")
def read_session(request: Request, session: Session = Depends(get_session)):
    return session_payload(active_trainer(request, session))


@app.delete("/session")
def close_session(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/trainers")
def list_trainers(session: Session = Depends(get_session)):
    trainers = session.exec(select(Trainer)).all()
    return [
        {
            "id": t.id,
            "slug": t.slug,
            "name": t.name,
            "focus": t.focus,
            "bio": t.bio,
            "created_at": t.created_at,
        }
        for t in trainers
    ]


@app.post("/trainers")
def create_trainer(
    body: TrainerCreate,
    request: Request,
    session: Session = Depends(get_session),
):
    trainer = active_trainer(request, session)
    require_coach(request, session, trainer)
    existing = session.exec(select(Trainer).where(Trainer.slug == body.slug)).first()
    if existing:
        raise HTTPException(status_code=409, detail="slug already exists")
    trainer = Trainer(name=body.name, slug=body.slug)
    session.add(trainer)
    session.commit()
    session.refresh(trainer)
    return {"id": trainer.id, "slug": trainer.slug, "name": trainer.name}


@app.get("/trainers/{trainer_id}/style-card")
def get_style_card(
    trainer_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
):
    trainer = require_same_trainer(request, session, trainer_id)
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
        "auth_note": AUTH_NOTE,
    }


@app.post("/seed")
def seed_all(request: Request, session: Session = Depends(get_session)):
    """Ingest the session coach's pack. Other coaches are not written."""
    trainer = active_trainer(request, session)
    require_coach(request, session, trainer)
    return _seed_slugs([trainer.slug], session)


@app.post("/seed/{slug}")
def seed_slug(slug: str, request: Request, session: Session = Depends(get_session)):
    """Ingest this pack only when it is the session coach."""
    trainer = require_session_slug(request, session, slug)
    require_coach(request, session, trainer)
    return _seed_slugs([trainer.slug], session)


@app.post("/seed/{slug}/attack")
def seed_attack(slug: str, request: Request, session: Session = Depends(get_session)):
    """Ingest the synthetic injection fixture onto the session coach."""
    trainer = require_session_slug(request, session, slug)
    require_coach(request, session, trainer)
    _require_openai()
    try:
        result = ingest.ingest_attack(session, trainer)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"attack ingest failed: {exc}") from exc
    result["auth_note"] = AUTH_NOTE
    return result


@app.get("/trainers/{trainer_id}/documents")
def list_documents(
    trainer_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
):
    trainer = require_same_trainer(request, session, trainer_id)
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
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    trainer = require_same_trainer(request, session, trainer_id)
    require_coach(request, session, trainer)
    _require_openai()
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
    request: Request,
    session: Session = Depends(get_session),
):
    trainer = require_same_trainer(request, session, trainer_id)
    require_coach(request, session, trainer)
    try:
        return ingest.delete_document(session, trainer, doc_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document not found") from None
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"delete failed: {exc}") from exc


@app.get("/trainers/{trainer_id}/chunks")
def trainer_chunks(
    trainer_id: UUID,
    request: Request,
    doc_id: UUID | None = None,
    session: Session = Depends(get_session),
):
    require_same_trainer(request, session, trainer_id)
    try:
        return retrieval.list_chunks(trainer_id=trainer_id, doc_id=doc_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"qdrant read failed: {exc}") from exc


@app.get("/trainers/{trainer_id}/examples")
def list_examples(
    trainer_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
):
    trainer = require_same_trainer(request, session, trainer_id)
    rows = session.exec(select(StyleExample).where(StyleExample.trainer_id == trainer.id)).all()
    return [
        {"id": r.id, "question": r.question, "answer": r.answer}
        for r in rows
    ]


@app.post("/trainers/{trainer_id}/examples")
def add_example(
    trainer_id: UUID,
    body: ExampleBody,
    request: Request,
    session: Session = Depends(get_session),
):
    trainer = require_same_trainer(request, session, trainer_id)
    require_coach(request, session, trainer)
    _require_openai()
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
def ask(body: AskBody, request: Request, session: Session = Depends(get_session)):
    """JSON ask. Eval and Debug use this. The Ask page uses /ask/stream."""
    trainer = _coach_for_ask(body, request, session)
    _require_openai()
    try:
        prep = _prepare_ask(trainer, body.question, session)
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
def ask_stream(body: AskBody, request: Request, session: Session = Depends(get_session)):
    """SSE: token events, then a done event with the same JSON shape as POST /ask.

    Score-gate refusal emits only `done` — the chat model is not called.
    """
    trainer = _coach_for_ask(body, request, session)
    _require_openai()
    try:
        prep = _prepare_ask(trainer, body.question, session)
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


@app.post("/ask/prepare")
def ask_prepare(body: AskBody, request: Request, session: Session = Depends(get_session)):
    """Retrieve and gate. AI Connect mode generates in the browser on the visitor's account."""
    trainer = _coach_for_ask(body, request, session)
    _require_embeddings()
    try:
        prep = _prepare_ask(trainer, body.question, session)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"retrieval failed: {exc}") from exc
    return _prepare_json(prep)


@app.post("/ask/cite")
def ask_cite(body: CiteBody, request: Request, session: Session = Depends(get_session)):
    """Citations for an answer the visitor's model wrote. Does not retrieve or call chat."""
    trainer = active_trainer(request, session)
    if body.trainer_id is not None and body.trainer_id != trainer.id:
        raise HTTPException(
            status_code=403,
            detail="trainer_id does not match the session",
        )
    owned = []
    for chunk in body.chunks:
        chunk_trainer = str(chunk.get("trainer_id") or "")
        if chunk_trainer and chunk_trainer != str(trainer.id):
            raise HTTPException(
                status_code=403,
                detail="citation chunk does not match the session",
            )
        owned.append(chunk)
    body.chunks = owned
    return _cite_json(trainer, body)
