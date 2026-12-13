from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import knowledge, trip_tools
from app.api.routes import router
from app.api.trips import merge_router
from app.api.trips import router as trips_router
from app.config import settings
from app import telemetry
from app.llm import gateway

app = FastAPI(title="Smart Travel Itinerary Planner API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(knowledge.router)
app.include_router(trip_tools.router)
app.include_router(trips_router)
app.include_router(merge_router)

telemetry.setup(app, settings.otel_exporter_otlp_endpoint)
app.router.on_shutdown.append(gateway.close)
