from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ROOT / ".env", extra="ignore")

    openai_api_key: str = ""
    openai_embed_model: str = "text-embedding-3-small"
    openai_chat_model: str = "gpt-4o-mini"
    embed_dims: int = 1536
    qdrant_url: str = "http://localhost:6333"
    sqlite_path: str = "./data/app.sqlite"
    data_dir: Path = Path("./data")
    eval_path: Path = Path("./eval/questions.jsonl")
    cors_origins: str = "http://localhost:3000"
    score_threshold: float = 0.42
    chunk_tokens: int = 500
    chunk_overlap: int = 50
    top_k: int = 5
    style_top_k: int = 3
    # Demo signing key. Set SESSION_SECRET in .env before sharing a deployment.
    session_secret: str = "dev-session-change-me"
    # Shared password for the four seeded demo accounts. Not a signup secret.
    demo_password: str = "ask-the-trainer"
    # When true, X-Trainer-Slug selects the coach for that request. Off unless set.
    auth_dev_header: bool = False


def get_settings() -> Settings:
    return Settings()


settings = Settings()
