import type { ItineraryResponse } from '../types/itinerary';
import { isRoutedTravel } from '../types/itinerary';
import DayCard from './DayCard';

interface Props {
  itinerary: ItineraryResponse | null;
  error: string | null;
  isPlanning: boolean;
  onHoverStop: (poiId: string | null) => void;
}

export default function ItineraryPanel({
  itinerary,
  error,
  isPlanning,
  onHoverStop,
}: Props) {
  if (error) {
    return <p className="panel-message panel-error">{error}</p>;
  }

  if (isPlanning) {
    return <p className="panel-message">Clustering days and solving routes…</p>;
  }

  if (!itinerary) {
    return (
      <p className="panel-message">
        Describe the trip you want and the planner will group nearby places into
        days, then solve the shortest route through each one.
      </p>
    );
  }

  const { meta, preferences, day_plans: dayPlans } = itinerary;

  return (
    <div className="itinerary">
      <p className="solve-summary">
        {meta.num_scheduled_pois} stops over {dayPlans.length} days · up to{' '}
        {preferences.daily_intensity_cap} a day · chosen from{' '}
        {meta.num_candidate_pois} candidates
        {meta.num_skipped_pois > 0
          ? ` · ${meta.num_skipped_pois} wouldn't fit the hours`
          : ''}
      </p>

      <p className={`travel-source ${isRoutedTravel(meta) ? 'routed' : 'estimated'}`}>
        {isRoutedTravel(meta)
          ? `Real ${meta.travel_profile} routes · long legs assumed by transit`
          : 'Estimated from straight-line distance'}
      </p>

      {dayPlans.map((day) => (
        <DayCard
          key={day.day_index}
          day={day}
          solver={meta.tsp_method_per_day[String(day.day_index)]}
          onHoverStop={onHoverStop}
        />
      ))}
    </div>
  );
}
