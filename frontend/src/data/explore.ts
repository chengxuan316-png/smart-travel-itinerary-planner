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

/** The carousels under the must-sees, in the order they are tried. */
const ROWS: { tag: string; title: string; only?: (p: PlaceSummary) => boolean }[] = [
  // Meals, not coffee: cafés have their own row.
  { tag: 'food', title: 'Where to eat', only: (p) => p.category === 'restaurant' || p.category === 'market' },
  { tag: 'hidden-gem', title: 'Hidden gems' },
  { tag: 'performing-arts', title: 'Live shows' },
  { tag: 'waterfront', title: 'By the water' },
  { tag: 'cafe', title: 'Coffee and cafés' },
  { tag: 'dessert', title: 'Something sweet' },
  { tag: 'art', title: 'Art' },
  { tag: 'nightlife', title: 'After dark' },
  { tag: 'family-friendly', title: 'With kids' },
];

const ROW_LENGTH = 10;
const ROW_MIN = 4;
const MAX_ROWS = 5;

export interface ExploreRow {
  tag: string;
  title: string;
  places: PlaceSummary[];
  total: number;
}

/**
 * Up to five carousels of the best-rated places for an interest, skipping
 * places already shown above and interests the city has too little of. A
 * place appears in one row only, so the rows do not repeat each other.
 */
export function exploreRows(
  places: PlaceSummary[],
  shownAbove: PlaceSummary[],
  city = '',
): ExploreRow[] {
  const used = new Set(shownAbove.map((p) => p.poi_id));
  const rows: ExploreRow[] = [];
  for (const { tag, title, only } of ROWS) {
    if (rows.length === MAX_ROWS) break;
    const matches = byInterests(places, [tag]).filter((p) => !only || only(p));
    const chains = new Set<string>();
    const fresh: PlaceSummary[] = [];
    for (const place of matches) {
      if (fresh.length === ROW_LENGTH) break;
      if (used.has(place.poi_id)) continue;
      // One branch of a chain per row: skip a name carrying an earlier one's key.
      const words = place.name.toLowerCase().split(/[\s,.'’&()~-]+/);
      if (words.some((w) => chains.has(w))) continue;
      const chain = chainKey(place.name, city);
      if (chain) chains.add(chain);
      fresh.push(place);
    }
    if (fresh.length < ROW_MIN) continue;
    fresh.forEach((p) => used.add(p.poi_id));
    // "See all" picks the interest itself, so count every match, not just this row's kind.
    rows.push({ tag, title, places: fresh, total: byInterests(places, [tag]).length });
  }
  return rows;
}

const FILLER = new Set(['the', 'le', 'la', 'les', 'el', 'il', 'cafe', 'café', 'restaurant', 'bar', 'musée', 'museum']);

/**
 * The word a chain's branches share ("Maidreamin" in "Maidreamin Shibuya
 * Store"): the first word that is not an article, a generic noun or the
 * city's own name. Null for a name with no such word.
 */
export function chainKey(name: string, city: string): string | null {
  const skip = new Set([...FILLER, ...city.toLowerCase().split(/\s+/)]);
  const word = name
    .toLowerCase()
    .split(/[\s,.'’&-]+/)
    .find((w) => w.length >= 3 && !skip.has(w));
  return word ?? null;
}

/**
 * What the map shows. With no interests picked: every place in the city, so
 * the map reads as the whole city; interests then narrow it to the matches.
 * Order is label priority: saved and must-sees first, then the most
 * reviewed. Places lower down give way to dots where pills would collide.
 */
export function mapPlaces(
  places: PlaceSummary[],
  own: PlaceSummary[],
  hearted: Set<string>,
  interests: string[],
): PlaceSummary[] {
  const first = shownPlaces(places, own, hearted, interests);
  if (interests.length) return first;
  const seen = new Set(first.map((p) => p.poi_id));
  const rest = places
    .filter((p) => !seen.has(p.poi_id))
    .sort((a, b) => (b.rating_count ?? 0) - (a.rating_count ?? 0));
  return [...first, ...rest];
}
