"""Local accounts in front of the coach session. Passwords are PBKDF2, stdlib only."""

from __future__ import annotations

import hashlib
import secrets
from uuid import UUID

from sqlmodel import Session, select

from app.config import get_settings
from app.db import Trainer, User

_ITERATIONS = 120_000
CLIENT_EMAIL = "client@ask.local"
COACH_EMAILS = {
    "vlad": "vlad@ask.local",
    "nico": "nico@ask.local",
    "rae": "rae@ask.local",
}


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        _ITERATIONS,
    )
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
    except ValueError:
        return False
    salt, expected = parts[2], parts[3]
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        iterations,
    )
    return secrets.compare_digest(digest.hex(), expected)


def register_demo_users(session: Session) -> None:
    """Create the four demo accounts once. Does not reset an existing password."""
    password_hash = hash_password(get_settings().demo_password)
    rows: list[tuple[str, str, str | None]] = [(CLIENT_EMAIL, "client", None)]
    rows.extend((email, "coach", slug) for slug, email in COACH_EMAILS.items())
    for email, role, slug in rows:
        existing = session.exec(select(User).where(User.email == email)).first()
        if existing is not None:
            continue
        trainer_id: UUID | None = None
        if slug is not None:
            trainer = session.exec(select(Trainer).where(Trainer.slug == slug)).first()
            if trainer is None:
                continue
            trainer_id = trainer.id
        session.add(
            User(
                email=email,
                password_hash=password_hash,
                role=role,
                trainer_id=trainer_id,
            )
        )
    session.commit()
