import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import AddPlaceDialog from './components/AddPlaceDialog';
import ExplorePanel from './components/ExplorePanel';
import { interestCounts, mapPlaces, shownPlaces } from './data/explore';
import FilterBar from './components/FilterBar';
import ItineraryPanel from './components/ItineraryPanel';
import MapView from './components/MapView';
import SearchBar from './components/SearchBar';
import type { Trip } from './components/SearchBar';
import { ItineraryError, fetchCityPhoto, fetchItinerary, fetchPlaces } from './api/itineraryClient';
import PlacePhoto from './components/PlacePhoto';
import { FEATURED, placeQuery } from './data/locations';
import type { Place } from './data/locations';
import type {
  Choices,
  DayEdit,
  ItineraryResponse,
  PlaceSummary,
  PlanRequest,
} from './types/itinerary';
import { DEFAULT_CHOICES, INTERESTS, toOverrides } from './types/itinerary';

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

/** Stop sending pins the planner had to release. */
function withoutReleased(edits: DayEdit[], response: ItineraryResponse): DayEdit[] {
  return response.day_plans.reduce(
    (pruned, day) =>
      day.released_pins.reduce((acc, pin) => withoutPin(acc, day.day_index, pin.poi_id), pruned),
    edits,
  );
}

const placesCache = new Map<string, PlaceSummary[]>();

export default function App() {
  const [trip, setTrip] = useState<Trip>({ place: null, days: 3, mode: 'walking' });
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES);
  const [places, setPlaces] = useState<PlaceSummary[] | null>(null);
  const [placesError, setPlacesError] = useState<string | null>(null);
  const [hearted, setHearted] = useState<Set<string>>(new Set());
  // Places the traveller found by searching; the city's list lacks them.
  const [ownPlaces, setOwnPlaces] = useState<PlaceSummary[]>([]);
  const [itinerary, setItinerary] = useState<ItineraryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isPlanning, setIsPlanning] = useState(false);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [focusedDay, setFocusedDay] = useState<number | null>(null);
  const [isAdding, setIsAdding] = useState(false);

  const request = useRef<PlanRequest | null>(null);
  const controller = useRef<AbortController | null>(null);
  const appRef = useRef<HTMLDivElement>(null);
  const filterRef = useRef<HTMLDivElement>(null);


  const city = trip.place ? placeQuery(trip.place) : null;

  // The sticky map sits under the filter row, which wraps on narrower
  // screens; track its real height rather than assume one line.
  useLayoutEffect(() => {
    const bar = filterRef.current;
    const app = appRef.current;
    if (!bar || !app) return;
    const observer = new ResizeObserver(() => {
      const sticky = getComputedStyle(bar).position === 'sticky';
      app.style.setProperty('--filterbar', sticky ? `${bar.offsetHeight}px` : '0px');
    });
    observer.observe(bar);
    return () => observer.disconnect();
  }, [city]);

  // Load the city's places as soon as it is picked: exploring comes first.
  useEffect(() => {
    if (!city) return;
    if (placesCache.has(city)) {
      setPlaces(placesCache.get(city) ?? null);
      return;
    }
    const abort = new AbortController();
    setPlaces(null);
    setPlacesError(null);
    fetchPlaces(city, abort.signal)
      .then((body) => {
        placesCache.set(city, body.places);
        setPlaces(body.places);
      })
      .catch((caught) => {
        if ((caught as Error).name === 'AbortError') return;
        setPlacesError(
          caught instanceof ItineraryError ? caught.message : `Could not load places in ${city}.`,
        );
      });
    return () => abort.abort();
  }, [city]);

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

  const resolveWith = useCallback(
    (change: (current: PlanRequest) => PlanRequest) => {
      if (request.current) void solve(change(request.current));
    },
    [solve],
  );

  function pickPlace(place: Place) {
    // A new city starts over: its places, saves and plan are its own.
    controller.current?.abort();
    request.current = null;
    setTrip((t) => ({ ...t, place }));
    setItinerary(null);
    setHearted(new Set());
    setOwnPlaces([]);
    setFocusedDay(null);
    setError(null);
    setIsPlanning(false);
  }

  function plan() {
    if (!city) return;
    setFocusedDay(null);
    void solve({
      text: '',
      days: trip.days,
      city,
      travel_mode: trip.mode,
      overrides: toOverrides(choices),
      day_edits: [],
      removed: [],
      added: [...hearted],
      extra_places: ownPlaces,
    });
  }

  function changeChoices(next: Choices) {
    setChoices(next);
    // Once there is a plan, a changed choice re-plans it.
    if (itinerary) resolveWith((r) => ({ ...r, overrides: toOverrides(next) }));
  }

  function toggleHeart(poiId: string) {
    if (itinerary) {
      // On the plan, a place clicked on the map is added to the trip.
      setHearted((h) => new Set(h).add(poiId));
      resolveWith((r) => ({
        ...r,
        added: [...new Set([...r.added, poiId])],
        removed: r.removed.filter((id) => id !== poiId),
      }));
      return;
    }
    setHearted((h) => {
      const next = new Set(h);
      if (next.has(poiId)) next.delete(poiId);
      else next.add(poiId);
      return next;
    });
  }

  const onRearrange = (dayIndex: number, order: string[], placed: string) =>
    resolveWith((r) => ({ ...r, day_edits: withEdit(r.day_edits, dayIndex, order, placed) }));

  const onRelease = (dayIndex: number, poiId: string) =>
    resolveWith((r) => ({ ...r, day_edits: withoutPin(r.day_edits, dayIndex, poiId) }));

  const onRemove = (poiId: string) => {
    setHearted((h) => {
      const next = new Set(h);
      next.delete(poiId);
      return next;
    });
    resolveWith((r) => ({
      ...r,
      removed: [...new Set([...r.removed, poiId])],
      added: r.added.filter((id) => id !== poiId),
      day_edits: withoutPin(r.day_edits, null, poiId),
    }));
  };

  const onAdd = (place: PlaceSummary) => {
    setIsAdding(false);
    toggleHeart(place.poi_id);
  };

  // The list's order is also the map's: earlier places win label space.
  // What explore lists and maps: own and saved places, then must-sees or
  // interest matches by rating. The list order is also the map's label priority.
  const shown = useMemo(
    () => (places ? shownPlaces(places, ownPlaces, hearted, choices.interests) : null),
    [places, ownPlaces, hearted, choices.interests],
  );

  const onMap = useMemo(
    () => (places ? mapPlaces(places, ownPlaces, hearted, choices.interests) : null),
    [places, ownPlaces, hearted, choices.interests],
  );

  const counts = useMemo(
    () =>
      places
        ? interestCounts(
            [...ownPlaces, ...places],
            INTERESTS.map((i) => i.tag),
          )
        : null,
    [places, ownPlaces],
  );

  function addOwn(place: PlaceSummary) {
    setOwnPlaces((own) => (own.some((p) => p.poi_id === place.poi_id) ? own : [place, ...own]));
    setHearted((h) => new Set(h).add(place.poi_id));
    if (itinerary) {
      resolveWith((r) => ({
        ...r,
        extra_places: [...r.extra_places.filter((p) => p.poi_id !== place.poi_id), place],
        added: [...new Set([...r.added, place.poi_id])],
      }));
    }
  }

  const planned = new Set(
    itinerary?.day_plans.flatMap((day) => day.stops.map((stop) => stop.poi_id)) ?? [],
  );
  const stage = !trip.place ? 'home' : itinerary ? 'plan' : 'explore';

  return (
    <div className={`app stage-${stage}`} ref={appRef}>
      <header className="topbar">
        <a className="brand" href="/" aria-label="Itinerary Planner, start over">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <path d="M7 24c3-9 6-3 9-8s5-8 9-8" />
            <circle cx="7" cy="24" r="2.6" />
            <circle cx="25" cy="8" r="2.6" />
          </svg>
          <span>Itinerary Planner</span>
        </a>
        <SearchBar
          trip={trip}
          onPickPlace={pickPlace}
          onChange={setTrip}
          onSubmit={plan}
          isPlanning={isPlanning}
        />
      </header>

      {stage !== 'home' && (
        <div className="filterbar" ref={filterRef}>
          <FilterBar
            choices={choices}
            onChange={changeChoices}
            disabled={isPlanning}
            counts={counts}
          />
        </div>
      )}

      {isPlanning && <div className="progress" role="progressbar" aria-label="Planning" />}

      {error && (
        <div className="banner" role="alert">
          <p>{error}</p>
          <button type="button" className="link" onClick={() => setError(null)}>
            Dismiss
          </button>
        </div>
      )}

      {stage === 'home' ? (
        <main className="home">
          <h1 className="home-title">Where to next?</h1>
          <p className="home-lede">
            Pick a city to see what is there. Choose the pace and what you are into, save the
            places you must see, then plan days grouped by neighbourhood and timed around
            opening hours.
          </p>
          <div className="destinations">
            {FEATURED.map((place) => {
              const query = placeQuery(place);
              return (
                <article key={query} className="destination">
                  <div className="destination-photo">
                    <PlacePhoto
                      lookupKey={`city-photo:${query}`}
                      load={() => fetchCityPhoto(query, 800)}
                      name={place.city}
                    />
                  </div>
                  <button
                    type="button"
                    className="destination-pick"
                    onClick={() => pickPlace(place)}
                  >
                    <span className="destination-city">{place.city}</span>
                    <span className="destination-country">{place.country}</span>
                  </button>
                </article>
              );
            })}
          </div>
          <p className="home-foot">
            Not here? Pick any of 40 cities from <strong>Where</strong> in the search bar.
            <span className="google-attribution">
              Photos from <span lang="en">Google Maps</span>
            </span>
          </p>
        </main>
      ) : (
        <main className="results">
          <div className="results-list">
            {stage === 'plan' && itinerary ? (
              <ItineraryPanel
                itinerary={itinerary}
                places={places ? [...ownPlaces, ...places] : ownPlaces}
                isPlanning={isPlanning}
                focusedDay={focusedDay}
                removedCount={request.current?.removed.length ?? 0}
                onFocusDay={setFocusedDay}
                onHoverStop={setHoveredId}
                onRearrange={onRearrange}
                onRelease={onRelease}
                onRemove={onRemove}
                onRestoreRemoved={() => resolveWith((r) => ({ ...r, removed: [] }))}
                onAddPlace={() => setIsAdding(true)}
                onBack={() => {
                  setItinerary(null);
                  setFocusedDay(null);
                }}
              />
            ) : (
              <ExplorePanel
                city={trip.place?.city ?? ''}
                country={trip.place?.country ?? ''}
                cityQuery={city ?? ''}
                places={places}
                shown={shown}
                counts={counts}
                error={placesError}
                interests={choices.interests}
                hearted={hearted}
                own={ownPlaces}
                hoveredId={hoveredId}
                onHover={setHoveredId}
                onToggleHeart={toggleHeart}
                onAddOwn={addOwn}
                onPickInterest={(tag) => {
                  changeChoices({ ...choices, interests: [tag] });
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }}
              />
            )}
          </div>
          <div className="results-map">
            <MapView
              places={onMap}
              lookup={places ? [...ownPlaces, ...places] : null}
              itinerary={itinerary}
              hearted={hearted}
              hoveredId={hoveredId}
              focusedDay={focusedDay}
              onHover={setHoveredId}
              onToggleHeart={toggleHeart}
            />
          </div>
        </main>
      )}

      {stage === 'explore' && places && (
        <div className="plan-cta">
          <button type="button" onClick={plan} disabled={isPlanning}>
            {isPlanning
              ? 'Planning…'
              : hearted.size > 0
                ? `Plan ${trip.days} days with ${hearted.size} must-see${hearted.size === 1 ? '' : 's'}`
                : `Plan ${trip.days} days`}
          </button>
        </div>
      )}

      {isAdding && city && (
        <AddPlaceDialog city={city} planned={planned} onAdd={onAdd} onClose={() => setIsAdding(false)} />
      )}
    </div>
  );
}
