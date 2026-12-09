"""Signed session stores the human and the coach.

A password proves the human (`user_id`). `POST /session` still writes
`trainer_id`. A body or path id that does not match is rejected before
retrieval. X-Trainer-Slug is honored only when AUTH_DEV_HEADER is enabled,
and it does not authorize writes.
"""

from uuid import UUID

from fastapi import HTTPException, Request
from sqlmodel import Session, select

from app.config import get_settings
from app.db import Trainer, User

DEV_HEADER = "X-Trainer-Slug"
AUTH_NOTE = "trainer_id comes from the signed session, not the client."


def _trainer_by_slug(db: Session, slug: str) -> Trainer:
    trainer = db.exec(select(Trainer).where(Trainer.slug == slug)).first()
    if trainer is None:
        raise HTTPException(status_code=404, detail="trainer not found")
    return trainer


def active_trainer(request: Request, db: Session) -> Trainer:
    """Session cookie, or the dev header when that switch is on."""
    settings = get_settings()
    if settings.auth_dev_header:
        slug = (request.headers.get(DEV_HEADER) or "").strip()
        if slug:
            return _trainer_by_slug(db, slug)

    raw_id = request.session.get("trainer_id")
    raw_slug = request.session.get("slug")
    if not raw_id or not raw_slug:
        raise HTTPException(status_code=401, detail="login required")
    try:
        trainer_id = UUID(str(raw_id))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="login required") from exc
    trainer = db.get(Trainer, trainer_id)
    if trainer is None or trainer.slug != raw_slug:
        raise HTTPException(status_code=401, detail="login required")
    return trainer


def require_same_trainer(request: Request, db: Session, trainer_id: UUID) -> Trainer:
    trainer = active_trainer(request, db)
    if trainer.id != trainer_id:
        raise HTTPException(
            status_code=403,
            detail="trainer_id does not match the session",
        )
    return trainer


def require_session_slug(request: Request, db: Session, slug: str) -> Trainer:
    """The slug being written must be the coach in the signed session."""
    trainer = active_trainer(request, db)
    if trainer.slug != slug:
        raise HTTPException(
            status_code=403,
            detail="slug does not match the session",
        )
    return trainer


def bind_session(request: Request, trainer: Trainer) -> None:
    request.session["trainer_id"] = str(trainer.id)
    request.session["slug"] = trainer.slug


def clear_coach(request: Request) -> None:
    request.session.pop("trainer_id", None)
    request.session.pop("slug", None)


def bind_user(request: Request, user: User) -> None:
    request.session["user_id"] = str(user.id)
    request.session["role"] = user.role
    request.session["email"] = user.email


def current_user(request: Request, db: Session) -> User | None:
    raw_id = request.session.get("user_id")
    if not raw_id:
        return None
    try:
        user_id = UUID(str(raw_id))
    except ValueError:
        return None
    user = db.get(User, user_id)
    if user is None or user.email != request.session.get("email"):
        return None
    if user.role != request.session.get("role"):
        return None
    return user


def require_user(request: Request, db: Session) -> User:
    user = current_user(request, db)
    if user is None:
        raise HTTPException(status_code=401, detail="login required")
    return user


def require_coach(request: Request, db: Session, trainer: Trainer) -> User:
    """Writes belong to the coach account bound to this trainer."""
    user = require_user(request, db)
    if user.role != "coach" or user.trainer_id != trainer.id:
        raise HTTPException(status_code=403, detail="coach login required")
    return user


def me_payload(request: Request, user: User) -> dict:
    slug = request.session.get("slug")
    return {
        "email": user.email,
        "role": user.role,
        "slug": slug if isinstance(slug, str) and slug else None,
    }


def session_payload(trainer: Trainer) -> dict:
    return {
        "trainer_id": str(trainer.id),
        "slug": trainer.slug,
        "name": trainer.name,
    }
