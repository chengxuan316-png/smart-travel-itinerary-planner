import { useState } from 'react';
import type { DayPlan } from '../types/itinerary';
import { dayColor } from '../types/itinerary';

interface Props {
  day: DayPlan;
  solver?: string;
  onHoverStop: (poiId: string | null) => void;
}

function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} hr` : `${hours} hr ${rest} min`;
}

export default function DayCard({ day, solver, onHoverStop }: Props) {
  const [isOpen, setIsOpen] = useState(true);
  const color = dayColor(day.day_index);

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
          {day.stops.map((stop) => (
            <li
              key={stop.poi_id}
              onMouseEnter={() => onHoverStop(stop.poi_id)}
              onMouseLeave={() => onHoverStop(null)}
            >
              <span className="stop-time">{stop.arrival_time}</span>
              <span className="stop-order" style={{ borderColor: color }}>
                {stop.order_index + 1}
              </span>
              <span className="stop-body">
                <span className="stop-name">{stop.name}</span>
                <span className="stop-meta">
                  until {stop.departure_time} · {stop.category.replace('_', ' ')} ·{' '}
                  {stop.district} · open {stop.opening_hours}
                </span>
              </span>
            </li>
          ))}
        </ol>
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
