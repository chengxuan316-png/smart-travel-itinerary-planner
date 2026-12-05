import { useCallback, useRef, useState } from 'react';
import ItineraryPanel from './components/ItineraryPanel';
import MapView from './components/MapView';
import PreferenceInput from './components/PreferenceInput';
import { ItineraryError, fetchItinerary } from './api/itineraryClient';
import type { DayEdit, ItineraryResponse } from './types/itinerary';

interface PlanRequest {
  text: string;
  days: number;
}

/** Merge a rearranged day into the edits, keeping earlier pins on that day. */
function withEdit(
  edits: DayEdit[],
  dayIndex: number,
  order: string[],
  placed: string,
): DayEdit[] {
  const existing = edits.find((edit) => edit.day_index === dayIndex);
  const pinned = Array.from(new Set([...(existing?.pinned ?? []), placed]));
  const updated: DayEdit = { day_index: dayIndex, order, pinned };

  return existing
    ? edits.map((edit) => (edit.day_index === dayIndex ? updated : edit))
    : [...edits, updated];
}

function withoutPin(edits: DayEdit[], dayIndex: number, poiId: string): DayEdit[] {
  return edits
    .map((edit) =>
      edit.day_index === dayIndex
        ? { ...edit, pinned: edit.pinned.filter((id) => id !== poiId) }
        : edit,
    )
    .filter((edit) => edit.pinned.length > 0);
}

/** Stop sending pins the planner had to release, so the next solve does not
 *  run into the same conflict and the traveller is not stuck with it. */
function withoutReleased(edits: DayEdit[], response: ItineraryResponse): DayEdit[] {
  return response.day_plans.reduce(
    (pruned, day) =>
      day.released_pins.reduce(
        (acc, pin) => withoutPin(acc, day.day_index, pin.poi_id),
        pruned,
      ),
    edits,
  );
}

export default function App() {
  const [itinerary, setItinerary] = useState<ItineraryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isPlanning, setIsPlanning] = useState(false);
  const [hoveredStopId, setHoveredStopId] = useState<string | null>(null);
  const [dayEdits, setDayEdits] = useState<DayEdit[]>([]);

  // The request the current itinerary came from, so a rearrangement can be
  // re-solved without making the traveller submit again.
  const request = useRef<PlanRequest | null>(null);

  const solve = useCallback(async (plan: PlanRequest, edits: DayEdit[]) => {
    setIsPlanning(true);
    setError(null);
    try {
      const response = await fetchItinerary(plan.text, plan.days, edits);
      setItinerary(response);
      if (response.day_plans.some((day) => day.released_pins.length > 0)) {
        setDayEdits(withoutReleased(edits, response));
      }
    } catch (caught) {
      setItinerary(null);
      setError(
        caught instanceof ItineraryError
          ? caught.message
          : 'Something went wrong while planning. Try again.',
      );
    } finally {
      setIsPlanning(false);
    }
  }, []);

  const handlePlan = useCallback(
    (text: string, days: number) => {
      // A new request rebuilds the days from scratch, so edits made against
      // the old grouping no longer describe anything.
      request.current = { text, days };
      setDayEdits([]);
      void solve({ text, days }, []);
    },
    [solve],
  );

  const handleRearrange = useCallback(
    (dayIndex: number, order: string[], placed: string) => {
      if (!request.current) return;
      const edits = withEdit(dayEdits, dayIndex, order, placed);
      setDayEdits(edits);
      void solve(request.current, edits);
    },
    [dayEdits, solve],
  );

  const handleRelease = useCallback(
    (dayIndex: number, poiId: string) => {
      if (!request.current) return;
      const edits = withoutPin(dayEdits, dayIndex, poiId);
      setDayEdits(edits);
      void solve(request.current, edits);
    },
    [dayEdits, solve],
  );

  const handleHoverStop = useCallback((poiId: string | null) => {
    setHoveredStopId(poiId);
  }, []);

  return (
    <div className="layout">
      <aside className="sidebar">
        <header className="masthead">
          <h1>Itinerary Planner</h1>
          <p>
            Days are grouped by geography and scheduled against opening hours by a
            route solver. Drag a stop to place it yourself — the rest of the day
            is re-solved around it.
          </p>
        </header>

        <PreferenceInput onPlan={handlePlan} isPlanning={isPlanning} />

        <ItineraryPanel
          itinerary={itinerary}
          error={error}
          isPlanning={isPlanning}
          onHoverStop={handleHoverStop}
          onRearrange={handleRearrange}
          onRelease={handleRelease}
        />
      </aside>

      <main className="map-area">
        <MapView itinerary={itinerary} hoveredStopId={hoveredStopId} />
      </main>
    </div>
  );
}
