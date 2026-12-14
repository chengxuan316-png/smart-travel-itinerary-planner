import { useLayoutEffect, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import MapCard from './MapCard';
import mapboxgl from 'mapbox-gl';
import type { ExpressionSpecification, GeoJSONSource } from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';
import type { DayPlan, Hotel, PlaceSummary } from '../types/itinerary';
import { DAY_COLORS, dayColor } from '../types/itinerary';
import { CATEGORIES, FALLBACK_CATEGORY, categoryStyle } from '../data/categories';
import { stopPhoto } from '../data/photos';

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN;
/** A full street map, like a booking site's: parks, water, streets and their names. */
const MAP_STYLE = 'mapbox://styles/mapbox/streets-v12';
const START_CENTER: [number, number] = [139.7671, 35.6812];
const ACCENT = '#23408e';
const INK = '#17202a';
const FONT = ['DIN Pro Medium', 'Arial Unicode MS Regular'];
const FONT_BOLD = ['DIN Pro Bold', 'Arial Unicode MS Bold'];

interface Props {
  /** Every candidate in the city, in priority order: earlier ones win label space. */
  places: PlaceSummary[] | null;
  /** A plan, or a single route being previewed: anything with days to draw. */
  itinerary: { day_plans: DayPlan[] } | null;
  /** Every place the page can show, for hover and cards on places not pinned on the map. */
  lookup?: PlaceSummary[] | null;
  hearted: Set<string>;
  hoveredId: string | null;
  focusedDay: number | null;
  onHover: (poiId: string | null) => void;
  /** Explore: save or unsave as a must-see. Plan: add an unplanned place. */
  onToggleHeart: (poiId: string) => void;
  /** Where the traveller stays, marked on the map. */
  hotel?: Hotel | null;
}

// The GeoJSON shapes this map draws; mapbox-gl reads them as plain data.
type Geometry =
  | { type: 'Point'; coordinates: [number, number] }
  | { type: 'LineString'; coordinates: [number, number][] };
interface Feature<G extends Geometry = Geometry> {
  type: 'Feature';
  geometry: G;
  properties: Record<string, string | number>;
}
interface FeatureCollection {
  type: 'FeatureCollection';
  features: Feature[];
}
type Point = Feature<Extract<Geometry, { type: 'Point' }>>;

const empty = (): FeatureCollection => ({ type: 'FeatureCollection', features: [] });

/**
 * A pill the label sits on, stretched to fit its text. Drawn once per
 * colour; Mapbox stretches the middle and keeps the round ends.
 */
function addPill(map: mapboxgl.Map, name: string, fill: string, border: string | null) {
  if (map.hasImage(name)) return;
  const ratio = 2;
  const margin = 6 * ratio;
  const height = 28 * ratio;
  const width = 44 * ratio;
  const radius = height / 2;
  const canvas = document.createElement('canvas');
  canvas.width = width + margin * 2;
  canvas.height = height + margin * 2;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.shadowColor = 'rgba(0, 0, 0, 0.22)';
  ctx.shadowBlur = 5 * ratio;
  ctx.shadowOffsetY = 1 * ratio;
  ctx.beginPath();
  ctx.roundRect(margin, margin, width, height, radius);
  ctx.fillStyle = fill;
  ctx.fill();
  ctx.shadowColor = 'transparent';
  if (border) {
    ctx.lineWidth = ratio;
    ctx.strokeStyle = border;
    ctx.stroke();
  }
  map.addImage(name, ctx.getImageData(0, 0, canvas.width, canvas.height), {
    pixelRatio: ratio,
    stretchX: [[margin + radius, margin + width - radius]],
    stretchY: [[margin + radius - 2, margin + radius + 2]],
    content: [margin + radius * 0.55, margin + 5 * ratio, margin + width - radius * 0.55, margin + height - 5 * ratio],
  });
}

/**
 * A round badge in the category's colour with its icon in white, set at the
 * start of a place's pill so the kind of place reads at a glance.
 */
function addBadge(map: mapboxgl.Map, name: string, color: string, path: string) {
  if (map.hasImage(name)) return;
  const ratio = 2;
  const size = 18 * ratio;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.beginPath();
  ctx.arc(size / 2, size / 2, size / 2 - 0.5, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
  const inner = 12 * ratio;
  ctx.translate((size - inner) / 2, (size - inner) / 2);
  ctx.scale(inner / 48, inner / 48);
  ctx.lineWidth = 4;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = '#ffffff';
  ctx.stroke(new Path2D(path));
  map.addImage(name, ctx.getImageData(0, 0, size, size), { pixelRatio: ratio });
}

/** A white chevron pointing along the line, repeated on routes to show direction. */
function addArrow(map: mapboxgl.Map) {
  if (map.hasImage('route-arrow')) return;
  const ratio = 2;
  const size = 14 * ratio;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.lineWidth = 2.2 * ratio;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = '#ffffff';
  ctx.beginPath();
  ctx.moveTo(size * 0.35, size * 0.22);
  ctx.lineTo(size * 0.68, size * 0.5);
  ctx.lineTo(size * 0.35, size * 0.78);
  ctx.stroke();
  map.addImage('route-arrow', ctx.getImageData(0, 0, size, size), { pixelRatio: ratio });
}

/**
 * A gentle curve from a to b ([lng, lat]), bowed to the right of the
 * direction of travel. Used for hops with no street line (transit, or no
 * routing token): a straight line would read as "walk this way", and
 * bowing every hop to its own right keeps a there-and-back pair apart
 * instead of drawing one line over the other.
 */
function arc(a: number[], b: number[], bow = 0.18, steps = 24): number[][] {
  const k = Math.cos(((a[1] + b[1]) / 2) * (Math.PI / 180)); // shrink longitude to metres-ish
  const ax = a[0] * k;
  const bx = b[0] * k;
  const dx = bx - ax;
  const dy = b[1] - a[1];
  // Right-hand normal of (dx, dy) is (dy, -dx).
  const cx = (ax + bx) / 2 + dy * bow;
  const cy = (a[1] + b[1]) / 2 - dx * bow;
  const points: number[][] = [];
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const u = 1 - t;
    const x = u * u * ax + 2 * u * t * cx + t * t * bx;
    const y = u * u * a[1] + 2 * u * t * cy + t * t * b[1];
    points.push([x / k, y]);
  }
  return points;
}

/** Dot colour by category, for places whose pill gave way. */
const CATEGORY_COLOR: ExpressionSpecification = [
  'match',
  ['get', 'category'],
  ...Object.entries(CATEGORIES).flatMap(([key, style]) => [key, style.color]),
  CATEGORIES[FALLBACK_CATEGORY].color,
] as unknown as ExpressionSpecification;

/** The box holding the middle of the places, trimming the outliers on each side. */
function denseBox(places: PlaceSummary[]) {
  if (places.length === 0) return null;
  const trim = places.length >= 20 ? 0.08 : 0;
  const lats = places.map((p) => p.lat).sort((a, b) => a - b);
  const lngs = places.map((p) => p.lng).sort((a, b) => a - b);
  const at = (values: number[], q: number) =>
    values[Math.min(values.length - 1, Math.max(0, Math.round(q * (values.length - 1))))];
  return {
    south: at(lats, trim),
    north: at(lats, 1 - trim),
    west: at(lngs, trim),
    east: at(lngs, 1 - trim),
  };
}

function featureId(features: unknown): string | null {
  const first = (features as { properties?: Record<string, unknown> | null }[] | undefined)?.[0];
  const id = first?.properties?.id;
  return typeof id === 'string' ? id : null;
}

/**
 * A stop's name short enough for a map pill: what follows " (" or " - " is
 * usually a branch or building ("... DiverCity Tokyo Plaza (F...)"), and a
 * long name wraps into a block that covers its neighbours.
 */
function shortName(name: string, max = 26): string {
  const cut = name.split(/ \(| - | – /)[0].trim() || name;
  return cut.length <= max ? cut : `${cut.slice(0, max - 1).trimEnd()}…`;
}

const PILL_LAYOUT = {
  'icon-text-fit': 'both' as const,
  'icon-text-fit-padding': [2, 4, 2, 4] as [number, number, number, number],
  'text-size': 13.5,
  'text-max-width': 14,
  'text-padding': 3,
};

export default function MapView({
  places,
  itinerary,
  lookup,
  hearted,
  hoveredId,
  focusedDay,
  onHover,
  onToggleHeart,
  hotel = null,
}: Props) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<mapboxgl.Map | null>(null);
  const popup = useRef<mapboxgl.Popup | null>(null);
  const [ready, setReady] = useState(false);
  // With a plan, the city's other places are hidden until asked for: the
  // trip is what the map is for now, and hundreds of dots drown its routes.
  const [showOthers, setShowOthers] = useState(false);
  const planning = Boolean(itinerary);
  const othersVisible = !planning || showOthers;

  // Latest props for map event handlers, which are bound once.
  const latest = useRef({ places, lookup, itinerary, hearted, onHover, onToggleHeart });
  useLayoutEffect(() => {
    latest.current = { places, lookup, itinerary, hearted, onHover, onToggleHeart };
  }, [places, lookup, itinerary, hearted, onHover, onToggleHeart]);
  const openPopupRef = useRef<((id: string) => void) | null>(null);
  // Stops are drawn as DOM markers (a photo each), not symbol layers: there
  // are a dozen or two of them, and a photo cannot be a layer icon without
  // loading every image into the map style first.
  const stopMarkers = useRef<{ element: HTMLElement; day: number; id: string }[]>([]);
  // Who took each photo on the map, by place id: Google requires the credit.
  const [credits, setCredits] = useState<Record<string, { day: number; name: string; uri: string | null }>>({});

  // The hotel: a marker of its own, outside the place layers.
  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready || !hotel) return;
    const element = document.createElement('div');
    element.className = 'hotel-marker';
    element.title = hotel.name;
    element.innerHTML =
      '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 13V4m0 6h12v3M14 10V8a2 2 0 0 0-2-2H7v4M4.5 8.5h0" /></svg>';
    const label = document.createElement('span');
    label.textContent = hotel.name;
    element.appendChild(label);
    const marker = new mapboxgl.Marker({ element, anchor: 'left', offset: [-15, 0] })
      .setLngLat([hotel.lng, hotel.lat])
      .addTo(instance);
    return () => {
      marker.remove();
    };
  }, [hotel, ready]);

  // Create the map once.
  useEffect(() => {
    if (!MAPBOX_TOKEN || !container.current || map.current) return;
    mapboxgl.accessToken = MAPBOX_TOKEN;
    const instance = new mapboxgl.Map({
      container: container.current,
      style: MAP_STYLE,
      center: START_CENTER,
      zoom: 11,
      attributionControl: false,
    });
    map.current = instance;
    instance.addControl(new mapboxgl.NavigationControl({ showCompass: false }), 'top-right');
    instance.addControl(new mapboxgl.AttributionControl({ compact: true }), 'bottom-right');

    instance.on('load', () => {
      // Quieten the base map so our places read first: no road number
      // shields, and its own points of interest pushed back.
      for (const id of ['road-number-shield', 'road-exit-shield']) {
        if (instance.getLayer(id)) instance.setLayoutProperty(id, 'visibility', 'none');
      }
      for (const id of ['poi-label', 'transit-label']) {
        if (instance.getLayer(id)) {
          instance.setPaintProperty(id, 'text-opacity', 0.5);
          instance.setPaintProperty(id, 'icon-opacity', 0.5);
        }
      }

      addPill(instance, 'pill', '#ffffff', '#dddddd');
      addPill(instance, 'pill-heart', ACCENT, null);
      addPill(instance, 'pill-dark', INK, null);
      for (const [key, style] of Object.entries(CATEGORIES)) {
        addBadge(instance, `badge-${key}`, style.color, style.path);
      }
      DAY_COLORS.forEach((color, i) => addPill(instance, `pill-day-${i + 1}`, color, null));

      for (const id of ['routes', 'places', 'stops', 'hover']) {
        instance.addSource(id, { type: 'geojson', data: empty() });
      }

      addArrow(instance);
      // A white casing under every route keeps it readable over busy streets.
      instance.addLayer({
        id: 'routes-casing',
        type: 'line',
        source: 'routes',
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': '#ffffff', 'line-width': 7, 'line-opacity': 0.9 },
      });
      // Walks: solid, along the streets when the backend found the way.
      instance.addLayer({
        id: 'routes',
        type: 'line',
        source: 'routes',
        filter: ['!=', ['get', 'kind'], 'transit'],
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': ['get', 'color'], 'line-width': 4, 'line-opacity': 0.9 },
      });
      // Transit hops: dashed arcs, since the real line under the city is not known.
      instance.addLayer({
        id: 'routes-transit',
        type: 'line',
        source: 'routes',
        filter: ['==', ['get', 'kind'], 'transit'],
        layout: { 'line-join': 'round' },
        paint: {
          'line-color': ['get', 'color'],
          'line-width': 3.5,
          'line-opacity': 0.9,
          'line-dasharray': [1.6, 1.4],
        },
      });
      instance.addLayer({
        id: 'route-arrows',
        type: 'symbol',
        source: 'routes',
        layout: {
          'symbol-placement': 'line',
          'symbol-spacing': 70,
          'icon-image': 'route-arrow',
          'icon-allow-overlap': true,
          'icon-ignore-placement': true,
          'icon-rotation-alignment': 'map',
        },
        paint: { 'icon-opacity': 0.95 },
      });
      instance.addLayer({
        id: 'place-dots',
        type: 'circle',
        source: 'places',
        paint: {
          'circle-radius': ['case', ['==', ['get', 'kind'], 'heart'], 6.5, 5],
          'circle-color': ['case', ['==', ['get', 'kind'], 'heart'], ACCENT, CATEGORY_COLOR],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 1.5,
        },
      });
      instance.addLayer({
        id: 'place-pills',
        type: 'symbol',
        source: 'places',
        layout: {
          ...PILL_LAYOUT,
          'text-field': [
            'format',
            ['image', ['concat', 'badge-', ['get', 'category']]],
            {},
            '  ',
            {},
            ['get', 'name'],
            {},
          ],
          'text-font': FONT,
          'icon-image': ['case', ['==', ['get', 'kind'], 'heart'], 'pill-heart', 'pill'],
          'icon-text-fit-padding': [2, 6, 2, 0],
          'symbol-sort-key': ['get', 'rank'],
        },
        paint: {
          'text-color': ['case', ['==', ['get', 'kind'], 'heart'], '#ffffff', INK],
        },
      });
      instance.addLayer({
        id: 'stop-dots',
        type: 'circle',
        source: 'stops',
        paint: {
          'circle-radius': 6,
          'circle-color': ['get', 'color'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      });
      instance.addLayer({
        id: 'stop-pills',
        type: 'symbol',
        source: 'stops',
        layout: {
          ...PILL_LAYOUT,
          'text-field': [
            'format',
            ['concat', ['to-string', ['get', 'n']], '   '],
            { 'text-font': ['literal', FONT_BOLD] },
            ['get', 'name'],
            {},
          ],
          'text-font': FONT,
          'icon-image': ['concat', 'pill-day-', ['to-string', ['get', 'colorIndex']]],
          'symbol-sort-key': ['get', 'n'],
        },
        paint: { 'text-color': '#ffffff' },
      });
      instance.addLayer({
        id: 'hover-pill',
        type: 'symbol',
        source: 'hover',
        layout: {
          ...PILL_LAYOUT,
          'text-field': ['get', 'label'],
          'text-font': FONT,
          'icon-image': 'pill-dark',
          'icon-allow-overlap': true,
          'text-allow-overlap': true,
          'icon-ignore-placement': true,
          'text-ignore-placement': true,
        },
        paint: { 'text-color': '#ffffff' },
      });

      // The stops' photo markers replace these two; their source still feeds
      // the hover pill and the fitting of the view.
      instance.setLayoutProperty('stop-dots', 'visibility', 'none');
      instance.setLayoutProperty('stop-pills', 'visibility', 'none');
      openPopupRef.current = (id: string) => openPopup(instance, id);

      const interactive = ['place-dots', 'place-pills', 'stop-dots', 'stop-pills'];
      for (const layer of interactive) {
        instance.on('mousemove', layer, (event) => {
          instance.getCanvas().style.cursor = 'pointer';
          const id = featureId(event.features);
          if (id) latest.current.onHover(id);
        });
        instance.on('mouseleave', layer, () => {
          instance.getCanvas().style.cursor = '';
          latest.current.onHover(null);
        });
        instance.on('click', layer, (event) => {
          const id = featureId(event.features);
          if (id) openPopup(instance, id);
        });
      }
      setReady(true);
    });

    function openPopup(instance: mapboxgl.Map, id: string) {
      const { places: all, lookup: every, itinerary: plan, hearted: saved } = latest.current;
      const stopDay = plan?.day_plans.find((d) => d.stops.some((s) => s.poi_id === id));
      const stop = stopDay?.stops.find((s) => s.poi_id === id);
      const place = all?.find((p) => p.poi_id === id) ?? every?.find((p) => p.poi_id === id);
      const lngLat: [number, number] | null = stop
        ? [stop.lng, stop.lat]
        : place
          ? [place.lng, place.lat]
          : null;
      if (!lngLat) return;

      popup.current?.remove();
      const element = document.createElement('div');
      const root: Root = createRoot(element);
      const close = () => popup.current?.remove();
      root.render(
        <MapCard
          place={place ?? null}
          stop={stop ?? null}
          dayIndex={stopDay?.day_index ?? null}
          saved={saved.has(id)}
          planning={Boolean(plan)}
          onAction={() => {
            latest.current.onToggleHeart(id);
            close();
          }}
          onClose={close}
        />,
      );
      const opened = new mapboxgl.Popup({
        offset: 20,
        closeButton: false,
        maxWidth: '280px',
        className: 'map-popup',
      })
        .setLngLat(lngLat)
        .setDOMContent(element)
        .addTo(instance);
      // Unmount after Mapbox has taken the element out, not during its render.
      opened.on('close', () => window.setTimeout(() => root.unmount(), 0));
      popup.current = opened;
    }

    return () => {
      instance.remove();
      map.current = null;
    };
  }, []);

  // Candidates: pills while exploring, quiet dots once there is a plan.
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) return;
    const planned = new Set(
      itinerary?.day_plans.flatMap((d) => d.stops.map((s) => s.poi_id)) ?? [],
    );
    const features: Point[] = (places ?? [])
      .filter((p) => !planned.has(p.poi_id))
      .map((p, rank) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [p.lng, p.lat] },
        properties: {
          id: p.poi_id,
          name: p.name,
          category: p.category in CATEGORIES ? p.category : FALLBACK_CATEGORY,
          kind: hearted.has(p.poi_id) ? 'heart' : 'place',
          rank: hearted.has(p.poi_id) ? -1 : rank,
        },
      }));
    (instance.getSource('places') as GeoJSONSource).setData({ type: 'FeatureCollection', features });
    instance.setLayoutProperty('place-pills', 'visibility', itinerary ? 'none' : 'visible');
    instance.setLayoutProperty('place-dots', 'visibility', othersVisible ? 'visible' : 'none');
  }, [ready, places, hearted, itinerary, othersVisible]);

  // The plan: day-coloured routes and numbered pills.
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) return;
    const routes: Feature[] = [];
    const stops: Point[] = [];
    for (const day of itinerary?.day_plans ?? []) {
      const color = dayColor(day.day_index);
      const colorIndex = ((day.day_index - 1) % DAY_COLORS.length) + 1;
      if (day.route_id && day.route_geojson) {
        // A chosen one-day route is drawn as its source describes it.
        const walked = day.legs.every((leg) => leg.mode === 'walk');
        routes.push({
          type: 'Feature',
          geometry: day.route_geojson,
          properties: { day: day.day_index, color, kind: walked ? 'walk' : 'transit' },
        });
      } else {
        const at = new Map(day.stops.map((stop) => [stop.poi_id, [stop.lng, stop.lat]]));
        for (const leg of day.legs) {
          const from = at.get(leg.from_poi_id);
          const to = at.get(leg.to_poi_id);
          if (!from || !to) continue;
          const street = leg.path && leg.path.length > 1 ? leg.path : null;
          routes.push({
            type: 'Feature',
            geometry: {
              type: 'LineString',
              coordinates: (street ?? arc(from, to)) as [number, number][],
            },
            properties: {
              day: day.day_index,
              color,
              kind: leg.mode === 'walk' ? 'walk' : 'transit',
            },
          });
        }
      }
      day.stops.forEach((stop, i) => {
        stops.push({
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [stop.lng, stop.lat] },
          properties: {
            id: stop.poi_id,
            name: shortName(stop.name),
            n: i + 1,
            day: day.day_index,
            color,
            colorIndex,
          },
        });
      });
    }
    (instance.getSource('routes') as GeoJSONSource).setData({ type: 'FeatureCollection', features: routes });
    (instance.getSource('stops') as GeoJSONSource).setData({ type: 'FeatureCollection', features: stops });
  }, [ready, itinerary]);

  // The stops: a round photo in the day's colour, numbered in its order.
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) return;
    let live = true;
    const markers: mapboxgl.Marker[] = [];
    const placed: { element: HTMLElement; day: number; id: string }[] = [];
    setCredits({});
    for (const day of itinerary?.day_plans ?? []) {
      const color = dayColor(day.day_index);
      day.stops.forEach((stop, i) => {
        const style = categoryStyle(stop.category);
        const element = document.createElement('button');
        element.type = 'button';
        element.className = 'stop-marker';
        element.style.setProperty('--day', color);
        element.style.setProperty('--tile', style.tint);
        element.setAttribute('aria-label', `${i + 1}. ${stop.name}, day ${day.day_index}`);
        const photo = document.createElement('span');
        photo.className = 'stop-marker-photo';
        const number = document.createElement('span');
        number.className = 'stop-marker-num';
        number.textContent = String(i + 1);
        const label = document.createElement('span');
        label.className = 'stop-marker-name';
        label.textContent = shortName(stop.name);
        element.append(photo, number, label);
        element.addEventListener('mouseenter', () => latest.current.onHover(stop.poi_id));
        element.addEventListener('mouseleave', () => latest.current.onHover(null));
        element.addEventListener('click', (event) => {
          event.stopPropagation();
          openPopupRef.current?.(stop.poi_id);
        });

        const placeId =
          stop.google_place_id ?? latest.current.lookup?.find((p) => p.poi_id === stop.poi_id)?.google_place_id;
        if (placeId) {
          void stopPhoto(placeId).then((found) => {
            if (!live || !found) return;
            const img = document.createElement('img');
            img.src = found.photo_uri;
            img.alt = '';
            photo.appendChild(img);
            if (found.author_name) {
              setCredits((all) => ({
                ...all,
                [placeId]: { day: day.day_index, name: found.author_name ?? '', uri: found.author_uri },
              }));
            }
          });
        }
        markers.push(
          new mapboxgl.Marker({ element, anchor: 'center' }).setLngLat([stop.lng, stop.lat]).addTo(instance),
        );
        placed.push({ element, day: day.day_index, id: stop.poi_id });
      });
    }
    stopMarkers.current = placed;
    return () => {
      live = false;
      markers.forEach((marker) => marker.remove());
      stopMarkers.current = [];
    };
  }, [ready, itinerary]);

  // One day in focus: its stops named, the others faded back.
  useEffect(() => {
    for (const { element, day } of stopMarkers.current) {
      element.classList.toggle('is-dim', focusedDay !== null && day !== focusedDay);
      element.classList.toggle('is-named', focusedDay !== null && day === focusedDay);
    }
  }, [focusedDay, itinerary, ready]);

  // The stop hovered in the list lifts on the map.
  useEffect(() => {
    for (const { element, id } of stopMarkers.current) {
      element.classList.toggle('is-hovered', id === hoveredId);
    }
  }, [hoveredId, itinerary, ready]);

  // Refit only when the set of places changes, not its order or hearts.
  const placesKey = (places ?? []).map((p) => p.poi_id).sort().join('|');

  // Frame the city while exploring, the plan once there is one.
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) return;
    const bounds = new mapboxgl.LngLatBounds();
    if (itinerary) {
      for (const day of itinerary.day_plans) {
        if (focusedDay !== null && day.day_index !== focusedDay) continue;
        for (const stop of day.stops) bounds.extend([stop.lng, stop.lat]);
      }
    } else {
      // Frame where the places are dense: a few suburbs at the edges would
      // otherwise zoom the whole city out to a cluster. They stay on the map.
      const box = denseBox(latest.current.places ?? []);
      if (box) {
        bounds.extend([box.west, box.south]);
        bounds.extend([box.east, box.north]);
      }
    }
    if (!bounds.isEmpty()) {
      instance.fitBounds(bounds, { padding: 70, maxZoom: 15, duration: 800 });
    }
  }, [ready, placesKey, itinerary, focusedDay]);

  // Fade the other days when one is in focus.
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) return;
    const dim = (on: number, off: number): number | ExpressionSpecification =>
      focusedDay === null ? on : ['case', ['==', ['get', 'day'], focusedDay], on, off];
    instance.setPaintProperty('routes', 'line-opacity', dim(0.9, 0.12));
    instance.setPaintProperty('routes-transit', 'line-opacity', dim(0.9, 0.12));
    instance.setPaintProperty('routes-casing', 'line-opacity', dim(0.9, 0));
    instance.setPaintProperty('route-arrows', 'icon-opacity', dim(0.95, 0));
    instance.setPaintProperty('stop-dots', 'circle-opacity', dim(1, 0.2));
    instance.setPaintProperty('stop-dots', 'circle-stroke-opacity', dim(1, 0.2));
    // Other days' names go entirely: faded pills still collide with the
    // focused day's and hide some of them.
    instance.setPaintProperty('stop-pills', 'icon-opacity', dim(1, 0));
    instance.setPaintProperty('stop-pills', 'text-opacity', dim(1, 0));
    instance.setLayoutProperty(
      'stop-pills',
      'symbol-sort-key',
      focusedDay === null ? ['get', 'n'] : ['case', ['==', ['get', 'day'], focusedDay], ['get', 'n'], 1000],
    );
  }, [ready, focusedDay]);

  // The hovered place, wherever it is, as a dark pill on top of everything.
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) return;
    const stop = itinerary?.day_plans.flatMap((d) => d.stops).find((s) => s.poi_id === hoveredId);
    const place =
      places?.find((p) => p.poi_id === hoveredId) ?? lookup?.find((p) => p.poi_id === hoveredId);
    // A stop names itself on its photo marker; the dark pill is for other places.
    const target = stop ? null : place;
    const features: Point[] = target
      ? [
          {
            type: 'Feature',
            geometry: { type: 'Point', coordinates: [target.lng, target.lat] },
            properties: { id: target.poi_id, label: target.name },
          },
        ]
      : [];
    (instance.getSource('hover') as GeoJSONSource).setData({ type: 'FeatureCollection', features });
  }, [ready, hoveredId, places, lookup, itinerary]);

  if (!MAPBOX_TOKEN) {
    return (
      <div className="map-placeholder">
        <p>
          Add a Mapbox token to <code>frontend/.env.local</code> as <code>VITE_MAPBOX_TOKEN</code>{' '}
          and restart the dev server to see the map. Planning works without it.
        </p>
      </div>
    );
  }

  // Each photographer once, for the stops on show.
  const shownCredits = Object.values(credits)
    .filter((credit) => focusedDay === null || credit.day === focusedDay)
    .filter((credit, i, all) => all.findIndex((c) => c.name === credit.name) === i);

  // A key to the colours, for the kinds of place on the map right now.
  const kinds = [
    ...new Set((places ?? []).map((p) => (p.category in CATEGORIES ? p.category : FALLBACK_CATEGORY))),
  ].sort((a, b) => Object.keys(CATEGORIES).indexOf(a) - Object.keys(CATEGORIES).indexOf(b));

  return (
    <>
      <div className="map-canvas" ref={container} />
      {planning && (places ?? []).length > 0 && (
        <button
          type="button"
          className={`map-toggle${showOthers ? ' is-on' : ''}`}
          aria-pressed={showOthers}
          onClick={() => setShowOthers((on) => !on)}
        >
          {showOthers ? 'Hide other places' : 'Show other places'}
        </button>
      )}
      {shownCredits.length > 0 && (
        <p className="map-credits">
          Photos from Google Maps by{' '}
          {shownCredits.map((credit, i) => (
            <span key={credit.name + i}>
              {i > 0 && ', '}
              {credit.uri ? (
                <a href={credit.uri} target="_blank" rel="noopener noreferrer">
                  {credit.name}
                </a>
              ) : (
                credit.name
              )}
            </span>
          ))}
        </p>
      )}
      {othersVisible && kinds.length > 1 && (
        <ul className="map-key" aria-label="Map key">
          {kinds.map((kind) => (
            <li key={kind}>
              <span className="map-key-dot" style={{ background: CATEGORIES[kind].color }} />
              {CATEGORIES[kind].label}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
