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
    #: Model for the NLU parse. A one-line extraction, so the small fast
    #: model is the right tool rather than a reasoning-tier one.
    anthropic_model: str = "claude-haiku-4-5"

    #: Enables real walking times from the Mapbox Matrix API. Without it the
    #: planner falls back to estimating from straight-line distance.
    mapbox_token: Optional[str] = None
    #: Mapbox routing profile: walking, cycling, or driving.
    travel_profile: str = "walking"


settings = Settings()
