import { useCallback, useState } from 'react';
import ItineraryPanel from './components/ItineraryPanel';
import MapView from './components/MapView';
import PreferenceInput from './components/PreferenceInput';
import { ItineraryError, fetchItinerary } from './api/itineraryClient';
import type { ItineraryResponse } from './types/itinerary';

export default function App() {
  const [itinerary, setItinerary] = useState<ItineraryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isPlanning, setIsPlanning] = useState(false);
  const [hoveredStopId, setHoveredStopId] = useState<string | null>(null);

  const handlePlan = useCallback(async (text: string, days: number) => {
    setIsPlanning(true);
    setError(null);
    try {
      setItinerary(await fetchItinerary(text, days));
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

  const handleHoverStop = useCallback((poiId: string | null) => {
    setHoveredStopId(poiId);
  }, []);

  return (
    <div className="layout">
      <aside className="sidebar">
        <header className="masthead">
          <h1>Itinerary Planner</h1>
          <p>
            Days are grouped by geography, then each day&rsquo;s stops are ordered
            by a route solver — not written by a language model.
          </p>
        </header>

        <PreferenceInput onPlan={handlePlan} isPlanning={isPlanning} />

        <ItineraryPanel
          itinerary={itinerary}
          error={error}
          isPlanning={isPlanning}
          onHoverStop={handleHoverStop}
        />
      </aside>

      <main className="map-area">
        <MapView itinerary={itinerary} hoveredStopId={hoveredStopId} />
      </main>
    </div>
  );
}
