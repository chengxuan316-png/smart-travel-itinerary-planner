import { fetchPhoto } from '../api/itineraryClient';
import type { DayRoute } from '../types/itinerary';
import { ROUTE_KIND_LABELS } from '../types/itinerary';
import PlacePhoto from './PlacePhoto';

interface Props {
  route: DayRoute;
  chosen: boolean;
  onOpen: (route: DayRoute) => void;
}

/** A one-day route in a carousel: its first stop's photo, kind, name and length. */
export default function RouteCard({ route, chosen, onOpen }: Props) {
  const cover = route.day.stops.find((s) => s.google_place_id);
  return (
    <li className={`route-card is-${route.kind}`}>
      <button type="button" className="route-card-open" onClick={() => onOpen(route)}>
        <span className="route-card-photo">
          {cover?.google_place_id && (
            <PlacePhoto
              lookupKey={cover.google_place_id}
              load={() => fetchPhoto(cover.google_place_id ?? '', 800)}
              name={cover.name}
            />
          )}
          <span className="route-kind">{ROUTE_KIND_LABELS[route.kind]}</span>
          {chosen && <span className="route-chosen">In your trip</span>}
        </span>
        <span className="route-card-title">{route.title}</span>
        <span className="route-card-facts">
          {route.from_city ? (
            <span>{route.from_city}</span>
          ) : (
            <>
              <span>{route.distance_km.toFixed(route.distance_km < 10 ? 1 : 0)} km</span>
              <span>{route.duration_text}</span>
            </>
          )}
          <span>{route.day.stops.length} stops</span>
        </span>
      </button>
    </li>
  );
}
