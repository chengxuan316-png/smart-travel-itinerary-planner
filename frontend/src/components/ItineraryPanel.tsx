import { useMemo } from 'react';
import type { ReactNode } from 'react';
import type { Companion, DayHours, ItineraryResponse, PlaceSummary, PlanControls } from '../types/itinerary';
import { TRAVEL_MODES, isRoutedTravel, nluLabel } from '../types/itinerary';
import { downloadItinerary } from '../data/downloadItinerary';
import DayCard from './DayCard';
import PlanSettings from './PlanSettings';
import CompanionsPanel from './CompanionsPanel';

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
  /** Stays, bookings, day hours, hotel and meals: the traveller's say over the days. */
  controls: PlanControls;
  onControls: (change: (current: PlanControls) => PlanControls) => void;
  city: string;
  /** The trip assistant, shown under the plan's title. */
  assistant?: ReactNode;
  /** Sharing the trip, shown first under the title. */
  share?: ReactNode;
  companions: Companion[];
  onCompanions: (next: Companion[]) => void;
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
  controls,
  onControls,
  city,
  assistant,
  share,
  companions,
  onCompanions,
}: Props) {
  const setStay = (poiId: string, minutes: number | null) =>
    onControls((c) => {
      const { [poiId]: _old, ...stays } = c.stays;
      return { ...c, stays: minutes === null ? stays : { ...stays, [poiId]: minutes } };
    });
  const book = (dayIndex: number, poiId: string, minute: number | null) =>
    onControls((c) => ({
      ...c,
      bookings: [
        ...c.bookings.filter((b) => b.poi_id !== poiId),
        ...(minute === null ? [] : [{ poi_id: poiId, day_index: dayIndex, minute }]),
      ],
    }));
  const setHours = (dayIndex: number, hours: DayHours | null) =>
    onControls((c) => ({
      ...c,
      dayHours: [...c.dayHours.filter((h) => h.day_index !== dayIndex), ...(hours ? [hours] : [])],
    }));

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
        <h1 className="plan-city">Your {dayPlans.length}-day plan</h1>
        <div className="plan-head-row">
          <p className="plan-facts">
            <span>{meta.num_scheduled_pois} stops</span>
            <span>{mode.label}</span>
          </p>
          <div className="plan-head-actions">
            <button type="button" className="btn-small" onClick={() => downloadItinerary(itinerary)} disabled={isPlanning}>
              Download itinerary
            </button>
            <button type="button" className="btn-small" onClick={onAddPlace} disabled={isPlanning}>
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path d="M8 3v10M3 8h10" />
              </svg>
              Add a place
            </button>
            <button type="button" className="btn-small" onClick={onImportGuide} disabled={isPlanning}>
              Import a guide
            </button>
          </div>
        </div>
      </header>

      {share}

      {assistant}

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

      <CompanionsPanel
        companions={companions}
        tallies={itinerary.travellers ?? []}
        notes={itinerary.group_notes ?? []}
        places={places}
        isBusy={isPlanning}
        onChange={onCompanions}
      />

      <PlanSettings
        city={city}
        hotel={controls.hotel}
        meals={controls.meals}
        isBusy={isPlanning}
        onHotel={(hotel) => onControls((c) => ({ ...c, hotel }))}
        onMeals={(meals) => onControls((c) => ({ ...c, meals }))}
      />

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
            onSetStay={setStay}
            onBook={book}
            onSetHours={setHours}
            hasOwnHours={controls.dayHours.some((h) => h.day_index === day.day_index)}
            hotelName={controls.hotel?.name ?? null}
          />
        ))}
      </div>

      <p className="plan-foot">
        Drag a stop or use the arrows to place it yourself; the rest of the day is re-planned
        around it. Click a stop's stay to change how long you spend there or book a time, and a
        day's hours to start late or finish early. To add a place from the map, turn on Show other
        places there and click one.
      </p>
    </div>
  );
}
