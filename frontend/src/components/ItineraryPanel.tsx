import { useMemo } from 'react';
import type { ItineraryResponse, PlaceSummary } from '../types/itinerary';
import { TRAVEL_MODES, isRoutedTravel, nluLabel } from '../types/itinerary';
import DayCard from './DayCard';

interface Props {
  itinerary: ItineraryResponse;
  /** The city's places, for photos of the stops. */
  places: PlaceSummary[];
  isPlanning: boolean;
  focusedDay: number | null;
  removedCount: number;
  onFocusDay: (dayIndex: number | null) => void;
  onHoverStop: (poiId: string | null) => void;
  onRearrange: (dayIndex: number, order: string[], placed: string) => void;
  onRelease: (dayIndex: number, poiId: string) => void;
  onRemove: (poiId: string) => void;
  onRemoveRoute: (routeId: string) => void;
  onRestoreRemoved: () => void;
  onAddPlace: () => void;
  onImportGuide: () => void;
  /** What a pasted guide said about places, by poi id. */
  tips: Record<string, string>;
  onBack: () => void;
}

export default function ItineraryPanel({
  itinerary,
  places,
  isPlanning,
  focusedDay,
  removedCount,
  onFocusDay,
  onHoverStop,
  onRearrange,
  onRelease,
  onRemove,
  onRemoveRoute,
  onRestoreRemoved,
  onAddPlace,
  onImportGuide,
  tips,
  onBack,
}: Props) {
  const { meta, preferences, day_plans: dayPlans } = itinerary;
  const lookup = useMemo(() => new Map(places.map((p) => [p.poi_id, p])), [places]);
  const mode = TRAVEL_MODES.find((m) => m.value === meta.travel_profile) ?? TRAVEL_MODES[0];
  const parserNote = nluLabel(meta);
  const cityName = meta.poi_city.split(',')[0] || preferences.city;

  return (
    <div className={`plan ${isPlanning ? 'is-resolving' : ''}`}>
      <button type="button" className="back" onClick={onBack}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M10 3 5 8l5 5" />
        </svg>
        All places in {cityName}
      </button>

      <header className="plan-head">
        <div>
          <h1 className="plan-city">Your {dayPlans.length}-day plan</h1>
          <p className="plan-facts">
            <span>{meta.num_scheduled_pois} stops</span>
            <span>{mode.label}</span>
          </p>
        </div>
        <div className="plan-head-actions">
          <button type="button" className="btn-secondary" onClick={onImportGuide} disabled={isPlanning}>
            Import a guide
          </button>
          <button type="button" className="btn-secondary" onClick={onAddPlace} disabled={isPlanning}>
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M8 3v10M3 8h10" />
            </svg>
            Add a place
          </button>
        </div>
      </header>

      <div className="plan-notes">
        {parserNote && (
          <p className={meta.nlu_source === 'mock_fallback' ? 'note note-warn' : 'note'}>
            {parserNote}
          </p>
        )}
        {!isRoutedTravel(meta) && (
          <p className="note">Travel times are estimated from distance, not routed.</p>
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
            lookup={lookup}
            dayStart={preferences.day_start_minute}
            dayEnd={preferences.day_end_minute}
            isFocused={focusedDay === day.day_index}
            isBusy={isPlanning}
            onFocus={onFocusDay}
            onHoverStop={onHoverStop}
            onRearrange={onRearrange}
            onRelease={onRelease}
            onRemove={onRemove}
            onRemoveRoute={onRemoveRoute}
            tips={tips}
          />
        ))}
      </div>

      <p className="plan-foot">
        Drag a stop or use the arrows to place it yourself; the rest of the day is re-planned
        around it. Grey dots on the map are other places: click one to add it.
      </p>
    </div>
  );
}
