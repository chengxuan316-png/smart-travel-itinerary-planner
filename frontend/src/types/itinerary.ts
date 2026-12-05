/**
 * Mirrors backend/app/api/schemas.py. Keep the two in sync.
 */

export interface Preferences {
  city: string;
  days: number;
  daily_intensity_cap: number;
  tag_weights: Record<string, number>;
  must_visit: string[];
  exclude: string[];
  budget_tier: string;
}

export interface Stop {
  poi_id: string;
  name: string;
  lat: number;
  lng: number;
  district: string;
  category: string;
  tags: string[];
  opening_hours: string;
  avg_stay_minutes: number;
  price_tier: string;
  order_index: number;
  /** Clock times, "HH:MM", from scheduling against opening hours. */
  arrival_time: string;
  departure_time: string;
  /** True when the traveller placed this stop themselves. */
  pinned: boolean;
  /** True when opening_hours is an estimate (a market street with no single schedule). */
  hours_estimated: boolean;
}

/** One day as the traveller rearranged it, sent back with the next request. */
export interface DayEdit {
  day_index: number;
  order: string[];
  pinned: string[];
}

/** A candidate that could not be fitted into the day, and why. */
export interface SkippedStop {
  poi_id: string;
  name: string;
  opening_hours: string;
  reason: string;
}

/** A pin the planner had to let go because it conflicted with the others.
 *  The stop is then placed like any other: in `stops` unpinned, or `skipped`. */
export interface ReleasedPin {
  poi_id: string;
  name: string;
  reason: string;
}

/** GeoJSON LineString. Coordinates are [lng, lat] — the reverse of Stop. */
export interface RouteGeometry {
  type: 'LineString';
  coordinates: [number, number][];
}

export interface DayPlan {
  day_index: number;
  district_label: string;
  stops: Stop[];
  skipped: SkippedStop[];
  released_pins: ReleasedPin[];
  route_geojson: RouteGeometry | null;
  total_distance_km: number;
  total_travel_minutes: number;
  total_stay_minutes: number;
  starts_at: string | null;
  ends_at: string | null;
}

export interface ItineraryMeta {
  num_pois_in_dataset: number;
  num_candidate_pois: number;
  num_scheduled_pois: number;
  num_skipped_pois: number;
  clustering_method: string;
  tsp_method_per_day: Record<string, string>;
  /** "mapbox_matrix" when times are really routed, "haversine_estimate" otherwise. */
  travel_source: string;
  travel_profile: string;
  /** Which parser read the request. "mock_fallback" means a key is set but
   *  the Claude call failed, so the keyword rules stood in. */
  nlu_source: 'claude' | 'mock' | 'mock_fallback';
  /** Where the places came from: the curated dataset or Google Places. */
  poi_source: 'local_dataset' | 'google_places' | 'provided';
  /** The city those places cover. */
  poi_city: string;
}

export function poiLabel(meta: ItineraryMeta): string {
  return meta.poi_source === 'google_places'
    ? `Places in ${meta.poi_city} from Google Places · only those with opening hours`
    : `Places from the curated ${meta.poi_city} dataset`;
}

const NLU_LABELS: Record<ItineraryMeta['nlu_source'], string> = {
  claude: 'Request read by Claude',
  mock: 'Request read by keyword rules (no API key set)',
  mock_fallback: "Claude couldn't be reached, so keyword rules read the request",
};

export function nluLabel(meta: ItineraryMeta): string {
  return NLU_LABELS[meta.nlu_source] ?? NLU_LABELS.mock;
}

export function isRoutedTravel(meta: ItineraryMeta): boolean {
  return meta.travel_source === 'mapbox_matrix';
}

export interface ItineraryResponse {
  preferences: Preferences;
  day_plans: DayPlan[];
  meta: ItineraryMeta;
}

/** One colour per day, reused by the map and the itinerary cards so a
 *  route line and its card are unmistakably the same day. */
export const DAY_COLORS = [
  '#e05252',
  '#2f8f6b',
  '#3b6fd4',
  '#c9822b',
  '#8a5bc4',
  '#0f8ea8',
  '#b5406f',
] as const;

export function dayColor(dayIndex: number): string {
  return DAY_COLORS[(dayIndex - 1) % DAY_COLORS.length];
}
