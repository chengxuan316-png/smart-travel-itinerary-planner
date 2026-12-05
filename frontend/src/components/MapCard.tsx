import type React from 'react';
import { fetchPhoto } from '../api/itineraryClient';
import { categoryStyle } from '../data/categories';
import type { PlaceSummary, Stop } from '../types/itinerary';
import { CategoryIcon } from './ExplorePanel';
import PlacePhoto from './PlacePhoto';

interface Props {
  place: PlaceSummary | null;
  stop: Stop | null;
  dayIndex: number | null;
  saved: boolean;
  /** True once there is a plan: the action adds the place instead of saving it. */
  planning: boolean;
  onAction: () => void;
  onClose: () => void;
}

/** The card that opens from a place on the map, like a listing's on a rental map. */
export default function MapCard({ place, stop, dayIndex, saved, planning, onAction, onClose }: Props) {
  const name = stop?.name ?? place?.name ?? '';
  const category = stop?.category ?? place?.category ?? '';
  const style = categoryStyle(category);
  const hours = stop?.opening_hours ?? place?.opening_hours ?? '';
  const estimated = stop?.hours_estimated ?? place?.hours_estimated ?? false;
  const district = stop?.district ?? place?.district ?? '';

  return (
    <article className="map-card">
      <div
        className="map-card-photo place-tile"
        style={{ '--tile': style.tint, '--tile-ink': style.color } as React.CSSProperties}
      >
        <CategoryIcon category={category} />
        {place?.google_place_id && (
          <PlacePhoto
            lookupKey={place.google_place_id}
            load={() => fetchPhoto(place.google_place_id ?? '', 800)}
            name={name}
          />
        )}
        <button type="button" className="map-card-close" aria-label="Close" onClick={onClose}>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="m4 4 8 8M12 4l-8 8" />
          </svg>
        </button>
      </div>
      <div className="map-card-body">
        <p className="map-card-kind">
          <span className="map-key-dot" style={{ background: style.color }} />
          {style.label.replace(/s$/, '')}
          {district && <span className="map-card-district">{district}</span>}
        </p>
        <div className="map-card-head">
          <p className="map-card-name">{name}</p>
          {place?.rating ? (
            <p className="map-card-rating">
              ★ {place.rating.toFixed(1)}
              {place.rating_count ? <span> ({place.rating_count.toLocaleString()})</span> : null}
            </p>
          ) : null}
        </div>
        <p className="map-card-meta">
          {stop
            ? `Day ${dayIndex}, ${stop.arrival_time} to ${stop.departure_time}`
            : hours === '24/7'
              ? 'Always open'
              : `Open ${hours}${estimated ? ' (est.)' : ''}`}
        </p>
        {!stop && place && (
          <button
            type="button"
            className={`map-card-action ${saved && !planning ? 'is-saved' : ''}`}
            onClick={onAction}
          >
            {planning ? 'Add to trip' : saved ? 'Saved as must-see' : 'Save as must-see'}
          </button>
        )}
      </div>
    </article>
  );
}
