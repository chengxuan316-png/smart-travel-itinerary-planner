from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.api.trips import merge_router
from app.api.trips import router as trips_router
from app.config import settings

app = FastAPI(title="Smart Travel Itinerary Planner API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(trips_router)
app.include_router(merge_router)
