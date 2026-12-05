import { useEffect, useRef, useState } from 'react';
import { ItineraryError, searchPlaces } from '../api/itineraryClient';
import type { PlaceSummary } from '../types/itinerary';

interface Props {
  city: string;
  known: Set<string>;
  onAdd: (place: PlaceSummary) => void;
}

/** Search Google for any place in the city and add it as a must-see. */
export default function OwnPlaceSearch({ city, known, onAdd }: Props) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<PlaceSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  // Search a moment after typing stops, not on every key: each search is a
  // paid Google request.
  useEffect(() => {
    const text = query.trim();
    if (text.length < 2) {
      setResults(null);
      setError(null);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      searchPlaces(city, text, controller.signal)
        .then((body) => {
          setResults(body.places);
          setError(null);
        })
        .catch((caught) => {
          if ((caught as Error).name === 'AbortError') return;
          setResults(null);
          setError(caught instanceof ItineraryError ? caught.message : 'Search failed. Try again.');
        });
    }, 450);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [city, query]);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener('mousedown', onPointer);
    return () => document.removeEventListener('mousedown', onPointer);
  }, [open]);

  const cityName = city.split(',')[0];

  return (
    <div className="own-search" ref={root}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="10.5" cy="10.5" r="6.5" />
        <path d="m15.5 15.5 5 5" />
      </svg>
      <input
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
        placeholder={`Add your own place in ${cityName}: a café, a shop, a viewpoint…`}
        aria-label={`Search for a place in ${cityName} to add`}
      />
      {open && (results || error) && (
        <div className="own-results" role="listbox">
          {error && <p className="own-empty">{error}</p>}
          {results && results.length === 0 && (
            <p className="own-empty">Nothing found for “{query.trim()}” in {cityName}.</p>
          )}
          {results?.map((place) => {
            const added = known.has(place.poi_id);
            return (
              <div key={place.poi_id} className="own-result" role="option" aria-selected={false}>
                <div>
                  <p className="place-name">{place.name}</p>
                  <p className="place-meta">
                    <span>{place.district}</span>
                    {place.rating ? <span>★ {place.rating.toFixed(1)}</span> : null}
                    <span>
                      {place.opening_hours === '24/7' ? 'Always open' : place.opening_hours}
                      {place.hours_estimated && ' (est.)'}
                    </span>
                  </p>
                </div>
                <button
                  type="button"
                  disabled={added}
                  onClick={() => {
                    onAdd(place);
                    setQuery('');
                    setResults(null);
                    setOpen(false);
                  }}
                >
                  {added ? 'Added' : 'Add'}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
