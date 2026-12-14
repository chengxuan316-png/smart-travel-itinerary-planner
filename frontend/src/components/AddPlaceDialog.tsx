import { useEffect, useMemo, useRef, useState } from 'react';
import { ItineraryError, fetchPlaces, searchPlaces } from '../api/itineraryClient';
import type { PlaceSummary } from '../types/itinerary';

interface Props {
  city: string;
  planned: Set<string>;
  onAdd: (place: PlaceSummary) => void;
  onClose: () => void;
}

const cache = new Map<string, PlaceSummary[]>();

/** Search the city's candidates and add one to the trip as a must-visit. */
export default function AddPlaceDialog({ city, planned, onAdd, onClose }: Props) {
  const [places, setPlaces] = useState<PlaceSummary[] | null>(cache.get(city) ?? null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    input.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    if (cache.has(city)) return;
    const controller = new AbortController();
    fetchPlaces(city, controller.signal)
      .then((body) => {
        cache.set(city, body.places);
        setPlaces(body.places);
      })
      .catch((caught) => {
        if ((caught as Error).name === 'AbortError') return;
        setError(caught instanceof ItineraryError ? caught.message : 'Could not load places.');
      });
    return () => controller.abort();
  }, [city]);

  // Anything else in the city, from Google, once the traveller has typed a
  // little: a pause first, as each search is a paid request.
  const [found, setFound] = useState<PlaceSummary[] | null>(null);
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    const text = query.trim();
    if (text.length < 3) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setSearching(true);
      searchPlaces(city, text, controller.signal)
        .then((body) => setFound(body.places))
        .catch(() => { if (!controller.signal.aborted) setFound([]); })
        .finally(() => { if (!controller.signal.aborted) setSearching(false); });
    }, 500);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      setSearching(false);
    };
  }, [city, query]);

  const matches = useMemo(() => {
    if (!places) return [];
    const needle = query.trim().toLowerCase();
    return places
      .filter((p) => !planned.has(p.poi_id))
      .filter(
        (p) =>
          !needle ||
          p.name.toLowerCase().includes(needle) ||
          p.district.toLowerCase().includes(needle) ||
          p.category.replace('_', ' ').includes(needle) ||
          p.tags.some((t) => t.includes(needle)),
      )
      .slice(0, 60);
  }, [places, planned, query]);

  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="add-title">
        <header className="dialog-head">
          <h2 id="add-title">Add a place in {city.split(',')[0]}</h2>
          <button type="button" className="dialog-close" onClick={onClose} aria-label="Close">
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
          </button>
        </header>
        <input
          ref={input}
          className="dialog-search"
          value={query}
          onChange={(e) => { setQuery(e.target.value); setFound(null); }}
          placeholder="Search by name, area or kind of place, or anything on Google Maps"
        />
        <div className="dialog-body">
          {error && <p className="dialog-empty">{error}</p>}
          {!error && !places && <p className="dialog-empty">Loading places…</p>}
          {places && matches.length === 0 && !found?.length && !searching && (
            <p className="dialog-empty">Nothing matches. Try a broader word, like “park”.</p>
          )}
          <ul className="place-list">
            {matches.map((p) => (
              <li key={p.poi_id}>
                <div>
                  <p className="place-name">{p.name}</p>
                  <p className="place-meta">
                    <span>{p.district}</span>
                    <span>
                      Open {p.opening_hours}
                      {p.hours_estimated && ' (estimated)'}
                    </span>
                  </p>
                </div>
                <button type="button" onClick={() => onAdd(p)}>
                  Add
                </button>
              </li>
            ))}
          </ul>
          {query.trim().length >= 3 && (
            <GoogleResults
              found={found}
              searching={searching}
              hide={new Set([...matches.map((p) => p.poi_id), ...planned])}
              onAdd={onAdd}
            />
          )}
        </div>
        <p className="dialog-foot">
          Added places are kept in the trip; the planner picks the day that fits them best.
        </p>
      </div>
    </div>
  );
}

function GoogleResults({
  found,
  searching,
  hide,
  onAdd,
}: {
  found: PlaceSummary[] | null;
  searching: boolean;
  hide: Set<string>;
  onAdd: (place: PlaceSummary) => void;
}) {
  const fresh = (found ?? []).filter((p) => !hide.has(p.poi_id));
  return (
    <section className="dialog-google">
      <p className="dialog-group">More from Google Maps</p>
      {searching && <p className="dialog-empty">Searching…</p>}
      {!searching && found && fresh.length === 0 && (
        <p className="dialog-empty">Nothing else found.</p>
      )}
      <ul className="place-list">
        {fresh.map((p) => (
          <li key={p.poi_id}>
            <div>
              <p className="place-name">{p.name}</p>
              <p className="place-meta">
                <span>{p.district}</span>
                {p.rating ? <span>★ {p.rating.toFixed(1)}</span> : null}
                <span>
                  Open {p.opening_hours}
                  {p.hours_estimated && ' (estimated)'}
                </span>
              </p>
            </div>
            <button type="button" onClick={() => onAdd(p)}>
              Add
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
