import type {
  PlanMerged,
  TripCreated,
  TripSaved,
  TripState,
  AgentResponse,
  AgentTurn,
  ItineraryResponse,
  PhotoResponse,
  PlanRequest,
  PlacesResponse,
  GuideResponse,
  RoutesResponse,
  TransitRoute,
} from '../types/itinerary';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';

/** An error carrying a message worth showing the user. */
export class ItineraryError extends Error {
  /** Seconds until trying again would work, when the server says (a 429 from a busy model key). */
  retryAfter: number | null;

  constructor(message: string, retryAfter: number | null = null) {
    super(message);
    this.retryAfter = retryAfter;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init);
  } catch (error) {
    if ((error as Error).name === 'AbortError') throw error;
    throw new ItineraryError(
      `Can't reach the planner at ${API_BASE_URL}. Start the backend with ` +
        '`uvicorn app.main:app --reload` in the backend folder.',
    );
  }

  if (!response.ok) {
    // 422 and 502 carry an explanation worth showing as it is. A 429 also says
    // how long to wait, in the body: this page cannot read the Retry-After
    // header across origins.
    const detail = await response
      .json()
      .then((body) => body?.detail)
      .catch(() => null);
    if (detail && typeof detail === 'object' && typeof detail.message === 'string') {
      const wait = typeof detail.retry_after === 'number' ? detail.retry_after : null;
      throw new ItineraryError(detail.message, wait);
    }
    throw new ItineraryError(
      typeof detail === 'string'
        ? detail
        : `The planner returned ${response.status}. Try a different request.`,
    );
  }

  return (await response.json()) as T;
}

export function fetchItinerary(
  request: PlanRequest,
  signal?: AbortSignal,
): Promise<ItineraryResponse> {
  return call<ItineraryResponse>('/api/itinerary', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    signal,
  });
}

export function fetchPlaces(city: string, signal?: AbortSignal): Promise<PlacesResponse> {
  return call<PlacesResponse>(`/api/places?city=${encodeURIComponent(city)}`, { signal });
}

/** A place's photo, or null when it has none (or photos are off). */
export async function fetchPhoto(placeId: string, width: number): Promise<PhotoResponse | null> {
  try {
    const response = await fetch(
      `${API_BASE_URL}/api/photos/${encodeURIComponent(placeId)}?w=${width}`,
    );
    return response.ok ? ((await response.json()) as PhotoResponse) : null;
  } catch {
    return null;
  }
}

/** A photo of a city for the home screen, or null without one. */
export async function fetchCityPhoto(city: string, width: number): Promise<PhotoResponse | null> {
  try {
    const response = await fetch(
      `${API_BASE_URL}/api/city-photo?city=${encodeURIComponent(city)}&w=${width}`,
    );
    return response.ok ? ((await response.json()) as PhotoResponse) : null;
  } catch {
    return null;
  }
}

/** Places in the city matching the traveller's own search. */
export function searchPlaces(city: string, query: string, signal?: AbortSignal): Promise<PlacesResponse> {
  return call<PlacesResponse>(
    `/api/places/search?city=${encodeURIComponent(city)}&q=${encodeURIComponent(query)}`,
    { signal },
  );
}

/** Step-by-step transit for one hop, leaving at a local "HH:MM". */
export function fetchTransit(
  from: { lat: number; lng: number },
  to: { lat: number; lng: number },
  at: string,
): Promise<TransitRoute> {
  const params = new URLSearchParams({
    from_lat: String(from.lat),
    from_lng: String(from.lng),
    to_lat: String(to.lat),
    to_lng: String(to.lng),
    at,
  });
  return call<TransitRoute>(`/api/transit?${params}`);
}

/** The city's one-day routes: classic walks and hikes, then neighbourhood walks. */
export function fetchRoutes(city: string, mode: string, signal?: AbortSignal): Promise<RoutesResponse> {
  return call<RoutesResponse>(
    `/api/routes?city=${encodeURIComponent(city)}&mode=${encodeURIComponent(mode)}`,
    { signal },
  );
}

/** The places a pasted guide (or its link) names, found in the trip's city. */
export function readGuide(city: string, source: { text?: string; url?: string }): Promise<GuideResponse> {
  return call<GuideResponse>('/api/guide', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ city, ...source }),
  });
}

/** One message to the trip assistant, with the trip as it stands and the recent turns. */
export function previewConditions(plan: PlanRequest, settings: {start_date: string | null; rainy_days: number[]}) {
  return call<AgentResponse>('/api/conditions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ plan, settings }),
  });
}

export function askAssistant(
  message: string,
  plan: PlanRequest,
  history: AgentTurn[],
  signal?: AbortSignal,
  preferences?: TravelDefaults,
): Promise<AgentResponse> {
  return call<AgentResponse>('/api/agent', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, plan, history: history.slice(-8), preferences }),
    signal,
  });
}

/**
 * A request that belongs to an assistant turn (the merge or save of its change)
 * sends the turn's `traceparent`, so it shows up in the same trace. The caller
 * decides which requests those are; nothing is remembered here.
 */
function traceHeader(traceparent?: string | null): Record<string, string> {
  return traceparent ? { traceparent } : {};
}

// ---------------------------------------------------------------- shared trips

export function createTrip(plan: PlanRequest, author: string): Promise<TripCreated> {
  return call<TripCreated>('/api/trips', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ plan, author }),
  });
}

/** The trip now, and the versions after `since` (0 for all of them). */
export function openTrip(tripId: string, key: string, since = 0): Promise<TripState> {
  return call<TripState>(`/api/trips/${encodeURIComponent(tripId)}?since=${since}`, {
    headers: { 'X-Trip-Key': key },
  });
}

export function saveTrip(
  tripId: string,
  key: string,
  plan: PlanRequest,
  baseVersion: number,
  author: string,
  traceparent?: string | null,
): Promise<TripSaved> {
  return call<TripSaved>(`/api/trips/${encodeURIComponent(tripId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', 'X-Trip-Key': key, ...traceHeader(traceparent) },
    body: JSON.stringify({ plan, base_version: baseVersion, author }),
  });
}

/** The server's three-way merge: `mine`, made on `base`, carried onto `theirs`. */
export function mergePlans(
  base: PlanRequest,
  mine: PlanRequest,
  theirs: PlanRequest,
  whose: 'your change' | "the assistant's change",
  traceparent?: string | null,
): Promise<PlanMerged> {
  return call<PlanMerged>('/api/plans/merge', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...traceHeader(traceparent) },
    body: JSON.stringify({ base, mine, theirs, whose }),
  });
}

export interface Costs {
  adults:number;
  food_daily?:number;
  transport_daily?:number;
  lodging_nightly?:number;
  limit_jpy?:number;
}
export interface TravelDefaults {pace:string; interest:string; diet:string; costs:Costs}
export const defaultsKey = 'trip.preferences.v1';
export function readDefaults(): TravelDefaults | undefined {
  try {
    const raw = JSON.parse(localStorage.getItem(defaultsKey) ?? 'null');
    if (raw && raw.costs && Number.isInteger(raw.costs.adults)) return raw;
  } catch { /* Storage may be disabled. */ }
  return undefined;
}
export interface Forecast {
  now:{time:string;temperature_2m:number;precipitation:number};
  days:{day:number;date:string;low:number|null;high:number|null;precip_max_pct:number|null}[];
}
export interface Quote {
  subtotal:number; difference:number|null;
  items:{label:string;unit_jpy:number;count:number}[];
  unpriced:string[];
  sources:{title:string;source:string}[];
}
function localPost<T>(path:string,body:unknown) {
  return call<T>(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
}
export const forecast = (start_date:string|null, days:number) =>
  localPost<Forecast>('/api/weather',{start_date,days});
export const quote = (trip:ItineraryResponse,start_date:string|null,costs:Costs) =>
  localPost<Quote>('/api/budget',{start_date,costs,days:trip.day_plans.map(d=>
    d.stops.map(({poi_id,name,price_tier,meal})=>({poi_id,name,price_tier,meal})))});
