"""Application configuration loaded from environment / .env."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Mentor backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    mentor_workspaces_dir: str = "~/mentor-workspaces"
    mentor_db_path: str = "~/.mentor/mentor.db"
    mentor_port: int = 8765

    @property
    def workspaces_path(self) -> Path:
        return Path(self.mentor_workspaces_dir).expanduser().resolve()

    @property
    def db_path(self) -> Path:
        return Path(self.mentor_db_path).expanduser().resolve()


settings = Settings()
