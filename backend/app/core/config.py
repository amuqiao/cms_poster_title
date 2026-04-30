from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT = Path(__file__).resolve().parent.parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(_ROOT / ".env.dev"), str(_ROOT / ".env.local")],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Required — startup fails with a clear error if missing
    DATABASE_URL: str
    JWT_SECRET: str
    OPENAI_API_KEY: str

    # Optional with sane defaults
    REDIS_URL: str = "redis://localhost:6379/0"
    JWT_ACCESS_TTL: int = 3600
    JWT_REFRESH_TTL: int = 604800
    STORAGE_PATH: str = "/tmp/titlegen_storage"
    # Comma-separated string; use .allowed_origins property for the parsed list
    ALLOWED_ORIGINS: str = "http://localhost:3000"
    OPENAI_BASE_URL: str = ""
    DASHSCOPE_API_KEY: str = ""
    DASHSCOPE_BASE_URL: str = "https://dashscope.aliyuncs.com/api/v1"

    @property
    def allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def storage_path(self) -> Path:
        p = Path(self.STORAGE_PATH)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def uploads_path(self) -> Path:
        p = self.storage_path / "uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def outputs_path(self) -> Path:
        p = self.storage_path / "outputs"
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
