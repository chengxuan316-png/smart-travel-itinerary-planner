from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_ROOT / ".env", extra="ignore")

    poi_data_path: Path = REPO_ROOT / "data" / "tokyo_pois.json"
    cors_origins: List[str] = ["http://localhost:5173"]
    anthropic_api_key: Optional[str] = None


settings = Settings()
