import { useEffect, useRef, useState } from 'react';
import type { PhotoResponse } from '../types/itinerary';

/** One lookup per photo per session; the server never stores photos. A failed
 *  lookup is kept as null too, so a card does not retry on every render. */
const lookups = new Map<string, Promise<PhotoResponse | null>>();

interface Props {
  /** Identifies the photo for the session cache, e.g. a place id. */
  lookupKey: string;
  load: () => Promise<PhotoResponse | null>;
  name: string;
}

/**
 * A place's photo, fetched only once its card scrolls near view: each one
 * costs two Google requests, so off-screen cards never ask. Until it
 * arrives, or if there is none, the category tile underneath shows.
 */
export default function PlacePhoto({ lookupKey, load, name }: Props) {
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
        if (!lookups.has(lookupKey)) lookups.set(lookupKey, load());
        void lookups.get(lookupKey)?.then((result) => {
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
    // `load` is a fresh closure each render; the key is what identifies it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lookupKey]);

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
          {(photo.author_name || photo.maps_uri) && (
            <span className="photo-credit">
              {photo.author_name && (
                <a href={photo.author_uri ?? undefined} target="_blank" rel="noopener noreferrer">
                  {photo.author_name}
                </a>
              )}
              {photo.maps_uri && (
                <a
                  className="photo-maps"
                  href={photo.maps_uri}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="View this photo on Google Maps"
                  title="View on Google Maps"
                >
                  <svg viewBox="0 0 12 12" aria-hidden="true">
                    <path d="M5 2H2v8h8V7M7 2h3v3M10 2 5.5 6.5" />
                  </svg>
                </a>
              )}
            </span>
          )}
        </>
      )}
    </div>
  );
}
