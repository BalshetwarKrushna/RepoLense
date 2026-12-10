"""Runtime configuration. Paths are resolved when settings are read."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent


def _resolve(value: str, default: Path) -> Path:
    raw = (value or "").strip()
    if not raw:
        return default.resolve()
    path = Path(raw)
    if path.is_absolute():
        return path.resolve()
    return (PROJECT_ROOT / path).resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    repolense_data_dir: str = ""
    repolense_workspace_dir: str = ""
    repolense_samples_dir: str = ""
    repolense_max_files: int = 2000
    repolense_max_file_bytes: int = 1_000_000
    repolense_max_total_bytes: int = 50_000_000
    repolense_max_clone_bytes: int = 200_000_000
    repolense_clone_timeout: int = 120
    repolense_analysis_timeout: int = 180
    repolense_host: str = "127.0.0.1"
    repolense_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def data_dir(self) -> Path:
        return _resolve(self.repolense_data_dir, PROJECT_ROOT / "data")

    @property
    def workspace_dir(self) -> Path:
        return _resolve(self.repolense_workspace_dir, PROJECT_ROOT / "workspace")

    @property
    def samples_dir(self) -> Path:
        return _resolve(self.repolense_samples_dir, PROJECT_ROOT / "sample_repositories")

    @property
    def database_path(self) -> Path:
        return self.data_dir / "repolense.db"

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.repolense_cors_origins.split(",") if item.strip()]

    @property
    def ai_configured(self) -> bool:
        return bool(self.gemini_api_key.strip())

    def gemini_key(self) -> str:
        return self.gemini_api_key.strip()


def get_settings() -> Settings:
    return Settings()
