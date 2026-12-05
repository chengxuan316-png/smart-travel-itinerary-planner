import { useState } from 'react';
import type { DayPlan } from '../types/itinerary';
import { dayColor } from '../types/itinerary';

interface Props {
  day: DayPlan;
  solver?: string;
  onHoverStop: (poiId: string | null) => void;
  /** Called with the day's new order and the stop the traveller placed. */
  onRearrange: (dayIndex: number, order: string[], placed: string) => void;
  onRelease: (dayIndex: number, poiId: string) => void;
  isBusy: boolean;
}

function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} hr` : `${hours} hr ${rest} min`;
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
  solver,
  onHoverStop,
  onRearrange,
  onRelease,
  isBusy,
}: Props) {
  const [isOpen, setIsOpen] = useState(true);
  const [draggingFrom, setDraggingFrom] = useState<number | null>(null);
  const [dropTarget, setDropTarget] = useState<number | null>(null);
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
    <article className="day-card" style={{ borderLeftColor: color }}>
      <button
        type="button"
        className="day-header"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((open) => !open)}
      >
        <span className="day-badge" style={{ background: color }}>
          {day.day_index}
        </span>
        <span className="day-heading">
          <span className="day-district">{day.district_label}</span>
          <span className="day-summary">
            {day.starts_at && day.ends_at ? `${day.starts_at}–${day.ends_at} · ` : ''}
            {day.stops.length} stops · {day.total_distance_km} km
          </span>
        </span>
        <span className={`chevron ${isOpen ? 'open' : ''}`} aria-hidden="true" />
      </button>

      {isOpen && (
        <ol className="stop-list">
          {day.stops.map((stop, index) => (
            <li
              key={stop.poi_id}
              draggable={!isBusy}
              className={[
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
              <span className="stop-time">{stop.arrival_time}</span>
              <span className="stop-order" style={{ borderColor: color }}>
                {stop.order_index + 1}
              </span>
              <span className="stop-body">
                <span className="stop-name">
                  {stop.name}
                  {stop.pinned && (
                    <button
                      type="button"
                      className="pin-chip"
                      onClick={() => onRelease(day.day_index, stop.poi_id)}
                      disabled={isBusy}
                      title="Release this stop and let the planner move it"
                    >
                      pinned ✕
                    </button>
                  )}
                </span>
                <span className="stop-meta">
                  until {stop.departure_time} · {stop.category.replace('_', ' ')} ·{' '}
                  {stop.district} · open {stop.opening_hours}
                  {stop.hours_estimated ? ' (estimated)' : ''}
                </span>
              </span>
              <span className="stop-move">
                <button
                  type="button"
                  onClick={() => place(index, index - 1)}
                  disabled={isBusy || index === 0}
                  aria-label={`Move ${stop.name} earlier`}
                  title="Move earlier"
                >
                  ↑
                </button>
                <button
                  type="button"
                  onClick={() => place(index, index + 1)}
                  disabled={isBusy || index === day.stops.length - 1}
                  aria-label={`Move ${stop.name} later`}
                  title="Move later"
                >
                  ↓
                </button>
              </span>
            </li>
          ))}
        </ol>
      )}

      {isOpen && day.released_pins.length > 0 && (
        <div className="skipped released" role="status">
          <p className="skipped-heading">
            {day.released_pins.length === 1
              ? "Couldn't keep that placement"
              : "Couldn't keep these placements"}
          </p>
          <ul>
            {day.released_pins.map((pin) => (
              <li key={pin.poi_id}>
                <span className="skipped-name">{pin.name}</span>
                <span className="skipped-reason">{pin.reason}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {isOpen && day.skipped.length > 0 && (
        <div className="skipped">
          <p className="skipped-heading">
            {day.skipped.length === 1 ? "Couldn't fit" : "Couldn't fit these"}
          </p>
          <ul>
            {day.skipped.map((skipped) => (
              <li key={skipped.poi_id}>
                <span className="skipped-name">{skipped.name}</span>
                <span className="skipped-reason">{skipped.reason}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {isOpen && solver && (
        <p className="day-solver">
          {formatMinutes(day.total_travel_minutes)} travelling ·{' '}
          {formatMinutes(day.total_stay_minutes)} at stops · scheduled by {solver}
        </p>
      )}
    </article>
  );
}
