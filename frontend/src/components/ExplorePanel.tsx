import { fetchCityPhoto } from '../api/itineraryClient';
import { exploreRows, mustSees } from '../data/explore';
import type { DayRoute, PlaceSummary } from '../types/itinerary';
import { interestLabel } from '../types/itinerary';
import OwnPlaceSearch from './OwnPlaceSearch';
import PlaceCard from './PlaceCard';
import RouteCard from './RouteCard';
import PlacePhoto from './PlacePhoto';

interface Props {
  city: string;
  country: string;
  /** The city query sent to the server, e.g. "Paris, France". */
  cityQuery: string;
  /** Every place in the city, or null while loading. */
  places: PlaceSummary[] | null;
  /** With interests picked: the matches, best rated first, saved ones first. */
  shown: PlaceSummary[] | null;
  counts: Record<string, number> | null;
  error: string | null;
  interests: string[];
  hearted: Set<string>;
  own: PlaceSummary[];
  hoveredId: string | null;
  onHover: (poiId: string | null) => void;
  onToggleHeart: (poiId: string) => void;
  onAddOwn: (place: PlaceSummary) => void;
  onPickInterest: (tag: string) => void;
  /** The city's one-day routes, or null while loading or unavailable. */
  routes: DayRoute[] | null;
  routeDays: string[];
  onOpenRoute: (route: DayRoute) => void;
  onImportGuide: () => void;
  tips: Record<string, string>;
}

/**
 * The city at a glance: a cover, its must-sees with the top one featured,
 * then rows of the best-rated places per interest. Picking interests swaps
 * all of that for one list of matches, best rated first.
 */
export default function ExplorePanel(props: Props) {
  const { city, country, cityQuery, places, shown, counts, error, interests, hearted, own } = props;
  const ownIds = new Set(own.map((p) => p.poi_id));

  const hero = (
    <header className="city-hero">
      <div className="city-hero-photo">
        <PlacePhoto
          lookupKey={`city-hero:${cityQuery}`}
          load={() => fetchCityPhoto(cityQuery, 1600)}
          name={city}
        />
      </div>
      <div className="city-hero-text">
        <h1 className="city-hero-name">{city}</h1>
        <p className="city-hero-facts">
          {places ? (
            <>
              <span>{country}</span>
              <span>{places.length} places</span>
              {counts?.food ? <span>{counts.food} places to eat</span> : null}
              {hearted.size > 0 && <span>{hearted.size} saved</span>}
            </>
          ) : (
            <span>Finding places in {city}…</span>
          )}
        </p>
      </div>
    </header>
  );

  if (error) {
    return (
      <div className="explore">
        {hero}
        <p className="explore-error">{error}</p>
      </div>
    );
  }

  if (!places || !shown) {
    return (
      <div className="explore">
        {hero}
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

  const card = (place: PlaceSummary, variant: 'grid' | 'row' = 'grid') => (
    <PlaceCard
      key={place.poi_id}
      place={place}
      saved={hearted.has(place.poi_id)}
      own={ownIds.has(place.poi_id)}
      hovered={props.hoveredId === place.poi_id}
      interests={interests}
      tip={props.tips[place.poi_id]}
      variant={variant}
      onHover={props.onHover}
      onToggleHeart={props.onToggleHeart}
    />
  );

  const tools = (
    <>
      <div className="explore-tools">
        <OwnPlaceSearch
          city={cityQuery}
          known={new Set([...places, ...own].map((p) => p.poi_id))}
          onAdd={props.onAddOwn}
        />
        <button type="button" className="btn-secondary guide-open" onClick={props.onImportGuide}>
          Import from a guide
        </button>
      </div>
      {places.some((p) => p.google_place_id) && (
        <p className="google-attribution">
          Place details, ratings and photos from <span lang="en">Google Maps</span>
        </p>
      )}
    </>
  );

  if (interests.length > 0) {
    return (
      <div className="explore">
        {hero}
        {tools}
        <section className="explore-section">
          <h2 className="section-title">{interests.map(interestLabel).join(', ')}</h2>
          <p className="section-lede">
            {shown.length} {shown.length === 1 ? 'place' : 'places'} in {city}, best rated first.
          </p>
          {shown.length === 0 ? (
            <p className="section-lede">Nothing in {city} matches those interests. Try another.</p>
          ) : (
            <ul className="place-grid">{shown.map((p) => card(p))}</ul>
          )}
        </section>
      </div>
    );
  }

  const top = mustSees(places);
  const topIds = new Set(top.map((p) => p.poi_id));
  const saved = [...own, ...places].filter(
    (p, i, all) =>
      (hearted.has(p.poi_id) || ownIds.has(p.poi_id)) &&
      !topIds.has(p.poi_id) &&
      all.findIndex((q) => q.poi_id === p.poi_id) === i,
  );
  const rows = exploreRows(places, [...top, ...saved], city);
  const all = props.routes ?? [];
  const trips = all.filter((r) => r.kind === 'daytrip');
  const walks = all.filter((r) => r.kind === 'signature' || r.kind === 'hike');
  const local = all.filter((r) => r.kind === 'neighbourhood');
  const routeRow = (title: string, lede: string, list: DayRoute[]) =>
    list.length > 0 && (
      <section className="explore-section explore-row">
        <h2 className="section-title">{title}</h2>
        <p className="section-lede">{lede}</p>
        <ul className="row-track route-track">
          {list.map((route) => (
            <RouteCard
              key={route.id}
              route={route}
              chosen={props.routeDays.includes(route.id)}
              onOpen={props.onOpenRoute}
            />
          ))}
        </ul>
      </section>
    );

  return (
    <div className="explore">
      {hero}
      {tools}

      {routeRow(
        `Popular day trips from ${city}`,
        'A whole day laid out, with how to get there. Use it as a day of your trip, or save the stops you like.',
        trips,
      )}
      {routeRow(
        'Classic walks and hikes',
        'Named walks and day hikes, with distances, difficulty and what to bring from the official guides.',
        walks,
      )}

      {saved.length > 0 && (
        <section className="explore-section">
          <h2 className="section-title">Your places</h2>
          <p className="section-lede">Saved or added by you. Each one goes into the plan.</p>
          <ul className="place-grid">{saved.map((p) => card(p))}</ul>
        </section>
      )}

      {top.length > 0 && (
        <section className="explore-section">
          <h2 className="section-title">Start with the must-sees</h2>
          <p className="section-lede">The sights most people visit, by Google reviews.</p>
          <ul className="place-grid">{top.map((p) => card(p))}</ul>
        </section>
      )}

      {routeRow(
        'Neighbourhood walks',
        'Staying in town: a few of the best-rated places close together, timed to their hours.',
        local,
      )}

      {rows.map((row) => (
        <section key={row.tag} className="explore-section explore-row">
          <div className="row-head">
            <h2 className="section-title">{row.title}</h2>
            <button type="button" className="row-all" onClick={() => props.onPickInterest(row.tag)}>
              See all {row.total}
            </button>
          </div>
          <ul className="row-track">{row.places.map((p) => card(p, 'row'))}</ul>
        </section>
      ))}
    </div>
  );
}
