from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    accounting_api_base_url: str = "http://localhost:8080"
    accounting_api_key: str = "demo-key-1234"
    database_path: Path = Path("data/invoice_intake.sqlite3")
    invoice_dir: Path = Path("invoices")
    max_image_dimension: int = 2200

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
