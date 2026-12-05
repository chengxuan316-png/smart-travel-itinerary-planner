import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { CONTINENTS, DEFAULT_PLACE } from '../data/locations';
import type { Place } from '../data/locations';
import type { TravelMode } from '../types/itinerary';
import { TRAVEL_MODES } from '../types/itinerary';

export interface Trip {
  place: Place | null;
  days: number;
  mode: TravelMode;
}

interface Props {
  trip: Trip;
  onPickPlace: (place: Place) => void;
  onChange: (trip: Trip) => void;
  /** Plans the trip; only offered once a place is picked. */
  onSubmit: () => void;
  isPlanning: boolean;
}

type Segment = 'where' | 'days' | 'mode' | null;

const MAX_DAYS = 14;

/**
 * Where, how long and how to get around. Picking a place opens it for
 * exploring straight away; planning comes after, from the same bar.
 */
export default function SearchBar({ trip, onPickPlace, onChange, onSubmit, isPlanning }: Props) {
  const [open, setOpen] = useState<Segment>(null);
  const root = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(null);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(null);
    }
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  function toggle(segment: Segment) {
    setOpen((current) => (current === segment ? null : segment));
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!trip.place) {
      setOpen('where');
      return;
    }
    setOpen(null);
    onSubmit();
  }

  const mode = TRAVEL_MODES.find((m) => m.value === trip.mode) ?? TRAVEL_MODES[0];

  return (
    <form
      ref={root}
      className={`search ${open ? 'has-open' : ''}`}
      onSubmit={handleSubmit}
      role="search"
    >
      <button
        type="button"
        className={`search-seg seg-where ${open === 'where' ? 'is-open' : ''}`}
        aria-expanded={open === 'where'}
        onClick={() => toggle('where')}
      >
        <span className="seg-label">Where</span>
        {trip.place ? (
          <span className="seg-value">
            {trip.place.city}
            <span className="seg-sub">{trip.place.country}</span>
          </span>
        ) : (
          <span className="seg-value seg-placeholder">Search destinations</span>
        )}
      </button>

      <button
        type="button"
        className={`search-seg seg-days ${open === 'days' ? 'is-open' : ''}`}
        aria-expanded={open === 'days'}
        onClick={() => toggle('days')}
      >
        <span className="seg-label">How long</span>
        <span className="seg-value">
          {trip.days} {trip.days === 1 ? 'day' : 'days'}
        </span>
      </button>

      <button
        type="button"
        className={`search-seg seg-mode ${open === 'mode' ? 'is-open' : ''}`}
        aria-expanded={open === 'mode'}
        onClick={() => toggle('mode')}
      >
        <span className="seg-label">Getting around</span>
        <span className="seg-value">{mode.label}</span>
      </button>

      <button type="submit" className="search-go" disabled={isPlanning}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          {trip.place ? (
            <path d="M5 12h11M12 6l6 6-6 6" />
          ) : (
            <>
              <circle cx="10.5" cy="10.5" r="6.5" />
              <path d="m15.5 15.5 5 5" />
            </>
          )}
        </svg>
        <span>{isPlanning ? 'Planning' : trip.place ? 'Plan trip' : 'Search'}</span>
      </button>

      {open === 'where' && (
        <LocationPanel
          value={trip.place ?? DEFAULT_PLACE}
          onPick={(place) => {
            setOpen(null);
            onPickPlace(place);
          }}
        />
      )}

      {open === 'days' && (
        <div className="search-panel panel-days" role="dialog" aria-label="Trip length">
          <p className="panel-title">How many days?</p>
          <div className="stepper">
            <button
              type="button"
              aria-label="One day fewer"
              disabled={trip.days <= 1}
              onClick={() => onChange({ ...trip, days: trip.days - 1 })}
            >
              −
            </button>
            <output aria-live="polite">{trip.days}</output>
            <button
              type="button"
              aria-label="One day more"
              disabled={trip.days >= MAX_DAYS}
              onClick={() => onChange({ ...trip, days: trip.days + 1 })}
            >
              +
            </button>
          </div>
          <p className="panel-note">Up to {MAX_DAYS} days. Each day is planned around one area.</p>
        </div>
      )}

      {open === 'mode' && (
        <div className="search-panel panel-mode" role="dialog" aria-label="Getting around">
          {TRAVEL_MODES.map((option) => (
            <button
              key={option.value}
              type="button"
              className={`mode-option ${option.value === trip.mode ? 'is-selected' : ''}`}
              aria-pressed={option.value === trip.mode}
              onClick={() => {
                onChange({ ...trip, mode: option.value });
                setOpen(null);
              }}
            >
              <ModeIcon mode={option.value} />
              <span>
                <strong>{option.label}</strong>
                <small>{option.detail}</small>
              </span>
            </button>
          ))}
        </div>
      )}
    </form>
  );
}

function LocationPanel({ value, onPick }: { value: Place; onPick: (place: Place) => void }) {
  const [continent, setContinent] = useState(value.continent);
  const [country, setCountry] = useState(value.country);

  const countries = CONTINENTS.find((c) => c.name === continent)?.countries ?? [];
  const cities = countries.find((c) => c.name === country)?.cities ?? [];

  return (
    <div className="search-panel panel-where" role="dialog" aria-label="Choose a destination">
      <div className="where-col">
        <p className="panel-title">Continent</p>
        <ul>
          {CONTINENTS.map((c) => (
            <li key={c.name}>
              <button
                type="button"
                className={c.name === continent ? 'is-selected' : ''}
                onClick={() => {
                  setContinent(c.name);
                  setCountry(c.countries[0].name);
                }}
              >
                {c.name}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="where-col">
        <p className="panel-title">Country or region</p>
        <ul>
          {countries.map((c) => (
            <li key={c.name}>
              <button
                type="button"
                className={c.name === country ? 'is-selected' : ''}
                onClick={() => setCountry(c.name)}
              >
                {c.name}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="where-col where-cities">
        <p className="panel-title">City</p>
        <ul>
          {cities.map((city) => (
            <li key={city}>
              <button
                type="button"
                className={city === value.city && country === value.country ? 'is-selected' : ''}
                onClick={() => onPick({ continent, country, city })}
              >
                {city}
                {city === 'Tokyo' && <small>Curated</small>}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function ModeIcon({ mode }: { mode: TravelMode | 'walk' | 'transit' | 'drive' | 'cycle' }) {
  const kind =
    mode === 'walking' || mode === 'walk'
      ? 'walk'
      : mode === 'driving' || mode === 'drive'
        ? 'drive'
        : mode === 'cycling' || mode === 'cycle'
          ? 'cycle'
          : 'transit';
  return (
    <svg className={`mode-icon mode-${kind}`} viewBox="0 0 24 24" aria-hidden="true">
      {kind === 'walk' && (
        <>
          <circle cx="13" cy="4.5" r="1.8" />
          <path d="M10 21l2.2-6.2L15 17v4M8 12.5l2.4-4.3 3.8 1.2 2 3.1M12.2 14.8l-1.4-6" />
        </>
      )}
      {kind === 'transit' && (
        <>
          <rect x="6" y="3.5" width="12" height="13" rx="3" />
          <path d="M6 10.5h12M9 20l-1.5 1.5M15 20l1.5 1.5M9 13.6h.01M15 13.6h.01" />
        </>
      )}
      {kind === 'drive' && (
        <>
          <path d="M5 16.5V12l1.8-4.6A2 2 0 0 1 8.7 6h6.6a2 2 0 0 1 1.9 1.4L19 12v4.5H5Z" />
          <path d="M5 12h14M7.5 19v-2.5M16.5 19v-2.5" />
        </>
      )}
      {kind === 'cycle' && (
        <>
          <circle cx="6" cy="16" r="3.5" />
          <circle cx="18" cy="16" r="3.5" />
          <path d="M6 16l4-7h5l3 7M10 9l2.5 7H6M14 6h2" />
        </>
      )}
    </svg>
  );
}
