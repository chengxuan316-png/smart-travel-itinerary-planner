import type { ItineraryResponse, PlaceSummary } from '../types/itinerary';

export interface Prompts {
  chips: string[];
  placeholder: string;
}

const MEALS = new Set(['restaurant', 'cafe', 'food', 'dessert']);

/**
 * Example requests built from this trip, in whatever city it is: a real
 * must-see that is not planned yet, a real stop to book, the trip's own day
 * count. Examples that name places the city does not have teach nothing.
 */
export function assistantPrompts(itinerary: ItineraryResponse, places: PlaceSummary[]): Prompts {
  const days = itinerary.day_plans.filter((day) => !day.route_id);
  const planned = new Set(itinerary.day_plans.flatMap((day) => day.stops.map((stop) => stop.poi_id)));
  const target = Math.min(2, Math.max(1, days.length));

  const unplanned = places
    .filter((p) => !planned.has(p.poi_id) && !MEALS.has(p.category))
    .sort((a, b) => (b.rating_count ?? 0) - (a.rating_count ?? 0))[0];
  const lastDay = days[days.length - 1];
  const toBook = lastDay?.stops.find((stop) => !stop.meal);

  const chips = [days.length > 1 ? 'Make day 1 lighter' : 'Make the day lighter'];
  if (unplanned) chips.push(`Put ${unplanned.name} on day ${target}`);
  if (toBook && lastDay) {
    const hour = Math.min(17, Number(toBook.arrival_time.slice(0, 2)) + 1);
    chips.push(`We have tickets for ${toBook.name} at ${String(hour).padStart(2, '0')}:00 on day ${lastDay.day_index}`);
  }
  chips.push('Start every day at 10:00');

  return {
    chips,
    placeholder: unplanned
      ? `e.g. day ${target}: add ${unplanned.name}, finish by 18:00 (any language)`
      : 'e.g. make day 1 lighter, start at 10:00 (any language)',
  };
}
