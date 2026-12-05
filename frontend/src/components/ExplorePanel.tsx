import type { PlaceSummary } from '../types/itinerary';
import { interestLabel } from '../types/itinerary';
import PlacePhoto from './PlacePhoto';
import { fetchPhoto } from '../api/itineraryClient';

interface Props {
  city: string;
  places: PlaceSummary[] | null;
  error: string | null;
  interests: string[];
  hearted: Set<string>;
  hoveredId: string | null;
  onHover: (poiId: string | null) => void;
  onToggleHeart: (poiId: string) => void;
}

/** How well a place matches the chosen interests: tag or category hits. */
export function matchCount(place: PlaceSummary, interests: string[]): number {
  return interests.filter((tag) => place.tags.includes(tag) || place.category === tag).length;
}

/**
 * Every place the planner could use in this city, best matches first.
 * A heart makes a place a must-see: the plan will include it.
 */
export default function ExplorePanel({
  city,
  places,
  error,
  interests,
  hearted,
  hoveredId,
  onHover,
  onToggleHeart,
}: Props) {
  if (error) {
    return (
      <div className="explore">
        <h1 className="plan-city">{city}</h1>
        <p className="explore-error">{error}</p>
      </div>
    );
  }

  if (!places) {
    return (
      <div className="explore">
        <h1 className="plan-city">{city}</h1>
        <p className="explore-lede">Finding places in {city}…</p>
        <div className="place-grid" aria-hidden="true">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="place-card is-skeleton">
              <div className="place-tile" />
              <div className="skeleton-line" />
              <div className="skeleton-line short" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  const sorted = [...places].sort(
    (a, b) =>
      Number(hearted.has(b.poi_id)) - Number(hearted.has(a.poi_id)) ||
      matchCount(b, interests) - matchCount(a, interests) ||
      Number(b.tags.includes('iconic')) - Number(a.tags.includes('iconic')) ||
      a.name.localeCompare(b.name),
  );
  const matching = interests.length
    ? places.filter((p) => matchCount(p, interests) > 0).length
    : null;

  return (
    <div className="explore">
      <h1 className="plan-city">{city}</h1>
      <p className="explore-lede">
        {places.length} places to choose from
        {matching !== null && `, ${matching} match your interests`}.
        {hearted.size > 0
          ? ` ${hearted.size} saved as must-see.`
          : ' Tap the heart on anything you must see.'}
      </p>

      {places.some((p) => p.google_place_id) && (
        <p className="google-attribution">
          Place details and photos from <span lang="en">Google Maps</span>
        </p>
      )}

      <ul className="place-grid">
        {sorted.map((place) => {
          const saved = hearted.has(place.poi_id);
          const hits = place.tags.filter((t) => interests.includes(t));
          return (
            <li
              key={place.poi_id}
              className={`place-card ${hoveredId === place.poi_id ? 'is-hovered' : ''}`}
              onMouseEnter={() => onHover(place.poi_id)}
              onMouseLeave={() => onHover(null)}
            >
              <div className={`place-tile tile-${place.category}`}>
                <CategoryIcon category={place.category} />
                {place.google_place_id && (
                  <PlacePhoto
                    lookupKey={place.google_place_id}
                    load={() => fetchPhoto(place.google_place_id ?? '', 480)}
                    name={place.name}
                  />
                )}
                <button
                  type="button"
                  className={`heart ${saved ? 'is-saved' : ''}`}
                  aria-pressed={saved}
                  aria-label={saved ? `Unsave ${place.name}` : `Save ${place.name} as a must-see`}
                  onClick={() => onToggleHeart(place.poi_id)}
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M12 20.5s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.6a4.3 4.3 0 0 1 7.5 2.7c0 5.6-7.5 10.2-7.5 10.2Z" />
                  </svg>
                </button>
              </div>
              <p className="place-card-name">{place.name}</p>
              <p className="place-card-meta">
                <span>{place.district}</span>
                <span>
                  {place.opening_hours === '24/7' ? 'Always open' : place.opening_hours}
                  {place.hours_estimated && ' (est.)'}
                </span>
              </p>
              {hits.length > 0 && (
                <p className="place-card-hits">{hits.map(interestLabel).join(', ')}</p>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function CategoryIcon({ category }: { category: string }) {
  return (
    <svg className="category-icon" viewBox="0 0 48 48" aria-hidden="true">
      {category === 'shrine_temple' && (
        <path d="M8 14c6 1.5 26 1.5 32 0M11 19h26M15 19v19M33 19v19M15 26h18M24 14v5" />
      )}
      {category === 'museum' && (
        <path d="M8 18 24 9l16 9H8ZM11 18v16M18 18v16M30 18v16M37 18v16M8 37h32" />
      )}
      {category === 'park' && (
        <path d="M24 38V22M24 26l-6-5M24 30l6-5M24 8c-8 0-12 7-12 12 0 4 4 7 12 7s12-3 12-7c0-5-4-12-12-12Z" />
      )}
      {category === 'viewpoint' && (
        <path d="M18 38l4-26h4l4 26M20 26h8M22 12l2-4 2 4M8 38h32" />
      )}
      {category === 'market' && (
        <path d="M8 18h32l-3-8H11l-3 8Zm0 0c0 3 3 4 5.3 4s5.4-1 5.4-4c0 3 2.7 4 5.3 4s5.3-1 5.3-4c0 3 3 4 5.4 4S40 21 40 18M11 22v16h26V22M20 38v-8h8v8" />
      )}
      {category === 'cafe' && (
        <path d="M10 18h22v8a9 9 0 0 1-9 9h-4a9 9 0 0 1-9-9v-8ZM32 20h3a4 4 0 0 1 0 8h-3M8 39h28M17 8c-1 2 1 3 0 5M23 8c-1 2 1 3 0 5" />
      )}
      {category === 'nightlife' && (
        <path d="M12 10h24L24 24 12 10ZM24 24v13M17 38h14M30 16l3-3" />
      )}
      {category === 'shopping' && (
        <path d="M11 16h26l-2 22H13l-2-22ZM18 16v-2a6 6 0 0 1 12 0v2" />
      )}
      {(category === 'landmark' || category === 'attraction') && (
        <path d="M24 40s-12-11-12-20a12 12 0 0 1 24 0c0 9-12 20-12 20Zm0-15a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z" />
      )}
    </svg>
  );
}
