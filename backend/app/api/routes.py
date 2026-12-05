from fastapi import APIRouter, HTTPException

from app.api.schemas import ItineraryRequest, ItineraryResponse
from app.optimization.clustering import InsufficientCandidatesError
from app.optimization.pipeline import build_itinerary
from app.places.provider import PlacesUnavailableError, UnsupportedCityError

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/itinerary", response_model=ItineraryResponse)
def create_itinerary(request: ItineraryRequest) -> ItineraryResponse:
    """Solve an itinerary for a free-text request."""
    try:
        return build_itinerary(
            request.text, request.days, day_edits=request.day_edits
        )
    except InsufficientCandidatesError as error:
        # The request is well-formed but unsatisfiable — the filters left
        # too few places to fill the requested days.
        raise HTTPException(status_code=422, detail=str(error))
    except UnsupportedCityError as error:
        # Well-formed, but for a city this deployment cannot plan.
        raise HTTPException(status_code=422, detail=str(error))
    except PlacesUnavailableError as error:
        # The upstream place data failed, not the request.
        raise HTTPException(status_code=502, detail=str(error))
