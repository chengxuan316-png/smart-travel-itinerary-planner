from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_ROOT / ".env", extra="ignore")

    poi_data_path: Path = REPO_ROOT / "data" / "tokyo_pois.json"
    #: The city the local dataset covers. Requests for it use the dataset;
    #: any other city needs live data from Google Places.
    poi_dataset_city: str = "Tokyo"
    #: City name -> Google place id, filled in as cities are first shown.
    #: Place ids are the Places data Google allows to be stored indefinitely.
    city_place_ids_path: Path = REPO_ROOT / "data" / "city_place_ids.json"
    cors_origins: List[str] = ["http://localhost:5173"]
    #: Shared trips: one SQLite file holding every saved version.
    trips_db_path: Path = REPO_ROOT / "data" / "trips.sqlite3"
    anthropic_api_key: Optional[str] = None
    #: Model for the NLU parse. A one-line extraction, so the small fast
    #: model is the right tool rather than a reasoning-tier one.
    anthropic_model: str = "claude-haiku-4-5"

    #: The LLM gateway (the llm-gateway project): one OpenAI-compatible
    #: endpoint in front of every model provider, with per-key auth, rate
    #: limits, billing and failover. When set, every LLM call goes through it
    #: and Claude is not called directly. Example: http://localhost:8080/v1
    llm_gateway_url: Optional[str] = None
    #: A virtual key issued by the gateway (sk-gw-...), not a provider key.
    llm_gateway_key: Optional[str] = None
    #: Sent as X-Gateway-Client so the gateway can tell this app's calls apart
    #: from other users of the same key (the eval script sends travel-eval).
    llm_gateway_client: str = "travel-web"
    #: Where to send traces (OTLP over HTTP), e.g. http://localhost:4318 for the
    #: Tempo in docker-compose. Unset: traces are recorded but not sent.
    otel_exporter_otlp_endpoint: Optional[str] = None
    #: Model alias as configured in the gateway, for parsing and guides.
    llm_model: str = "deepseek-flash"
    #: Model for the trip assistant. It calls tools, so it must support
    #: function calling through the gateway. Defaults to `llm_model`.
    agent_model: Optional[str] = None
    #: Tool-calling rounds per message before the assistant has to stop.
    #: Bounds both latency and spend if the model loops.
    # Tool rounds per message. 6 was too tight for compound requests ("add a night
    # view and book it for the evening" needs find, add, plan, book, plan): the agent
    # eval saw deepseek-flash run out on those while getting the plan right. 8 lets
    # them finish; simple requests stop well before either limit (median ~3 calls).
    agent_max_steps: int = 8
    # Input and output across the main tool loop, including its final summary.
    agent_token_budget: int = 90000

    #: Enables real walking times from the Mapbox Matrix API. Without it the
    #: planner falls back to estimating from straight-line distance.
    mapbox_token: Optional[str] = None
    #: Mapbox routing profile: walking, cycling, or driving.
    travel_profile: str = "walking"

    #: Enables cities beyond the local dataset, from Google Places Text
    #: Search. Without it, only `poi_dataset_city` can be planned.
    google_places_api_key: Optional[str] = None
    #: With a Places key, plan every city from live data, the dataset city
    #: included: only live data has ratings. The dataset stays the fallback
    #: for that city, and the only source without a key.
    prefer_live_places: bool = True
    #: How long a Places search is reused, in minutes. Memory only, so it
    #: also ends with the server process: Google's terms allow storing only
    #: place ids and (for 30 days) coordinates.
    places_cache_ttl_minutes: float = 60.0
    #: Photos on place cards, fetched per place through its id. Each photo
    #: costs a Place Details (photos field) and a Place Photo request.
    google_places_photos: bool = True


settings = Settings()
