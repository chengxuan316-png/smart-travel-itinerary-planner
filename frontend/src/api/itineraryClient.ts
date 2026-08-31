import type { DayEdit, ItineraryResponse } from '../types/itinerary';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';

/** An error carrying a message worth showing the user. */
export class ItineraryError extends Error {}

export async function fetchItinerary(
  text: string,
  days: number,
  dayEdits: DayEdit[] = [],
  signal?: AbortSignal,
): Promise<ItineraryResponse> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/itinerary`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, days, day_edits: dayEdits }),
      signal,
    });
  } catch (error) {
    if ((error as Error).name === 'AbortError') throw error;
    throw new ItineraryError(
      `Can't reach the planner at ${API_BASE_URL}. Start the backend with ` +
        '`uvicorn app.main:app --reload` in the backend directory.',
    );
  }

  if (!response.ok) {
    // 422 from an unsatisfiable request carries a useful explanation.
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

  return (await response.json()) as ItineraryResponse;
}
