import type React from 'react';
import { fetchPhoto } from '../api/itineraryClient';
import { categoryStyle } from '../data/categories';
import type { DayRoute, Stop } from '../types/itinerary';
import { ROUTE_KIND_LABELS, duration } from '../types/itinerary';
import { CategoryIcon } from './PlaceCard';
import PlacePhoto from './PlacePhoto';

interface Props {
  route: DayRoute;
  chosen: boolean;
  /** Days the trip has, and how many routes already take one. */
  tripDays: number;
  routeDaysUsed: number;
  saved: Set<string>;
  hoveredId: string | null;
  onBack: () => void;
  onToggleRoute: (route: DayRoute) => void;
  onToggleStop: (stop: Stop) => void;
  onHover: (poiId: string | null) => void;
}

/**
 * One route in full: what it is, how hard, how to get there, what to watch
 * for, and its stops in order. It can take a day of the trip as it is, or
 * single stops can be saved into the plan.
 */
export default function RoutePanel({
  route,
  chosen,
  tripDays,
  routeDaysUsed,
  saved,
  hoveredId,
  onBack,
  onToggleRoute,
  onToggleStop,
  onHover,
}: Props) {
  const full = !chosen && routeDaysUsed >= tripDays;
  const stops = route.day.stops;

  return (
    <article className="route-panel">
      <button type="button" className="back" onClick={onBack}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M10 3 5 8l5 5" />
        </svg>
        Back to the city
      </button>

      <p className="route-kind is-inline">{ROUTE_KIND_LABELS[route.kind]}</p>
      <h1 className="route-title">{route.title}</h1>
      <p className="route-summary">{route.summary}</p>

      <dl className="route-facts">
        {route.from_city && (
          <div>
            <dt>Getting there</dt>
            <dd>{route.from_city}</dd>
          </div>
        )}
        {route.distance_km > 0 && (
          <div>
            <dt>Distance</dt>
            <dd>{route.distance_km} km</dd>
          </div>
        )}
        <div>
          <dt>Time</dt>
          <dd>{route.duration_text}</dd>
        </div>
        {route.difficulty && (
          <div>
            <dt>Difficulty</dt>
            <dd>{route.difficulty}</dd>
          </div>
        )}
      </dl>

      {route.getting_there && (
        <section className="route-note">
          <h2>How to get there</h2>
          <p>{route.getting_there}</p>
        </section>
      )}
      {route.alert && (
        <p className="route-alert" role="note">
          {route.alert}
        </p>
      )}

      <div className="route-actions">
        <button
          type="button"
          className={`route-use ${chosen ? 'is-chosen' : ''}`}
          disabled={full}
          onClick={() => onToggleRoute(route)}
        >
          {chosen ? 'Remove from my trip' : 'Use as a day of my trip'}
        </button>
        <p className="route-actions-note">
          {full
            ? `All ${tripDays} days are already routes. Add a day in the search bar first.`
            : chosen
              ? 'This route takes one day of your trip, in this order.'
              : 'Takes one day as laid out here; the other days are planned around it.'}
        </p>
      </div>

      <h2 className="section-title route-stops-title">The stops</h2>
      <ol className="route-stops">
        {stops.map((stop, index) => {
          const style = categoryStyle(stop.category);
          const leg = route.day.legs[index];
          const isSaved = saved.has(stop.poi_id);
          return (
            <li
              key={stop.poi_id}
              className={`route-stop ${hoveredId === stop.poi_id ? 'is-hovered' : ''}`}
              onMouseEnter={() => onHover(stop.poi_id)}
              onMouseLeave={() => onHover(null)}
            >
              <div
                className="route-stop-photo place-tile"
                style={{ '--tile': style.tint, '--tile-ink': style.color } as React.CSSProperties}
              >
                <CategoryIcon category={stop.category} />
                {stop.google_place_id && (
                  <PlacePhoto
                    lookupKey={stop.google_place_id}
                    load={() => fetchPhoto(stop.google_place_id ?? '', 800)}
                    name={stop.name}
                  />
                )}
              </div>
              <div className="route-stop-body">
                <p className="route-stop-name">
                  <span className="route-stop-num">{index + 1}</span>
                  {stop.name}
                </p>
                {route.stop_notes[stop.poi_id] && (
                  <p className="route-stop-note">{route.stop_notes[stop.poi_id]}</p>
                )}
                <p className="route-stop-meta">
                  <span>
                    {stop.arrival_time}, about {duration(stop.avg_stay_minutes)} here
                  </span>
                </p>
                {leg && (
                  <p className="route-stop-leg">
                    {leg.note
                      ? `Then: ${leg.note}, about ${duration(leg.minutes)}`
                      : `Then about ${duration(leg.minutes)} on foot, ${leg.km} km`}
                  </p>
                )}
              </div>
              {!chosen && (
                <button
                  type="button"
                  className={`heart is-inline ${isSaved ? 'is-saved' : ''}`}
                  aria-pressed={isSaved}
                  aria-label={isSaved ? `Unsave ${stop.name}` : `Save ${stop.name} to plan it`}
                  onClick={() => onToggleStop(stop)}
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M12 20.5s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.6a4.3 4.3 0 0 1 7.5 2.7c0 5.6-7.5 10.2-7.5 10.2Z" />
                  </svg>
                </button>
              )}
            </li>
          );
        })}
      </ol>

      {route.source_url && (
        <p className="route-source">
          Facts, times and conditions from{' '}
          <a href={route.source_url} target="_blank" rel="noopener noreferrer">
            {route.source_name ?? 'the source'}
          </a>
          . Times between stops are estimates that add up to its total.
        </p>
      )}
      {route.kind === 'neighbourhood' && (
        <p className="route-source">
          Built by the planner from the city's best-rated places and timed to their opening hours.
        </p>
      )}
    </article>
  );
}
