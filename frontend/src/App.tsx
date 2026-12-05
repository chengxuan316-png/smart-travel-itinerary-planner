import { useCallback, useRef, useState } from 'react';
import AddPlaceDialog from './components/AddPlaceDialog';
import ItineraryPanel from './components/ItineraryPanel';
import MapView from './components/MapView';
import SearchBar from './components/SearchBar';
import type { Trip } from './components/SearchBar';
import { ItineraryError, fetchItinerary } from './api/itineraryClient';
import { DEFAULT_PLACE, FEATURED, placeQuery } from './data/locations';
import type { Place } from './data/locations';
import type {
  DayEdit,
  ItineraryResponse,
  PlaceSummary,
  PlanRequest,
  PreferenceOverrides,
} from './types/itinerary';

/** Merge a rearranged day into the edits, keeping earlier pins on that day. */
function withEdit(edits: DayEdit[], dayIndex: number, order: string[], placed: string): DayEdit[] {
  const existing = edits.find((edit) => edit.day_index === dayIndex);
  const pinned = Array.from(new Set([...(existing?.pinned ?? []), placed]));
  const updated: DayEdit = { day_index: dayIndex, order, pinned };
  return existing
    ? edits.map((edit) => (edit.day_index === dayIndex ? updated : edit))
    : [...edits, updated];
}

function withoutPin(edits: DayEdit[], dayIndex: number | null, poiId: string): DayEdit[] {
  return edits
    .map((edit) =>
      dayIndex === null || edit.day_index === dayIndex
        ? { ...edit, pinned: edit.pinned.filter((id) => id !== poiId) }
        : edit,
    )
    .filter((edit) => edit.pinned.length > 0);
}

/** Stop sending pins the planner had to release, so the next solve does not
 *  run into the same conflict. */
function withoutReleased(edits: DayEdit[], response: ItineraryResponse): DayEdit[] {
  return response.day_plans.reduce(
    (pruned, day) =>
      day.released_pins.reduce((acc, pin) => withoutPin(acc, day.day_index, pin.poi_id), pruned),
    edits,
  );
}

const INITIAL_TRIP: Trip = {
  place: DEFAULT_PLACE,
  days: 3,
  mode: 'walking',
  text: 'Relaxed, temples and gardens, lots of cafes',
};

export default function App() {
  const [trip, setTrip] = useState<Trip>(INITIAL_TRIP);
  const [itinerary, setItinerary] = useState<ItineraryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isPlanning, setIsPlanning] = useState(false);
  const [hoveredStopId, setHoveredStopId] = useState<string | null>(null);
  const [focusedDay, setFocusedDay] = useState<number | null>(null);
  const [isAdding, setIsAdding] = useState(false);

  // The request the current plan came from; every edit re-solves a copy.
  const request = useRef<PlanRequest | null>(null);
  const controller = useRef<AbortController | null>(null);

  const solve = useCallback(async (next: PlanRequest) => {
    request.current = next;
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    setIsPlanning(true);
    setError(null);
    try {
      const response = await fetchItinerary(next, abort.signal);
      if (response.day_plans.some((day) => day.released_pins.length > 0)) {
        request.current = { ...next, day_edits: withoutReleased(next.day_edits, response) };
      }
      setItinerary(response);
    } catch (caught) {
      if ((caught as Error).name === 'AbortError') return;
      setError(
        caught instanceof ItineraryError
          ? caught.message
          : 'Something went wrong while planning. Try again.',
      );
    } finally {
      if (controller.current === abort) setIsPlanning(false);
    }
  }, []);

  /** Re-solve the current plan with one thing changed. */
  const resolveWith = useCallback(
    (change: (current: PlanRequest) => PlanRequest) => {
      if (request.current) void solve(change(request.current));
    },
    [solve],
  );

  const plan = useCallback(
    (next: Trip) => {
      setFocusedDay(null);
      // A new trip starts clean: corrections and edits described the old one.
      void solve({
        text: next.text,
        days: next.days,
        city: placeQuery(next.place),
        travel_mode: next.mode,
        overrides: {},
        day_edits: [],
        removed: [],
        added: [],
      });
    },
    [solve],
  );

  function pickFeatured(place: Place) {
    const next = { ...trip, place };
    setTrip(next);
    plan(next);
  }

  const onOverride = (overrides: PreferenceOverrides) =>
    resolveWith((r) => ({ ...r, overrides: { ...r.overrides, ...overrides } }));

  const onRearrange = (dayIndex: number, order: string[], placed: string) =>
    resolveWith((r) => ({ ...r, day_edits: withEdit(r.day_edits, dayIndex, order, placed) }));

  const onRelease = (dayIndex: number, poiId: string) =>
    resolveWith((r) => ({ ...r, day_edits: withoutPin(r.day_edits, dayIndex, poiId) }));

  const onRemove = (poiId: string) =>
    resolveWith((r) => ({
      ...r,
      removed: [...new Set([...r.removed, poiId])],
      added: r.added.filter((id) => id !== poiId),
      day_edits: withoutPin(r.day_edits, null, poiId),
    }));

  const onAdd = (place: PlaceSummary) => {
    setIsAdding(false);
    resolveWith((r) => ({
      ...r,
      added: [...new Set([...r.added, place.poi_id])],
      removed: r.removed.filter((id) => id !== place.poi_id),
    }));
  };

  const planned = new Set(
    itinerary?.day_plans.flatMap((day) => day.stops.map((stop) => stop.poi_id)) ?? [],
  );

  return (
    <div className={`app ${itinerary ? 'has-plan' : 'is-home'}`}>
      <header className="topbar">
        <a className="brand" href="/" aria-label="Itinerary Planner, start over">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <path d="M7 24c3-9 6-3 9-8s5-8 9-8" />
            <circle cx="7" cy="24" r="2.6" />
            <circle cx="25" cy="8" r="2.6" />
          </svg>
          <span>Itinerary Planner</span>
        </a>
        <SearchBar trip={trip} onChange={setTrip} onSubmit={() => plan(trip)} isPlanning={isPlanning} />
      </header>

      {isPlanning && <div className="progress" role="progressbar" aria-label="Planning" />}

      {error && (
        <div className="banner" role="alert">
          <p>{error}</p>
          <button type="button" className="link" onClick={() => setError(null)}>
            Dismiss
          </button>
        </div>
      )}

      {itinerary ? (
        <main className="results">
          <div className="results-list">
            <ItineraryPanel
              itinerary={itinerary}
              isPlanning={isPlanning}
              focusedDay={focusedDay}
              removedCount={request.current?.removed.length ?? 0}
              onFocusDay={setFocusedDay}
              onHoverStop={setHoveredStopId}
              onRearrange={onRearrange}
              onRelease={onRelease}
              onRemove={onRemove}
              onRestoreRemoved={() => resolveWith((r) => ({ ...r, removed: [] }))}
              onOverride={onOverride}
              onAddPlace={() => setIsAdding(true)}
            />
          </div>
          <div className="results-map">
            <MapView itinerary={itinerary} hoveredStopId={hoveredStopId} focusedDay={focusedDay} />
          </div>
        </main>
      ) : (
        <main className="home">
          <h1 className="home-title">Where to next?</h1>
          <p className="home-lede">
            Pick a city, say what you are into, and get days grouped by neighbourhood and timed
            around opening hours, with the way between every stop.
          </p>
          <div className="destinations">
            {FEATURED.map((place) => (
              <button
                key={`${place.city}-${place.country}`}
                type="button"
                className="destination"
                onClick={() => pickFeatured(place)}
                disabled={isPlanning}
              >
                <span className="destination-city">{place.city}</span>
                <span className="destination-country">{place.country}</span>
              </button>
            ))}
          </div>
        </main>
      )}

      {isAdding && itinerary && (
        <AddPlaceDialog
          city={request.current?.city ?? itinerary.meta.poi_city}
          planned={planned}
          onAdd={onAdd}
          onClose={() => setIsAdding(false)}
        />
      )}
    </div>
  );
}
