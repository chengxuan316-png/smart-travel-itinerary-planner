import type { ItineraryResponse, PreferenceOverrides } from '../types/itinerary';
import { TRAVEL_MODES, isRoutedTravel, nluLabel } from '../types/itinerary';
import DayCard from './DayCard';
import PreferenceChips from './PreferenceChips';

interface Props {
  itinerary: ItineraryResponse;
  isPlanning: boolean;
  focusedDay: number | null;
  removedCount: number;
  onFocusDay: (dayIndex: number | null) => void;
  onHoverStop: (poiId: string | null) => void;
  onRearrange: (dayIndex: number, order: string[], placed: string) => void;
  onRelease: (dayIndex: number, poiId: string) => void;
  onRemove: (poiId: string) => void;
  onRestoreRemoved: () => void;
  onOverride: (overrides: PreferenceOverrides) => void;
  onAddPlace: () => void;
}

export default function ItineraryPanel({
  itinerary,
  isPlanning,
  focusedDay,
  removedCount,
  onFocusDay,
  onHoverStop,
  onRearrange,
  onRelease,
  onRemove,
  onRestoreRemoved,
  onOverride,
  onAddPlace,
}: Props) {
  const { meta, preferences, day_plans: dayPlans } = itinerary;
  const mode = TRAVEL_MODES.find((m) => m.value === meta.travel_profile) ?? TRAVEL_MODES[0];
  const parserNote = nluLabel(meta);
  const cityName = meta.poi_city.split(',')[0] || preferences.city;

  return (
    <div className={`plan ${isPlanning ? 'is-resolving' : ''}`}>
      <header className="plan-head">
        <div>
          <h1 className="plan-city">{cityName}</h1>
          <p className="plan-facts">
            <span>
              {dayPlans.length} {dayPlans.length === 1 ? 'day' : 'days'}
            </span>
            <span>{meta.num_scheduled_pois} stops</span>
            <span>{mode.label}</span>
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={onAddPlace} disabled={isPlanning}>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M8 3v10M3 8h10" />
          </svg>
          Add a place
        </button>
      </header>

      <PreferenceChips preferences={preferences} onChange={onOverride} disabled={isPlanning} />

      <div className="plan-notes">
        {parserNote && (
          <p className={meta.nlu_source === 'mock_fallback' ? 'note note-warn' : 'note'}>
            {parserNote}
          </p>
        )}
        {!isRoutedTravel(meta) && (
          <p className="note">Travel times are estimated from distance, not routed.</p>
        )}
        {meta.poi_source === 'google_places' && (
          <p className="note">
            Places from Google, only those with opening hours (markets are estimated).
          </p>
        )}
        {removedCount > 0 && (
          <p className="note">
            {removedCount === 1 ? '1 place removed.' : `${removedCount} places removed.`}{' '}
            <button type="button" className="link" onClick={onRestoreRemoved} disabled={isPlanning}>
              Put back
            </button>
          </p>
        )}
      </div>

      <div className="days">
        {dayPlans.map((day) => (
          <DayCard
            key={day.day_index}
            day={day}
            dayStart={preferences.day_start_minute}
            dayEnd={preferences.day_end_minute}
            isFocused={focusedDay === day.day_index}
            isBusy={isPlanning}
            onFocus={onFocusDay}
            onHoverStop={onHoverStop}
            onRearrange={onRearrange}
            onRelease={onRelease}
            onRemove={onRemove}
          />
        ))}
      </div>

      <p className="plan-foot">
        Drag a stop or use the arrows to place it yourself; the rest of the day is re-planned
        around it. Times follow opening hours and real travel between stops.
      </p>
    </div>
  );
}
