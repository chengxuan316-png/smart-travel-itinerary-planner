import { Fragment, useState } from 'react';
import type React from 'react';
import { fetchPhoto } from '../api/itineraryClient';
import { categoryStyle } from '../data/categories';
import type { DayPlan, PlaceSummary } from '../types/itinerary';
import { LEG_LABELS, ROUTE_KIND_LABELS, dayColor, duration } from '../types/itinerary';
import DayTimeline from './DayTimeline';
import PlacePhoto from './PlacePhoto';
import { CategoryIcon } from './PlaceCard';
import TransitDetails from './TransitDetails';
import { ModeIcon } from './SearchBar';

interface Props {
  day: DayPlan;
  /** The city's places by id, for each stop's photo. */
  lookup: Map<string, PlaceSummary>;
  dayStart: number;
  dayEnd: number;
  isFocused: boolean;
  isBusy: boolean;
  onFocus: (dayIndex: number | null) => void;
  onHoverStop: (poiId: string | null) => void;
  /** Called with the day's new order and the stop the traveller placed. */
  onRearrange: (dayIndex: number, order: string[], placed: string) => void;
  onRelease: (dayIndex: number, poiId: string) => void;
  onRemove: (poiId: string) => void;
  /** Take a chosen one-day route back out of the trip. */
  onRemoveRoute: (routeId: string) => void;
  tips: Record<string, string>;
}

/** The order with `from` lifted out and dropped at `to`. */
function moved(order: string[], from: number, to: number): string[] {
  const next = [...order];
  const [lifted] = next.splice(from, 1);
  next.splice(to, 0, lifted);
  return next;
}

export default function DayCard({
  day,
  lookup,
  dayStart,
  dayEnd,
  isFocused,
  isBusy,
  onFocus,
  onHoverStop,
  onRearrange,
  onRelease,
  onRemove,
  onRemoveRoute,
  tips,
}: Props) {
  // A route day keeps the route's own order: no dragging, pinning or removing stops.
  const routeId = day.route_id ?? null;
  const [draggingFrom, setDraggingFrom] = useState<number | null>(null);
  const [dropTarget, setDropTarget] = useState<number | null>(null);
  const [openLegs, setOpenLegs] = useState<Set<number>>(new Set());
  const color = dayColor(day.day_index);
  const order = day.stops.map((stop) => stop.poi_id);

  function place(from: number, to: number) {
    if (from === to || to < 0 || to >= order.length) return;
    onRearrange(day.day_index, moved(order, from, to), order[from]);
  }

  function handleDrop(to: number) {
    if (draggingFrom !== null) place(draggingFrom, to);
    setDraggingFrom(null);
    setDropTarget(null);
  }

  return (
    <section
      className={`day ${isFocused ? 'is-focused' : ''}`}
      style={{ ['--day' as string]: color }}
      aria-labelledby={`day-${day.day_index}-title`}
    >
      <header className="day-head">
        <button
          type="button"
          className="day-title"
          onClick={() => onFocus(isFocused ? null : day.day_index)}
          aria-pressed={isFocused}
          title={isFocused ? 'Show every day on the map' : 'Show this day on the map'}
        >
          <span className="day-num">{day.day_index}</span>
          <span>
            <span id={`day-${day.day_index}-title`} className="day-name">
              Day {day.day_index}
              <span className="day-area">{day.route_title ?? day.district_label}</span>
              {day.route_kind && <span className="day-route-kind">{ROUTE_KIND_LABELS[day.route_kind]}</span>}
            </span>
            <span className="day-facts">
              {day.starts_at && day.ends_at && (
                <span>
                  {day.starts_at}–{day.ends_at}
                </span>
              )}
              <span>
                {day.stops.length} {day.stops.length === 1 ? 'stop' : 'stops'}
              </span>
              <span>{day.total_distance_km} km</span>
            </span>
          </span>
        </button>
        {routeId && (
          <button
            type="button"
            className="link day-route-remove"
            onClick={() => onRemoveRoute(routeId)}
            disabled={isBusy}
          >
            Remove route
          </button>
        )}
      </header>

      {day.stops.length > 0 && (
        <ul className="day-strip" aria-hidden="true">
          {day.stops.slice(0, 5).map((stop) => {
            const placeId = stop.google_place_id ?? lookup.get(stop.poi_id)?.google_place_id;
            const style = categoryStyle(stop.category);
            return (
              <li
                key={stop.poi_id}
                className="day-strip-tile place-tile"
                style={{ '--tile': style.tint, '--tile-ink': style.color } as React.CSSProperties}
              >
                <CategoryIcon category={stop.category} />
                {placeId && (
                  <PlacePhoto
                    lookupKey={placeId}
                    load={() => fetchPhoto(placeId, 800)}
                    name={stop.name}
                  />
                )}
              </li>
            );
          })}
        </ul>
      )}

      {day.stops.length > 0 && (
        <DayTimeline day={day} dayStart={dayStart} dayEnd={dayEnd} color={color} />
      )}

      <ol className="stops">
        {day.stops.map((stop, index) => {
          const leg = day.legs[index];
          return (
            <Fragment key={stop.poi_id}>
              <li
                data-poi={stop.poi_id}
                draggable={!isBusy && !routeId}
                className={[
                  'stop',
                  stop.pinned ? 'is-pinned' : '',
                  draggingFrom === index ? 'is-dragging' : '',
                  dropTarget === index && draggingFrom !== index ? 'is-drop-target' : '',
                ]
                  .filter(Boolean)
                  .join(' ')}
                onMouseEnter={() => onHoverStop(stop.poi_id)}
                onMouseLeave={() => onHoverStop(null)}
                onDragStart={() => setDraggingFrom(index)}
                onDragEnd={() => {
                  setDraggingFrom(null);
                  setDropTarget(null);
                }}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDropTarget(index);
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  handleDrop(index);
                }}
              >
                <time className="stop-time">{stop.arrival_time}</time>
                <span className="stop-num" aria-hidden="true">
                  {index + 1}
                </span>
                <div className="stop-body">
                  <p className="stop-name">
                    {stop.name}
                    {stop.pinned && (
                      <button
                        type="button"
                        className="pin"
                        onClick={() => onRelease(day.day_index, stop.poi_id)}
                        disabled={isBusy}
                        title="Let the planner move this stop again"
                      >
                        Pinned
                        <svg viewBox="0 0 12 12" aria-hidden="true">
                          <path d="M3 3l6 6M9 3l-6 6" />
                        </svg>
                      </button>
                    )}
                  </p>
                  <p className="stop-meta">
                    <span>{categoryStyle(stop.category).one}</span>
                    {!routeId && <span>{stop.district}</span>}
                    {!routeId && (
                      <span>
                        Open {stop.opening_hours}
                        {stop.hours_estimated && <em> (estimated)</em>}
                      </span>
                    )}
                    <span>Stay {duration(stop.avg_stay_minutes)}</span>
                  </p>
                  {tips[stop.poi_id] && <p className="stop-tip">{tips[stop.poi_id]}</p>}
                </div>
                {!routeId && (
                <div className="stop-actions">
                  <button
                    type="button"
                    onClick={() => place(index, index - 1)}
                    disabled={isBusy || index === 0}
                    aria-label={`Move ${stop.name} earlier`}
                    title="Move earlier"
                  >
                    <svg viewBox="0 0 16 16" aria-hidden="true">
                      <path d="M4 10l4-4 4 4" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    onClick={() => place(index, index + 1)}
                    disabled={isBusy || index === day.stops.length - 1}
                    aria-label={`Move ${stop.name} later`}
                    title="Move later"
                  >
                    <svg viewBox="0 0 16 16" aria-hidden="true">
                      <path d="M4 6l4 4 4-4" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    className="remove"
                    onClick={() => onRemove(stop.poi_id)}
                    disabled={isBusy}
                    aria-label={`Remove ${stop.name} from the trip`}
                    title="Remove from the trip"
                  >
                    <svg viewBox="0 0 16 16" aria-hidden="true">
                      <path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />
                    </svg>
                  </button>
                </div>
                )}
              </li>
              {leg && (
                <li className={`leg leg-${leg.mode} ${openLegs.has(index) ? 'is-open' : ''}`}>
                  {leg.mode === 'transit' ? (
                    <button
                      type="button"
                      className="leg-toggle"
                      aria-expanded={openLegs.has(index)}
                      onClick={() =>
                        setOpenLegs((open) => {
                          const next = new Set(open);
                          if (next.has(index)) next.delete(index);
                          else next.add(index);
                          return next;
                        })
                      }
                    >
                      <ModeIcon mode={leg.mode} />
                      <span className="leg-mode">{LEG_LABELS[leg.mode]}</span>
                      <span>about {duration(leg.minutes)}</span>
                      <span className="leg-km">{leg.km.toFixed(1)} km</span>
                      <span className="leg-more">{openLegs.has(index) ? 'Hide route' : 'Show route'}</span>
                    </button>
                  ) : (
                    <span className="leg-summary">
                      <ModeIcon mode={leg.mode} />
                      <span className="leg-mode">{LEG_LABELS[leg.mode]}</span>
                      <span>{duration(leg.minutes)}</span>
                      <span className="leg-km">{leg.km.toFixed(1)} km</span>
                    </span>
                  )}
                  {leg.note && <span className="leg-note">{leg.note}</span>}
                  {openLegs.has(index) && day.stops[index + 1] && (
                    <TransitDetails from={stop} to={day.stops[index + 1]} />
                  )}
                </li>
              )}
            </Fragment>
          );
        })}
      </ol>

      {day.released_pins.length > 0 && (
        <div className="notice notice-warn" role="status">
          <p className="notice-title">
            {day.released_pins.length === 1
              ? "Couldn't keep that placement"
              : "Couldn't keep these placements"}
          </p>
          <ul>
            {day.released_pins.map((pin) => (
              <li key={pin.poi_id}>
                <strong>{pin.name}</strong> {pin.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {day.skipped.length > 0 && (
        <details className="notice">
          <summary>
            {day.skipped.length === 1
              ? "1 place didn't fit this day"
              : `${day.skipped.length} places didn't fit this day`}
          </summary>
          <ul>
            {day.skipped.map((skipped) => (
              <li key={skipped.poi_id}>
                <strong>{skipped.name}</strong> {skipped.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
