"""HTTP for shared trips. The key travels in the X-Trip-Key header."""

from fastapi import APIRouter, Header, HTTPException

from app.api.schemas import (
    PlanMerge,
    PlanMerged,
    TripChange,
    TripCreate,
    TripCreated,
    TripSave,
    TripSaved,
    TripState,
)
from app.trips import service

router = APIRouter(prefix="/api/trips")

NOT_FOUND = "No trip at this link. Check the link, or ask for a new one."


@router.post("", response_model=TripCreated, status_code=201)
def create_trip(body: TripCreate) -> TripCreated:
    trip = service.create(body.plan, body.author)
    return TripCreated(trip_id=trip.id, edit_key=trip.edit_key, view_key=trip.view_key, version=trip.version)


@router.get("/{trip_id}", response_model=TripState)
def open_trip(trip_id: str, since: int = 0, x_trip_key: str = Header(default="")) -> TripState:
    """The trip as it is now, plus what changed after version `since`.

    Polled by everyone with the trip open: `since` is the version they have,
    and nothing after it means nothing to do.
    """
    try:
        trip, role, newer, latest = service.changes_since(trip_id, x_trip_key, since)
    except service.TripNotFound:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return TripState(
        trip_id=trip.id,
        version=trip.version,
        role=role,
        view_key=trip.view_key if role == service.EDIT else None,
        plan=latest.plan,
        changes=[TripChange(version=v.version, author=v.author, changes=v.changes) for v in newer],
    )


@router.put("/{trip_id}", response_model=TripSaved)
def save_trip(trip_id: str, body: TripSave, x_trip_key: str = Header(default="")) -> TripSaved:
    try:
        saved = service.save(trip_id, x_trip_key, body.base_version, body.plan, body.author)
    except service.TripNotFound:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    except service.TripReadOnly:
        raise HTTPException(status_code=403, detail="This link can only view the trip. Ask for the edit link.")
    except service.TripConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    return TripSaved(
        version=saved.version,
        plan=saved.plan,
        merged=saved.merged,
        theirs=[TripChange(**change) for change in saved.theirs],
        conflicts=saved.conflicts,
    )


merge_router = APIRouter(prefix="/api/plans")


@merge_router.post("/merge", response_model=PlanMerged)
def merge_plans(body: PlanMerge) -> PlanMerged:
    """The server's three-way merge, for edits the page must merge itself:
    an assistant reply that arrives after the plan moved on, or a draft to
    rebase onto a save that brought in others' edits."""
    merged, conflicts = service.merge_plans(body.base, body.mine, body.theirs, body.whose)
    return PlanMerged(plan=merged, conflicts=conflicts)
