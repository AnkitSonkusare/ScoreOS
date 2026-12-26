from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SCOREOS_",
        env_file=(str(REPO_ROOT / ".env"), str(REPO_ROOT / "backend" / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: str = "development"
    app_name: str = "ScoreOS"
    app_version: str = "0.1.0"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    data_dir: Path = REPO_ROOT / "data"
    max_upload_mb: int = 100
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000"

    ocr_engine: str = "auto"  # auto | rapidocr | paddleocr | tesseract | none (used only if ocr_allow_local_fallback=True)
    ocr_allow_local_fallback: bool = False  # Cloud OCR model only by default (no slow/noisy local OCR fallback)
    enable_docling: bool = True
    auto_seed_local_embeddings: bool = False  # Keep off by default for low-end PCs; users can add Local Offline Embeddings in Settings
    allow_local_embedding_fallback: bool = True  # Fallback to already-cached local FastEmbed if remote embeddings are unset/failing

    chunk_target_chars: int = 1800
    chunk_overlap_chars: int = 240
    chunk_min_chars: int = 80
    rag_top_k: int = 6
    rag_context_token_budget: int = 3800
    rag_min_relevance_score: float = 0.25
    web_search_timeout_seconds: int = 10
    serve_frontend: bool = True

    @field_validator("data_dir", mode="before")
    @classmethod
    def _coerce_path(cls, value: str | Path) -> Path:
        return Path(value).expanduser().resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def extracted_assets_dir(self) -> Path:
        return self.data_dir / "extracted_assets"

    @property
    def indexes_dir(self) -> Path:
        return self.data_dir / "indexes"

    @property
    def qdrant_dir(self) -> Path:
        return self.indexes_dir / "qdrant"

    @property
    def generated_dir(self) -> Path:
        return self.data_dir / "generated"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def database_dir(self) -> Path:
        return self.data_dir / "database"

    @property
    def config_dir(self) -> Path:
        return self.data_dir / "config"

    @property
    def sqlite_path(self) -> Path:
        return self.database_dir / "scoreos.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.sqlite_path.as_posix()}"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def ensure_directories(self) -> None:
        for path in (
            self.data_dir,
            self.uploads_dir,
            self.processed_dir,
            self.extracted_assets_dir,
            self.indexes_dir,
            self.qdrant_dir,
            self.generated_dir,
            self.backups_dir,
            self.database_dir,
            self.config_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
