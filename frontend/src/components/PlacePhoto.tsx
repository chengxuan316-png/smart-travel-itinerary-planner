import { useEffect, useRef, useState } from 'react';
import { fetchPhoto } from '../api/itineraryClient';
import type { PhotoResponse } from '../types/itinerary';

/** One lookup per place per session; the server never stores photos. */
const lookups = new Map<string, Promise<PhotoResponse | null>>();

const WIDTH_PX = 480;

interface Props {
  placeId: string;
  name: string;
}

/**
 * A place's photo, fetched only once its card scrolls near view: each one
 * costs two Google requests, so off-screen cards never ask. Until it
 * arrives, or if there is none, the category tile underneath shows.
 */
export default function PlacePhoto({ placeId, name }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const [photo, setPhoto] = useState<PhotoResponse | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    const element = root.current;
    if (!element) return;
    let cancelled = false;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        observer.disconnect();
        if (!lookups.has(placeId)) lookups.set(placeId, fetchPhoto(placeId, WIDTH_PX));
        void lookups.get(placeId)?.then((result) => {
          if (!cancelled) setPhoto(result);
        });
      },
      { rootMargin: '200px' },
    );
    observer.observe(element);
    return () => {
      cancelled = true;
      observer.disconnect();
    };
  }, [placeId]);

  return (
    <div ref={root} className={`photo ${loaded ? 'is-loaded' : ''}`}>
      {photo && (
        <>
          <a
            className="photo-link"
            href={photo.maps_uri ?? undefined}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`View this photo of ${name} on Google Maps`}
          >
            <img src={photo.photo_uri} alt={name} loading="lazy" onLoad={() => setLoaded(true)} />
          </a>
          {photo.author_name && (
            <a
              className="photo-credit"
              href={photo.author_uri ?? undefined}
              target="_blank"
              rel="noopener noreferrer"
            >
              {photo.author_name}
            </a>
          )}
        </>
      )}
    </div>
  );
}
