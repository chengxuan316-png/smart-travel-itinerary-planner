import type { PlaceSummary } from '../types/itinerary';

/** Categories that count as sights: what a first visit is built around. */
const SIGHTS = new Set([
  'landmark',
  'viewpoint',
  'shrine_temple',
  'museum',
  'park',
  'attraction',
  'market',
  'waterfront',
]);

/** How many must-sees to show before the traveller picks interests. */
export const MUST_SEE_COUNT = 12;

/**
 * Bayesian average: a rating pulled toward a typical one in proportion to
 * how few reviews it rests on, so a 5.0 from 3 reviews does not outrank a
 * 4.7 from 20,000. `prior` reviews' worth of a `typical` rating.
 */
export function weightedRating(place: PlaceSummary, typical = 4.3, prior = 100): number {
  const rating = place.rating ?? 0;
  const count = place.rating_count ?? 0;
  if (!rating || !count) return 0;
  return (count * rating + prior * typical) / (count + prior);
}

export function matchCount(place: PlaceSummary, interests: string[]): number {
  return interests.filter((tag) => place.tags.includes(tag) || place.category === tag).length;
}

/** The city's must-see sights, most reviewed first (iconic tags without data). */
export function mustSees(places: PlaceSummary[]): PlaceSummary[] {
  return places
    .filter((p) => SIGHTS.has(p.category))
    .sort(
      (a, b) =>
        (b.rating_count ?? 0) - (a.rating_count ?? 0) ||
        Number(b.tags.includes('iconic')) - Number(a.tags.includes('iconic')) ||
        a.name.localeCompare(b.name),
    )
    .slice(0, MUST_SEE_COUNT);
}

/** Places matching any chosen interest, best rated first. */
export function byInterests(places: PlaceSummary[], interests: string[]): PlaceSummary[] {
  return places
    .filter((p) => matchCount(p, interests) > 0)
    .sort(
      (a, b) =>
        weightedRating(b) - weightedRating(a) ||
        (b.rating_count ?? 0) - (a.rating_count ?? 0) ||
        a.name.localeCompare(b.name),
    );
}

/**
 * What explore shows, in order: the traveller's own and saved places, then
 * must-sees (no interests yet) or interest matches by rating.
 */
export function shownPlaces(
  places: PlaceSummary[],
  own: PlaceSummary[],
  hearted: Set<string>,
  interests: string[],
): PlaceSummary[] {
  const pool = [...own, ...places];
  const pinned = pool.filter((p) => hearted.has(p.poi_id) || own.includes(p));
  const main = interests.length ? byInterests(places, interests) : mustSees(places);
  const seen = new Set<string>();
  const shown: PlaceSummary[] = [];
  for (const place of [...pinned, ...main]) {
    if (seen.has(place.poi_id)) continue;
    seen.add(place.poi_id);
    shown.push(place);
  }
  return shown;
}

/** How many places in the city match each interest, for the filter row. */
export function interestCounts(places: PlaceSummary[], tags: string[]): Record<string, number> {
  return Object.fromEntries(tags.map((tag) => [tag, places.filter((p) => matchCount(p, [tag]) > 0).length]));
}
