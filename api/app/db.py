from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, text
from sqlmodel import Field, Session, SQLModel, create_engine

from app.config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Trainer(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    slug: str = Field(index=True, unique=True)
    name: str
    focus: str | None = None
    bio: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class User(SQLModel, table=True):
    """Human account. The coach they are talking to still lives in the session cookie."""

    __tablename__ = "app_user"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    email: str = Field(index=True, unique=True)
    password_hash: str
    role: str
    trainer_id: UUID | None = Field(default=None, foreign_key="trainer.id", index=True)
    created_at: datetime = Field(default_factory=utcnow)


class Document(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    trainer_id: UUID = Field(foreign_key="trainer.id", index=True)
    title: str
    filename: str
    text: str = ""
    content_hash: str | None = None
    index_status: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class StyleExample(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    trainer_id: UUID = Field(foreign_key="trainer.id", index=True)
    question: str
    answer: str
    created_at: datetime = Field(default_factory=utcnow)


class StyleCard(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    trainer_id: UUID = Field(foreign_key="trainer.id", unique=True, index=True)
    tone: str | None = None
    typical_answer_length: str | None = None
    bluntness: int | None = None
    signature_rules: list[str] | None = Field(default=None, sa_column=Column(JSON))
    phrases: list[str] | None = Field(default=None, sa_column=Column(JSON))


def sqlite_url() -> str:
    path = Path(settings.sqlite_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path.resolve().as_posix()}"


engine = create_engine(sqlite_url(), connect_args={"check_same_thread": False})


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    with engine.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(document)"))}
        if "text" not in cols:
            conn.execute(text("ALTER TABLE document ADD COLUMN text TEXT DEFAULT ''"))
        if "content_hash" not in cols:
            conn.execute(text("ALTER TABLE document ADD COLUMN content_hash TEXT"))
        if "index_status" not in cols:
            conn.execute(text("ALTER TABLE document ADD COLUMN index_status TEXT"))
        trainer_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(trainer)"))}
        if "focus" not in trainer_cols:
            conn.execute(text("ALTER TABLE trainer ADD COLUMN focus TEXT"))
        if "bio" not in trainer_cols:
            conn.execute(text("ALTER TABLE trainer ADD COLUMN bio TEXT"))
        conn.commit()


def get_session():
    with Session(engine) as session:
        yield session


init_db()
