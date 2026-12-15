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
  budget_tier: Budget;
  day_start_minute: number;
  day_end_minute: number;
}

export type Budget = 'free' | 'low' | 'medium' | 'high';
export type TravelMode = 'walking' | 'driving' | 'cycling';

export interface Stop {
  /** Who in the group this stop is for; empty when travelling alone. */
  for_travellers?: string[];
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
  /** Google's id for the place, when known: its photo is fetched through it. */
  google_place_id?: string | null;
  /** The stay the planner would give; avg_stay_minutes is the traveller's own when stay_set. */
  default_stay_minutes?: number | null;
  stay_set?: boolean;
  /** Held at the time the traveller booked. */
  booked?: boolean;
  /** This stop is the day's lunch or dinner. */
  meal?: 'lunch' | 'dinner' | null;
}

/** One day as the traveller rearranged it, sent back with the next request. */
export interface DayEdit {
  day_index: number;
  order: string[];
  pinned: string[];
}

/** Corrections to what the parser understood; unset fields keep the parse. */
export interface PreferenceOverrides {
  daily_intensity_cap?: number;
  budget_tier?: Budget;
  day_start_minute?: number;
  day_end_minute?: number;
  tag_weights?: Record<string, number>;
}

/** Everything one solve is asked for. */
export interface PlanRequest {
  start_date?: string | null;
  rainy_days?: number[];
  text: string;
  days: number;
  city: string;
  travel_mode: TravelMode;
  overrides: PreferenceOverrides;
  day_edits: DayEdit[];
  removed: string[];
  added: string[];
  /** Places found by searching, which the city's own list does not have. */
  extra_places: PlaceSummary[];
  /** One-day routes chosen as whole days of the trip, by id. */
  route_days: string[];
  /** How long to stay at a stop, in minutes, by poi id. */
  stay_minutes: Record<string, number>;
  bookings: Booking[];
  /** Stops put on a given day at no set time (set by the trip assistant). */
  day_assignments?: DayAssignment[];
  /** The people travelling with the planner. */
  companions?: Companion[];
  day_hours: DayHours[];
  hotel: Hotel | null;
  meals: Meals | null;
}

/** A stop held on a day at a set arrival time (minutes from midnight). */
export interface Booking {
  poi_id: string;
  day_index: number;
  minute: number;
}

/** A stop kept on a given day; the planner picks the time. */
export interface DayAssignment {
  poi_id: string;
  day_index: number;
}

/** One day's own start and end, in minutes from midnight. */
export interface DayHours {
  day_index: number;
  start_minute: number;
  end_minute: number;
}

/** Where the traveller stays: each day starts and ends there. */
export interface Hotel {
  name: string;
  lat: number;
  lng: number;
  google_place_id?: string | null;
}

/** Meal times in minutes from midnight; null means no meal planned. */
export interface Meals {
  lunch_minute: number | null;
  dinner_minute: number | null;
}

/** The traveller's own say over the days, kept across re-plans. */
export interface PlanControls {
  stays: Record<string, number>;
  bookings: Booking[];
  dayHours: DayHours[];
  hotel: Hotel | null;
  meals: Meals;
}

export const DEFAULT_CONTROLS: PlanControls = {
  stays: {},
  bookings: [],
  dayHours: [],
  hotel: null,
  meals: { lunch_minute: 12 * 60 + 30, dinner_minute: null },
};

export function controlsRequest(controls: PlanControls) {
  return {
    stay_minutes: controls.stays,
    bookings: controls.bookings,
    day_hours: controls.dayHours,
    hotel: controls.hotel,
    meals: controls.meals,
  };
}

/** Quick look, normal and take-my-time stays around the planner's own. */
export function stayPresets(normal: number): { label: string; minutes: number }[] {
  const round = (m: number) => Math.max(15, Math.round(m / 15) * 15);
  return [
    { label: 'Quick look', minutes: round(normal * 0.5) },
    { label: 'Normal', minutes: normal },
    { label: 'Take my time', minutes: round(normal * 1.5) },
  ];
}

export interface SkippedStop {
  poi_id: string;
  name: string;
  opening_hours: string;
  reason: string;
}

/** A pin the planner had to let go because it conflicted with the others. */
export interface ReleasedPin {
  poi_id: string;
  name: string;
  reason: string;
}

export type LegMode = 'walk' | 'transit' | 'drive' | 'cycle';

export interface Leg {
  from_poi_id: string;
  to_poi_id: string;
  mode: LegMode;
  minutes: number;
  km: number;
  /** How to make this hop, when a route says ("Enoden from Kamakura to Hase"). */
  note?: string | null;
  /** A walk's line along the streets, [lng, lat] pairs; absent for transit. */
  path?: number[][] | null;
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
  legs: Leg[];
  route_geojson: RouteGeometry | null;
  total_distance_km: number;
  total_travel_minutes: number;
  total_stay_minutes: number;
  starts_at: string | null;
  ends_at: string | null;
  /** Set when the day is a one-day route the traveller chose. */
  route_id?: string | null;
  route_kind?: RouteKind | null;
  route_title?: string | null;
  /** The day's own hours, "HH:MM". */
  hours_start?: string | null;
  hours_end?: string | null;
  /** Minutes the last stop ends past hours_end, after a longer stay. */
  late_by_minutes?: number;
  /** From the hotel to the first stop and back from the last ("hotel" as id). */
  hotel_legs?: Leg[];
  /** Things to know about the day, such as no restaurant near it for lunch. */
  notes?: string[];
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
  travel_profile: TravelMode;
  nlu_source: 'llm_gateway' | 'claude' | 'mock' | 'mock_fallback' | 'none';
  poi_source: 'local_dataset' | 'google_places' | 'provided';
  poi_city: string;
}

export interface ItineraryResponse {
  preferences: Preferences;
  day_plans: DayPlan[];
  meta: ItineraryMeta;
  /** One row per traveller when there are companions. */
  travellers?: TravellerTally[];
  /** What the group's preferences decided: pace, must-see conflicts. */
  group_notes?: string[];
}

/** Someone travelling with the planner, with their own say over the trip. */
export interface Companion {
  name: string;
  interests: string[];
  /** Their pace in stops per day; the group goes at its slowest. */
  stops_per_day: number | null;
  must_visit: string[];
  avoid: string[];
  /** The most walking they manage at one place; longer walks are left out unless named. */
  walking?: 'low' | 'medium' | null;
}

export interface TravellerTally {
  name: string;
  is_you: boolean;
  stops_for_them: number;
  must_visit_total: number;
  must_visit_placed: number;
  missing: string[];
}

const TRAVELLER_COLORS = ['#7a4fb5', '#c0497a', '#1f7f8c', '#a8661a', '#3f7a4c', '#4f5fb0', '#9a3d3d', '#5a6b2a'];

/** A traveller's own colour, the same for their name everywhere. */
export function travellerColor(name: string): string {
  if (name === 'You') return '#17202a';
  let hash = 0;
  for (const ch of name.toLowerCase()) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return TRAVELLER_COLORS[hash % TRAVELLER_COLORS.length];
}

export interface PlaceSummary {
  poi_id: string;
  name: string;
  lat: number;
  lng: number;
  category: string;
  district: string;
  opening_hours: string;
  hours_estimated: boolean;
  price_tier: string;
  tags: string[];
  /** Google's id for the place; photos are fetched through it. */
  google_place_id?: string | null;
  /** Google's rating and how many reviews it rests on (live places only). */
  rating?: number | null;
  rating_count?: number | null;
  avg_stay_minutes?: number;
}

/** One part of a hop: a walk, or a ride on one line. */
export interface TransitStep {
  kind: 'walk' | 'transit';
  minutes: number;
  meters: number;
  line_name: string | null;
  line_short: string | null;
  line_color: string | null;
  line_text_color: string | null;
  vehicle_type: string | null;
  vehicle_name: string | null;
  from_stop: string | null;
  to_stop: string | null;
  stop_count: number | null;
  headsign: string | null;
  depart_text: string | null;
  arrive_text: string | null;
}

export interface TransitRoute {
  minutes: number;
  steps: TransitStep[];
}

/** One photo of a place, with the credit Google requires shown beside it. */
export interface PhotoResponse {
  photo_uri: string;
  author_name: string | null;
  author_uri: string | null;
  maps_uri: string | null;
}

export interface PlacesResponse {
  city: string;
  source: string;
  places: PlaceSummary[];
}

/* ---- presentation helpers ---------------------------------------------- */

/** One colour per day, shared by the map and the day sections. Kept apart
 *  from the accent so a route never reads as a button. */
export const DAY_COLORS = [
  '#128C7E',
  '#4C5BD4',
  '#D98C12',
  '#9B4DCA',
  '#1A8FD6',
  '#6E8B22',
  '#C2457A',
] as const;

export function dayColor(dayIndex: number): string {
  return DAY_COLORS[(dayIndex - 1) % DAY_COLORS.length];
}

export function isRoutedTravel(meta: ItineraryMeta): boolean {
  return meta.travel_source === 'mapbox_matrix';
}

export const TRAVEL_MODES: { value: TravelMode; label: string; detail: string }[] = [
  { value: 'walking', label: 'Walk + transit', detail: 'Walks short hops, takes transit when faster' },
  { value: 'driving', label: 'Drive', detail: 'Self-drive between every stop' },
  { value: 'cycling', label: 'Cycle', detail: 'Bike between every stop' },
];

export const LEG_LABELS: Record<LegMode, string> = {
  walk: 'Walk',
  transit: 'Transit',
  drive: 'Drive',
  cycle: 'Cycle',
};

/** How full a day is, as the traveller thinks of it. `cap` is stops per day. */
export const PACES: { value: Pace; label: string; cap: number }[] = [
  { value: 'chill', label: 'Chill', cap: 3 },
  { value: 'balanced', label: 'Balanced', cap: 4 },
  { value: 'busy', label: 'Busy', cap: 6 },
];

export type Pace = 'chill' | 'balanced' | 'busy';

/** Everything the traveller sets through the filter row. */
export interface Choices {
  cap: number;
  budget: Budget;
  interests: string[];
  dayStart: number;
  dayEnd: number;
}

export const DEFAULT_CHOICES: Choices = {
  cap: 4,
  budget: 'medium',
  interests: [],
  dayStart: 9 * 60,
  dayEnd: 19 * 60,
};

export function toOverrides(choices: Choices): PreferenceOverrides {
  return {
    daily_intensity_cap: choices.cap,
    budget_tier: choices.budget,
    day_start_minute: choices.dayStart,
    day_end_minute: choices.dayEnd,
    tag_weights: Object.fromEntries(choices.interests.map((tag) => [tag, 2])),
  };
}

export const BUDGETS: { value: Budget; label: string }[] = [
  { value: 'free', label: 'Free only' },
  { value: 'low', label: 'Budget' },
  { value: 'medium', label: 'Mid-range' },
  { value: 'high', label: 'Splurge' },
];

/** The interests the planner scores against (backend KNOWN_TAGS), with names people use. */
export type InterestGroup = 'Culture' | 'Food & drink' | 'Outdoors' | 'Style';

export const INTEREST_GROUPS: InterestGroup[] = ['Culture', 'Food & drink', 'Outdoors', 'Style'];

/**
 * Interests the traveller can pick. A place matches one when it carries the
 * tag or is of that category; the filter row hides any the current city has
 * no places for.
 */
export const INTERESTS: { tag: string; label: string; group: InterestGroup }[] = [
  { tag: 'shrine_temple', label: 'Temples & shrines', group: 'Culture' },
  { tag: 'historic', label: 'History', group: 'Culture' },
  { tag: 'museum', label: 'Museums', group: 'Culture' },
  { tag: 'art', label: 'Art', group: 'Culture' },
  { tag: 'performing-arts', label: 'Live shows', group: 'Culture' },
  { tag: 'otaku-culture', label: 'Anime & manga', group: 'Culture' },
  { tag: 'traditional', label: 'Traditional', group: 'Culture' },
  { tag: 'contemporary', label: 'Contemporary', group: 'Culture' },
  { tag: 'food', label: 'Food', group: 'Food & drink' },
  { tag: 'cafe', label: 'Cafés', group: 'Food & drink' },
  { tag: 'dessert', label: 'Desserts & bakeries', group: 'Food & drink' },
  { tag: 'market', label: 'Markets', group: 'Food & drink' },
  { tag: 'nightlife', label: 'Nightlife', group: 'Food & drink' },
  { tag: 'park', label: 'Parks', group: 'Outdoors' },
  { tag: 'nature', label: 'Nature', group: 'Outdoors' },
  { tag: 'view', label: 'Views', group: 'Outdoors' },
  { tag: 'waterfront', label: 'Waterfront & beaches', group: 'Outdoors' },
  { tag: 'family-friendly', label: 'Family-friendly', group: 'Outdoors' },
  { tag: 'iconic', label: 'Icons', group: 'Style' },
  { tag: 'hidden-gem', label: 'Hidden gems', group: 'Style' },
  { tag: 'photo-spot', label: 'Photo spots', group: 'Style' },
  { tag: 'shopping', label: 'Shopping', group: 'Style' },
  { tag: 'upscale', label: 'Upscale', group: 'Style' },
  { tag: 'quiet', label: 'Quiet spots', group: 'Style' },
  { tag: 'local-favorite', label: 'Local favourites', group: 'Style' },
];

/** What each interest means, where the label alone could mislead. */
export const INTEREST_HINTS: Record<string, string> = {
  iconic: 'More than 10,000 Google reviews',
  'hidden-gem': 'Rated 4.7+ by 50 to 2,000 people',
  upscale: 'Expensive on Google',
};

export function interestLabel(tag: string): string {
  return INTERESTS.find((i) => i.tag === tag)?.label ?? tag.replace(/[-_]/g, ' ');
}

export function clock(minute: number): string {
  const m = ((minute % 1440) + 1440) % 1440;
  const h = minute === 1440 ? 24 : Math.floor(m / 60);
  return `${String(h).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}

export function toMinutes(time: string): number {
  const [h, m] = time.split(':').map(Number);
  return h * 60 + m;
}

export function duration(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}

export function nluLabel(meta: ItineraryMeta): string | null {
  if (meta.nlu_source === 'mock_fallback') {
    return "The language model couldn't be reached, so keyword rules read your request";
  }
  if (meta.nlu_source === 'mock') return 'Keyword rules read your request (no API key set)';
  return null;
}

export type RouteKind = 'neighbourhood' | 'signature' | 'hike' | 'daytrip';

/** A ready-made day: a neighbourhood walk, a named walk or a hike. */
export interface DayRoute {
  id: string;
  kind: RouteKind;
  title: string;
  summary: string;
  distance_km: number;
  duration_text: string;
  /** How far a day trip's place is from the city. */
  from_city: string | null;
  difficulty: string | null;
  getting_there: string | null;
  alert: string | null;
  source_name: string | null;
  source_url: string | null;
  stop_notes: Record<string, string>;
  day: DayPlan;
}

export interface RoutesResponse {
  city: string;
  routes: DayRoute[];
}

export const ROUTE_KIND_LABELS: Record<RouteKind, string> = {
  neighbourhood: 'Neighbourhood walk',
  signature: 'Classic walk',
  hike: 'Hike',
  daytrip: 'Day trip',
};

/** A place a guide names, with what it says about it and the Google place it is. */
export interface GuideMatch {
  name: string;
  tip: string;
  place: PlaceSummary | null;
  reason: string | null;
  /** Google's place shares no name with the guide's: worth a check. */
  uncertain: boolean;
}

export interface GuideResponse {
  city: string;
  guide_city: string;
  title: string | null;
  matches: GuideMatch[];
}

/** One line of the conversation with the trip assistant. */
export interface AgentTurn {
  role: 'user' | 'assistant';
  content: string;
}

/** A tool the assistant used, as one readable line. */
export interface AgentStep {
  tool: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  summary: string;
}

export interface AgentResponse {
  sources?: {title:string; source:string; checked:string}[];
  reply: string;
  /** The plan request after the assistant's changes; the app adopts it. */
  plan: PlanRequest;
  itinerary: ItineraryResponse | null;
  steps: AgentStep[];
  changed: boolean;
  /** A what-if: shown, applied only if the traveller chooses. */
  preview: boolean;
  /** Older responses without a server grant must be confirmed. */
  auto_apply?: boolean;
  /** What the change does to the days, line by line. */
  impact: string[];
  stop_reason: 'answered' | 'step_limit' | 'token_limit';
  rounds: number;
  model: string;
  gateway_request_ids: string[];
  /** This turn's trace, to look up in Grafana (Explore → Tempo → trace ID). */
  trace_id?: string | null;
  traceparent?: string | null;
  prompt_tokens: number;
  completion_tokens: number;
}

/** The filter row's choices as a plan request now holds them. */
export function choicesFromRequest(request: PlanRequest, current: Choices): Choices {
  const o = request.overrides ?? {};
  return {
    cap: o.daily_intensity_cap ?? current.cap,
    budget: o.budget_tier ?? current.budget,
    dayStart: o.day_start_minute ?? current.dayStart,
    dayEnd: o.day_end_minute ?? current.dayEnd,
    interests: o.tag_weights ? Object.keys(o.tag_weights) : current.interests,
  };
}

/** The day controls as a plan request now holds them. */
export function controlsFromRequest(request: PlanRequest, current: PlanControls): PlanControls {
  return {
    stays: request.stay_minutes ?? {},
    bookings: request.bookings ?? [],
    dayHours: request.day_hours ?? [],
    hotel: request.hotel ?? null,
    meals: request.meals ?? current.meals,
  };
}

// ---------------------------------------------------------------- shared trips

export interface TripCreated {
  trip_id: string;
  edit_key: string;
  view_key: string;
  version: number;
}

export interface TripChange {
  version: number;
  author: string;
  changes: string[];
}

export interface TripState {
  trip_id: string;
  version: number;
  role: 'edit' | 'view';
  /** The view-only key, sent to editors so they can share it. */
  view_key: string | null;
  plan: PlanRequest;
  changes: TripChange[];
}

export interface TripSaved {
  version: number;
  plan: PlanRequest;
  merged: boolean;
  theirs: TripChange[];
  conflicts: string[];
}

export interface PlanMerged {
  plan: PlanRequest;
  conflicts: string[];
}
