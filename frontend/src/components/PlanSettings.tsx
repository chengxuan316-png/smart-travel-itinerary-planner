import { useEffect, useState } from 'react';
import { searchPlaces } from '../api/itineraryClient';
import type { Hotel, Meals, PlaceSummary } from '../types/itinerary';
import { clock } from '../types/itinerary';

interface Props {
  city: string;
  hotel: Hotel | null;
  meals: Meals;
  isBusy: boolean;
  onHotel: (hotel: Hotel | null) => void;
  onMeals: (meals: Meals) => void;
}

const LUNCH_TIMES = range(11 * 60, 14 * 60 + 30);
const DINNER_TIMES = range(17 * 60, 21 * 60 + 30);

function range(from: number, to: number, step = 30): number[] {
  const out: number[] = [];
  for (let m = from; m <= to; m += step) out.push(m);
  return out;
}

/** Where the days start and end, and when to eat: settings for the whole trip. */
export default function PlanSettings({ city, hotel, meals, isBusy, onHotel, onMeals }: Props) {
  const [isChoosing, setIsChoosing] = useState(false);
  // Folded to one line: these are set once per trip, and open they pushed
  // the first day below the fold.
  const [isOpen, setIsOpen] = useState(false);

  const summary = [
    hotel ? `Staying at ${hotel.name}` : 'No hotel set',
    meals.lunch_minute === null ? 'no lunch' : `lunch ~${clock(meals.lunch_minute)}`,
    meals.dinner_minute === null ? 'no dinner' : `dinner ~${clock(meals.dinner_minute)}`,
  ].join(' · ');

  if (!isOpen) {
    return (
      <button type="button" className="plan-settings-summary" onClick={() => setIsOpen(true)}>
        <span>{summary}</span>
        <span className="plan-settings-edit">Hotel & meals</span>
      </button>
    );
  }

  return (
    <section className="plan-settings" aria-label="Trip settings">
      <button type="button" className="link plan-settings-close" onClick={() => setIsOpen(false)}>
        Done
      </button>
      <div className="setting">
        <span className="setting-name">Hotel</span>
        {hotel && !isChoosing ? (
          <span className="setting-value">
            <strong>{hotel.name}</strong>
            <span className="setting-hint">Each day starts and ends here.</span>
            <button type="button" className="link" disabled={isBusy} onClick={() => setIsChoosing(true)}>
              Change
            </button>
            <button type="button" className="link" disabled={isBusy} onClick={() => onHotel(null)}>
              Remove
            </button>
          </span>
        ) : (
          <HotelSearch
            city={city}
            isBusy={isBusy}
            onPick={(next) => {
              onHotel(next);
              setIsChoosing(false);
            }}
            onCancel={hotel ? () => setIsChoosing(false) : undefined}
          />
        )}
      </div>

      <div className="setting">
        <span className="setting-name">Meals</span>
        <span className="setting-value meals">
          <MealTime
            label="Lunch"
            minute={meals.lunch_minute}
            options={LUNCH_TIMES}
            fallback={12 * 60 + 30}
            isBusy={isBusy}
            onChange={(lunch_minute) => onMeals({ ...meals, lunch_minute })}
          />
          <MealTime
            label="Dinner"
            minute={meals.dinner_minute}
            options={DINNER_TIMES}
            fallback={19 * 60}
            isBusy={isBusy}
            onChange={(dinner_minute) => onMeals({ ...meals, dinner_minute })}
          />
        </span>
      </div>
    </section>
  );
}

function MealTime({
  label,
  minute,
  options,
  fallback,
  isBusy,
  onChange,
}: {
  label: string;
  minute: number | null;
  options: number[];
  fallback: number;
  isBusy: boolean;
  onChange: (minute: number | null) => void;
}) {
  const on = minute !== null;
  return (
    <span className={`meal ${on ? 'is-on' : ''}`}>
      <label className="meal-toggle">
        <input
          type="checkbox"
          checked={on}
          disabled={isBusy}
          onChange={(e) => onChange(e.target.checked ? fallback : null)}
        />
        {label}
      </label>
      {on && (
        <select
          value={minute}
          disabled={isBusy}
          onChange={(e) => onChange(Number(e.target.value))}
          aria-label={`${label} time`}
        >
          {options.map((m) => (
            <option key={m} value={m}>
              around {clock(m)}
            </option>
          ))}
        </select>
      )}
    </span>
  );
}

function HotelSearch({
  city,
  isBusy,
  onPick,
  onCancel,
}: {
  city: string;
  isBusy: boolean;
  onPick: (hotel: Hotel) => void;
  onCancel?: () => void;
}) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<PlaceSummary[]>([]);
  const [state, setState] = useState<'idle' | 'searching' | 'none' | 'error'>('idle');

  useEffect(() => {
    const text = query.trim();
    if (text.length < 3) {
      setResults([]);
      setState('idle');
      return;
    }
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      setState('searching');
      searchPlaces(city, text, abort.signal)
        .then((body) => {
          setResults(body.places.slice(0, 5));
          setState(body.places.length ? 'idle' : 'none');
        })
        .catch((caught) => {
          if ((caught as Error).name !== 'AbortError') setState('error');
        });
    }, 400);
    return () => {
      window.clearTimeout(timer);
      abort.abort();
    };
  }, [city, query]);

  return (
    <span className="setting-value hotel-search">
      <input
        type="search"
        placeholder="Where are you staying? Hotel name or address"
        value={query}
        disabled={isBusy}
        onChange={(e) => setQuery(e.target.value)}
        aria-label="Hotel"
      />
      {onCancel && (
        <button type="button" className="link" onClick={onCancel}>
          Cancel
        </button>
      )}
      {state === 'searching' && <span className="setting-hint">Searching…</span>}
      {state === 'none' && <span className="setting-hint">Nothing found in {city.split(',')[0]}. Try the street address.</span>}
      {state === 'error' && <span className="setting-hint">Search isn't available right now.</span>}
      {results.length > 0 && (
        <ul className="hotel-results">
          {results.map((place) => (
            <li key={place.poi_id}>
              <button
                type="button"
                onClick={() =>
                  onPick({
                    name: place.name,
                    lat: place.lat,
                    lng: place.lng,
                    google_place_id: place.google_place_id ?? null,
                  })
                }
              >
                <strong>{place.name}</strong>
                <span>{place.district}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}
