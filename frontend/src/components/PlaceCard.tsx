import type React from 'react';
import { fetchPhoto } from '../api/itineraryClient';
import { categoryStyle } from '../data/categories';
import type { PlaceSummary } from '../types/itinerary';
import { interestLabel } from '../types/itinerary';
import PlacePhoto from './PlacePhoto';

interface Props {
  place: PlaceSummary;
  saved: boolean;
  own: boolean;
  hovered: boolean;
  interests: string[];
  /** What a pasted guide said about the place. */
  tip?: string;
  /** row: a card in a horizontal carousel. */
  variant?: 'grid' | 'row';
  onHover: (poiId: string | null) => void;
  onToggleHeart: (poiId: string) => void;
}

/** One place: photo, kind, name, rating, hours. The heart makes it a must-see. */
export default function PlaceCard({
  place,
  saved,
  own,
  hovered,
  interests,
  tip,
  variant = 'grid',
  onHover,
  onToggleHeart,
}: Props) {
  const style = categoryStyle(place.category);
  const hits = place.tags.filter((t) => interests.includes(t));

  return (
    <li
      className={`place-card is-${variant} ${hovered ? 'is-hovered' : ''}`}
      onMouseEnter={() => onHover(place.poi_id)}
      onMouseLeave={() => onHover(null)}
    >
      <div
        className="place-tile"
        style={{ '--tile': style.tint, '--tile-ink': style.color } as React.CSSProperties}
      >
        <CategoryIcon category={place.category} />
        {place.google_place_id && (
          <PlacePhoto
            lookupKey={place.google_place_id}
            load={() => fetchPhoto(place.google_place_id ?? '', 800)}
            name={place.name}
          />
        )}
        <span className="cat-chip">
          <span className="cat-chip-icon" style={{ background: style.color }}>
            <svg viewBox="0 0 48 48" aria-hidden="true">
              <path d={style.path} />
            </svg>
          </span>
          {own ? 'Added by you' : style.one}
        </span>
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
      <div className="place-card-head">
        <p className="place-card-name">{place.name}</p>
        {place.rating ? (
          <p className="place-card-rating" title={`${place.rating_count ?? 0} Google reviews`}>
            ★ {place.rating.toFixed(1)}
            {place.rating_count ? <span> ({place.rating_count.toLocaleString()})</span> : null}
          </p>
        ) : null}
      </div>
      <p className="place-card-meta">
        <span>{place.district}</span>
        <span>
          {place.opening_hours === '24/7' ? 'Always open' : place.opening_hours}
          {place.hours_estimated && ' (est.)'}
        </span>
      </p>
      {hits.length > 0 && <p className="place-card-hits">{hits.map(interestLabel).join(', ')}</p>}
      {tip && <p className="place-card-tip">{tip}</p>}
    </li>
  );
}

export function CategoryIcon({ category }: { category: string }) {
  return (
    <svg className="category-icon" viewBox="0 0 48 48" aria-hidden="true">
      <path d={categoryStyle(category).path} />
    </svg>
  );
}
