import { useEffect, useState } from 'react';
import { ItineraryError, fetchTransit } from '../api/itineraryClient';
import type { Stop, TransitRoute } from '../types/itinerary';
import { duration } from '../types/itinerary';
import { ModeIcon } from './SearchBar';

/** One lookup per hop per session: each is a paid Google request. */
const routes = new Map<string, Promise<TransitRoute>>();

interface Props {
  from: Stop;
  to: Stop;
}

const VEHICLES: Record<string, string> = {
  SUBWAY: 'Subway',
  METRO_RAIL: 'Metro',
  HEAVY_RAIL: 'Train',
  COMMUTER_TRAIN: 'Train',
  HIGH_SPEED_TRAIN: 'Bullet train',
  RAIL: 'Train',
  MONORAIL: 'Monorail',
  TRAM: 'Tram',
  LIGHT_RAIL: 'Light rail',
  BUS: 'Bus',
  INTERCITY_BUS: 'Bus',
  TROLLEYBUS: 'Trolleybus',
  FERRY: 'Ferry',
  CABLE_CAR: 'Cable car',
  FUNICULAR: 'Funicular',
};

/**
 * Japan, roughly. Google's apps have Japanese timetables but its API does
 * not license them, so every Japanese hop comes back empty.
 */
function inJapan(stop: Stop): boolean {
  return stop.lat > 24 && stop.lat < 46 && stop.lng > 122.5 && stop.lng < 146.5;
}

/** The same hop in Google Maps, which does have transit everywhere it can. */
function mapsLink(from: Stop, to: Stop): string {
  const params = new URLSearchParams({
    api: '1',
    origin: `${from.lat},${from.lng}`,
    destination: `${to.lat},${to.lng}`,
    travelmode: 'transit',
  });
  return `https://www.google.com/maps/dir/?${params}`;
}

function MapsLink({ from, to }: Props) {
  return (
    <a className="transit-maps" href={mapsLink(from, to)} target="_blank" rel="noopener noreferrer">
      Open in Google Maps
    </a>
  );
}

function metres(m: number): string {
  return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m / 10) * 10} m`;
}

/**
 * The hop as Google would route it on transit: walks and rides, with each
 * line's name, colour, stops and times. Fetched when the hop is opened.
 */
export default function TransitDetails({ from, to }: Props) {
  const [route, setRoute] = useState<TransitRoute | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const key = `${from.poi_id}>${to.poi_id}@${from.departure_time}`;
    if (!routes.has(key)) {
      routes.set(
        key,
        fetchTransit(from, to, from.departure_time).catch((caught) => {
          routes.delete(key); // let a later open try again
          throw caught;
        }),
      );
    }
    let cancelled = false;
    routes
      .get(key)
      ?.then((r) => !cancelled && setRoute(r))
      .catch((caught) => {
        if (cancelled) return;
        setError(caught instanceof ItineraryError ? caught.message : 'Could not load directions.');
      });
    return () => {
      cancelled = true;
    };
  }, [from, to]);

  if (error) {
    return (
      <p className="transit-note">
        {inJapan(from)
          ? 'Google does not share transit directions for Japan with apps like this one.'
          : error}{' '}
        <MapsLink from={from} to={to} />
      </p>
    );
  }
  if (!route) return <p className="transit-note">Finding the route…</p>;

  return (
    <div className="transit">
      <ol className="transit-steps">
        {route.steps.map((step, i) =>
          step.kind === 'walk' ? (
            <li key={i} className="transit-walk">
              <ModeIcon mode="walk" />
              <span>
                Walk {duration(step.minutes)}
                {step.meters > 0 && <span className="transit-sub"> {metres(step.meters)}</span>}
              </span>
            </li>
          ) : (
            <li key={i} className="transit-ride">
              <span
                className="line-badge"
                style={{
                  background: step.line_color ?? 'var(--ink)',
                  color: step.line_text_color ?? '#fff',
                }}
              >
                {step.line_short || VEHICLES[step.vehicle_type ?? ''] || 'Line'}
              </span>
              <span className="transit-ride-body">
                <span className="transit-ride-line">
                  {step.line_name ?? VEHICLES[step.vehicle_type ?? ''] ?? 'Transit'}
                  {step.headsign && <span className="transit-sub"> toward {step.headsign}</span>}
                </span>
                <span className="transit-sub">
                  {step.from_stop} to {step.to_stop}
                  {step.stop_count ? `, ${step.stop_count} ${step.stop_count === 1 ? 'stop' : 'stops'}` : ''}
                  {step.depart_text && step.arrive_text && `, ${step.depart_text}–${step.arrive_text}`}
                </span>
              </span>
              <span className="transit-mins">{duration(step.minutes)}</span>
            </li>
          ),
        )}
      </ol>
      <p className="transit-note">
        {duration(route.minutes)} door to door by Google transit directions, for a typical
        weekday. Times are indicative. <MapsLink from={from} to={to} />
      </p>
    </div>
  );
}
