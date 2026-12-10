import { useEffect, useState } from 'react';
import { fetchPhoto } from '../api/itineraryClient';
import type { PhotoResponse } from '../types/itinerary';

/** One lookup per photo per session; the server never stores photos. A failed
 *  lookup is kept as null too, so a card does not retry on every render. */
const lookups = new Map<string, Promise<PhotoResponse | null>>();

/** A photo through the session cache, shared by cards, stops and the map. */
export function cachedPhoto(key: string, load: () => Promise<PhotoResponse | null>) {
  if (!lookups.has(key)) lookups.set(key, load());
  return lookups.get(key) as Promise<PhotoResponse | null>;
}

/** Small enough for a thumbnail and a map marker; one size so they share a fetch. */
export const STOP_PHOTO_WIDTH = 400;

export function stopPhoto(placeId: string): Promise<PhotoResponse | null> {
  return cachedPhoto(`stop:${placeId}`, () => fetchPhoto(placeId, STOP_PHOTO_WIDTH));
}

/** A stop's photo, or null until it arrives (or if it has none). */
export function useStopPhoto(placeId: string | null | undefined): PhotoResponse | null {
  const [photo, setPhoto] = useState<PhotoResponse | null>(null);
  useEffect(() => {
    if (!placeId) return;
    let live = true;
    void stopPhoto(placeId).then((found) => {
      if (live) setPhoto(found);
    });
    return () => {
      live = false;
    };
  }, [placeId]);
  return placeId ? photo : null;
}
