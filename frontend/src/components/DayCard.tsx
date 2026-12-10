import { Fragment, useState } from 'react';
import { categoryStyle } from '../data/categories';
import type { DayHours, DayPlan, Leg, PlaceSummary, Stop } from '../types/itinerary';
import { LEG_LABELS, ROUTE_KIND_LABELS, clock, dayColor, duration, stayPresets, toMinutes } from '../types/itinerary';
import DayTimeline from './DayTimeline';
import { PhotoCredit, StopThumb } from './StopPhoto';
import TravellerBadge from './TravellerBadge';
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
  /** Set how long to stay at a stop; null goes back to the planner's stay. */
  onSetStay: (poiId: string, minutes: number | null) => void;
  /** Hold a stop on this day at a set time; null lets it move again. */
  onBook: (dayIndex: number, poiId: string, minute: number | null) => void;
  /** Give this day its own hours; null goes back to the trip's. */
  onSetHours: (dayIndex: number, hours: DayHours | null) => void;
  /** Whether this day has hours of its own. */
  hasOwnHours: boolean;
  hotelName: string | null;
}

/** "HH:MM" options from `from` to `to` minutes, every `step`. */
function times(from: number, to: number, step = 30): number[] {
  const out: number[] = [];
  for (let m = from; m <= to; m += step) out.push(m);
  return out;
}

/** The trip from or to the hotel, as a leg row. */
function HotelLeg({ leg, label }: { leg: Leg; label: string }) {
  return (
    <li className={`leg leg-hotel leg-${leg.mode}`}>
      <span className="leg-summary">
        <svg className="leg-hotel-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d="M2 13V4m0 6h12v3M14 10V8a2 2 0 0 0-2-2H7v4M4.5 8.5h0" />
        </svg>
        <span className="leg-mode">{label}</span>
        <span>
          {LEG_LABELS[leg.mode]} {duration(leg.minutes)}
        </span>
        <span className="leg-km">{leg.km.toFixed(1)} km</span>
      </span>
    </li>
  );
}

/** How long to stay, and whether to arrive at a set time, for one stop. */
function StopTimeEditor({
  stop,
  dayIndex,
  isBusy,
  onSetStay,
  onBook,
  onClose,
}: {
  stop: Stop;
  dayIndex: number;
  isBusy: boolean;
  onSetStay: (poiId: string, minutes: number | null) => void;
  onBook: (dayIndex: number, poiId: string, minute: number | null) => void;
  onClose: () => void;
}) {
  const normal = stop.default_stay_minutes ?? stop.avg_stay_minutes;
  const [minutes, setMinutes] = useState(String(stop.avg_stay_minutes));
  const [at, setAt] = useState(stop.arrival_time);
  const custom = Number(minutes);
  const customValid = Number.isInteger(custom) && custom >= 10 && custom <= 600;

  function setStay(value: number) {
    onSetStay(stop.poi_id, value === normal ? null : value);
    onClose();
  }

  return (
    <div className="stop-editor" onClick={(e) => e.stopPropagation()}>
      <p className="stop-editor-label">How long here?</p>
      <div className="stay-presets" role="group" aria-label={`Stay at ${stop.name}`}>
        {stayPresets(normal).map((preset) => (
          <button
            key={preset.label}
            type="button"
            className={`chip ${stop.avg_stay_minutes === preset.minutes ? 'is-on' : ''}`}
            aria-pressed={stop.avg_stay_minutes === preset.minutes}
            disabled={isBusy}
            onClick={() => setStay(preset.minutes)}
          >
            {preset.label}
            <span className="chip-sub">{duration(preset.minutes)}</span>
          </button>
        ))}
        <form
          className="stay-custom"
          onSubmit={(e) => {
            e.preventDefault();
            if (customValid) setStay(custom);
          }}
        >
          <input
            type="number"
            min={10}
            max={600}
            step={5}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
            aria-label="Minutes"
          />
          <span>min</span>
          <button type="submit" className="btn-secondary" disabled={isBusy || !customValid}>
            Set
          </button>
        </form>
      </div>
      <p className="stop-editor-label">Arrive at a set time?</p>
      <form
        className="stay-custom"
        onSubmit={(e) => {
          e.preventDefault();
          if (at) {
            onBook(dayIndex, stop.poi_id, toMinutes(at));
            onClose();
          }
        }}
      >
        <input type="time" value={at} onChange={(e) => setAt(e.target.value)} step={300} aria-label="Arrival time" />
        <button type="submit" className="btn-secondary" disabled={isBusy || !at}>
          {stop.booked ? 'Change time' : 'Keep this time'}
        </button>
        {stop.booked && (
          <button
            type="button"
            className="link"
            disabled={isBusy}
            onClick={() => {
              onBook(dayIndex, stop.poi_id, null);
              onClose();
            }}
          >
            Let it move
          </button>
        )}
      </form>
      <p className="stop-editor-hint">
        For a ticket or a reservation: the stop stays on this day at that time, and the rest of the day is
        planned around it.
      </p>
    </div>
  );
}

/** This day's own start and end. */
function HoursEditor({
  day,
  hasOwnHours,
  isBusy,
  onSetHours,
  onClose,
}: {
  day: DayPlan;
  hasOwnHours: boolean;
  isBusy: boolean;
  onSetHours: (dayIndex: number, hours: DayHours | null) => void;
  onClose: () => void;
}) {
  const [start, setStart] = useState(toMinutes(day.hours_start ?? '09:00'));
  const [end, setEnd] = useState(toMinutes(day.hours_end ?? '19:00'));
  const valid = end - start >= 60;
  return (
    <form
      className="hours-editor"
      onSubmit={(e) => {
        e.preventDefault();
        if (!valid) return;
        onSetHours(day.day_index, { day_index: day.day_index, start_minute: start, end_minute: end });
        onClose();
      }}
    >
      <label>
        Start
        <select value={start} onChange={(e) => setStart(Number(e.target.value))}>
          {times(5 * 60, 18 * 60).map((m) => (
            <option key={m} value={m}>
              {clock(m)}
            </option>
          ))}
        </select>
      </label>
      <label>
        End
        <select value={end} onChange={(e) => setEnd(Number(e.target.value))}>
          {times(9 * 60, 24 * 60).map((m) => (
            <option key={m} value={m}>
              {clock(m)}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" className="btn-secondary" disabled={isBusy || !valid}>
        Use for day {day.day_index}
      </button>
      {hasOwnHours && (
        <button
          type="button"
          className="link"
          disabled={isBusy}
          onClick={() => {
            onSetHours(day.day_index, null);
            onClose();
          }}
        >
          Use the trip's hours
        </button>
      )}
      {!valid && <span className="hours-error">The day needs at least an hour.</span>}
    </form>
  );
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
  onSetStay,
  onBook,
  onSetHours,
  hasOwnHours,
  hotelName,
}: Props) {
  // A route day keeps the route's own order: no dragging, pinning or removing stops.
  const routeId = day.route_id ?? null;
  const [draggingFrom, setDraggingFrom] = useState<number | null>(null);
  const [dropTarget, setDropTarget] = useState<number | null>(null);
  const [openLegs, setOpenLegs] = useState<Set<number>>(new Set());
  const [editing, setEditing] = useState<string | null>(null);
  const [editingHours, setEditingHours] = useState(false);
  const ownStart = day.hours_start ? toMinutes(day.hours_start) : dayStart;
  const ownEnd = day.hours_end ? toMinutes(day.hours_end) : dayEnd;
  const lateBy = day.late_by_minutes ?? 0;
  const hotelLegs = day.hotel_legs ?? [];
  const lengthened = day.stops.filter((stop) => stop.stay_set);
  const color = dayColor(day.day_index);
  const placeIdOf = (stop: Stop) => stop.google_place_id ?? lookup.get(stop.poi_id)?.google_place_id;
  // The day at a glance: its best-known stops, and how it gets between them.
  const highlights = [...day.stops]
    .filter((stop) => !stop.meal)
    .sort((a, b) => (lookup.get(b.poi_id)?.rating_count ?? 0) - (lookup.get(a.poi_id)?.rating_count ?? 0))
    .slice(0, 3);
  const walkKm = day.legs.filter((leg) => leg.mode === 'walk').reduce((sum, leg) => sum + leg.km, 0);
  const rideMinutes = day.legs
    .filter((leg) => leg.mode !== 'walk')
    .reduce((sum, leg) => sum + leg.minutes, 0);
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
      <header className="day-head day-overview">
        <button
          type="button"
          className="day-title"
          onClick={() => onFocus(isFocused ? null : day.day_index)}
          aria-pressed={isFocused}
          title={isFocused ? 'Show every day on the map' : 'Show this day on the map'}
        >
          <span className="day-big" aria-hidden="true">
            {day.day_index}
          </span>
          <span className="day-title-text">
            <span id={`day-${day.day_index}-title`} className="day-name">
              Day {day.day_index}
              {day.route_kind && <span className="day-route-kind">{ROUTE_KIND_LABELS[day.route_kind]}</span>}
            </span>
            <span className="day-area">{day.route_title ?? day.district_label}</span>
            {day.starts_at && day.ends_at && (
              <span className={`day-span ${lateBy > 0 ? 'is-late' : ''}`}>
                {day.starts_at} to {day.ends_at}
              </span>
            )}
          </span>
        </button>
        {!routeId && (
          <button
            type="button"
            className={`day-hours ${hasOwnHours ? 'is-own' : ''}`}
            onClick={() => setEditingHours((open) => !open)}
            aria-expanded={editingHours}
            disabled={isBusy}
            title="Set when this day starts and ends"
          >
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <circle cx="8" cy="8" r="6" />
              <path d="M8 4.5V8l2.5 1.5" />
            </svg>
            {clock(ownStart)}–{clock(ownEnd)}
          </button>
        )}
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
        {highlights.length > 0 && (
          <div className="day-highlights">
            <span className="day-faces" aria-hidden="true">
              {highlights.map((stop) => (
                <StopThumb
                  key={stop.poi_id}
                  className="day-face"
                  placeId={placeIdOf(stop)}
                  category={stop.category}
                  name={stop.name}
                />
              ))}
            </span>
            <span className="day-highlight-names">
              {highlights.map((stop) => stop.name).join(', ')}
            </span>
          </div>
        )}
        <p className="day-stats">
          <span>
            <strong>{day.stops.length}</strong> {day.stops.length === 1 ? 'stop' : 'stops'}
          </span>
          {walkKm > 0 && (
            <span>
              <strong>{walkKm.toFixed(1)} km</strong> on foot
            </span>
          )}
          {rideMinutes > 0 && (
            <span>
              <strong>{duration(rideMinutes)}</strong> riding
            </span>
          )}
        </p>
      </header>

      {editingHours && (
        <HoursEditor
          day={day}
          hasOwnHours={hasOwnHours}
          isBusy={isBusy}
          onSetHours={onSetHours}
          onClose={() => setEditingHours(false)}
        />
      )}

      {lateBy > 0 && (
        <p className="notice notice-warn day-late" role="status">
          Runs to {day.ends_at}, {duration(lateBy)} past the {clock(ownEnd)} end
          {lengthened.length > 0 && (
            <>
              {' '}
              because you gave {lengthened.map((stop) => stop.name).join(' and ')} more time
            </>
          )}
          . Shorten a stay or remove a stop to finish on time.
        </p>
      )}

      {(day.notes ?? []).map((note) => (
        <p key={note} className="notice day-note">
          {note}
        </p>
      ))}

      {day.stops.length > 0 && (
        <DayTimeline
          day={day}
          dayStart={Math.min(ownStart, toMinutes(day.starts_at ?? clock(ownStart)))}
          dayEnd={Math.max(ownEnd, toMinutes(day.ends_at ?? clock(ownEnd)))}
          color={color}
        />
      )}

      <ol className="stops">
        {hotelName && hotelLegs[0] && <HotelLeg leg={hotelLegs[0]} label={`From ${hotelName}`} />}
        {day.stops.map((stop, index) => {
          const leg = day.legs[index];
          return (
            <Fragment key={stop.poi_id}>
              <li
                data-poi={stop.poi_id}
                draggable={!isBusy && !routeId && editing !== stop.poi_id}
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
                <span className="stop-station" aria-hidden="true">
                  <StopThumb placeId={placeIdOf(stop)} category={stop.category} name={stop.name} />
                  <span className="stop-num">{index + 1}</span>
                </span>
                <div className="stop-body">
                  <p className="stop-name">
                    {stop.name}
                    {stop.meal && <span className="stop-chip is-meal">{stop.meal === 'lunch' ? 'Lunch' : 'Dinner'}</span>}
                    {(stop.for_travellers ?? []).length > 0 && (
                      <span className="stop-for" title={`For ${(stop.for_travellers ?? []).join(', ')}`}>
                        {(stop.for_travellers ?? []).map((name) => (
                          <TravellerBadge key={name} name={name} />
                        ))}
                      </span>
                    )}
                    {stop.booked && <span className="stop-chip is-booked">Booked {stop.arrival_time}</span>}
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
                    {routeId ? (
                      <span>Stay {duration(stop.avg_stay_minutes)}</span>
                    ) : (
                      <button
                        type="button"
                        className={`stay-button ${stop.stay_set ? 'is-set' : ''}`}
                        onClick={() => setEditing(editing === stop.poi_id ? null : stop.poi_id)}
                        aria-expanded={editing === stop.poi_id}
                        disabled={isBusy}
                        title="Change how long you stay, or arrive at a set time"
                      >
                        Stay {duration(stop.avg_stay_minutes)}
                        {stop.stay_set && <em> (yours)</em>}
                        <svg viewBox="0 0 16 16" aria-hidden="true">
                          <path d="M4 6l4 4 4-4" />
                        </svg>
                      </button>
                    )}
                    <PhotoCredit placeId={placeIdOf(stop)} />
                  </p>
                  {tips[stop.poi_id] && <p className="stop-tip">{tips[stop.poi_id]}</p>}
                  {editing === stop.poi_id && (
                    <StopTimeEditor
                      stop={stop}
                      dayIndex={day.day_index}
                      isBusy={isBusy}
                      onSetStay={onSetStay}
                      onBook={onBook}
                      onClose={() => setEditing(null)}
                    />
                  )}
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
        {hotelName && hotelLegs[1] && <HotelLeg leg={hotelLegs[1]} label={`Back to ${hotelName}`} />}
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
