import type {
  ItineraryResponse,
  PhotoResponse,
  PlanRequest,
  PlacesResponse,
} from '../types/itinerary';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';

/** An error carrying a message worth showing the user. */
export class ItineraryError extends Error {}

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
    // 422 and 502 carry an explanation worth showing as it is.
    const detail = await response
      .json()
      .then((body) => body?.detail)
      .catch(() => null);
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
