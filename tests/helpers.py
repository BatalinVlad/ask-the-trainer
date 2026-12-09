"""Sign a test client in before it opens a coach session."""

from uuid import UUID

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.accounts import hash_password
from app.config import get_settings
from app.db import User, engine


def login_client(client: TestClient) -> None:
    client.cookies.clear()
    res = client.post(
        "/login",
        json={"email": "client@ask.local", "password": get_settings().demo_password},
    )
    assert res.status_code == 200, res.text


def login_coach(client: TestClient, trainer: dict) -> None:
    email = f"coach-{trainer['slug']}@test.local"
    with Session(engine) as db:
        row = db.exec(select(User).where(User.email == email)).first()
        if row is None:
            db.add(
                User(
                    email=email,
                    password_hash=hash_password("test-pass"),
                    role="coach",
                    trainer_id=UUID(trainer["id"]),
                )
            )
            db.commit()
    client.cookies.clear()
    res = client.post("/login", json={"email": email, "password": "test-pass"})
    assert res.status_code == 200, res.text
    assert res.json()["slug"] == trainer["slug"]
