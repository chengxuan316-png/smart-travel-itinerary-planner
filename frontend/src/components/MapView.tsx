import { useEffect, useRef } from 'react';
import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';
import type { ItineraryResponse } from '../types/itinerary';
import { dayColor } from '../types/itinerary';

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN;
const MAP_STYLE = 'mapbox://styles/mapbox/light-v11';
const START_CENTER: [number, number] = [139.7671, 35.6812];

interface Props {
  itinerary: ItineraryResponse | null;
  hoveredStopId: string | null;
  focusedDay: number | null;
}

function markerElement(label: number, color: string): HTMLElement {
  const element = document.createElement('div');
  element.className = 'map-marker';
  element.style.setProperty('--day', color);
  element.textContent = String(label);
  return element;
}

export default function MapView({ itinerary, hoveredStopId, focusedDay }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<mapboxgl.Map | null>(null);
  const markers = useRef<Map<string, { marker: mapboxgl.Marker; day: number }>>(new Map());
  const layerIds = useRef<{ id: string; day: number }[]>([]);

  // Create the map once; re-creating it would throw away pan and zoom.
  useEffect(() => {
    if (!MAPBOX_TOKEN || !container.current || map.current) return;
    mapboxgl.accessToken = MAPBOX_TOKEN;
    map.current = new mapboxgl.Map({
      container: container.current,
      style: MAP_STYLE,
      center: START_CENTER,
      zoom: 11,
      attributionControl: false,
    });
    map.current.addControl(new mapboxgl.NavigationControl({ showCompass: false }), 'top-right');
    map.current.addControl(new mapboxgl.AttributionControl({ compact: true }), 'bottom-right');
    return () => {
      map.current?.remove();
      map.current = null;
    };
  }, []);

  // Redraw routes and markers whenever a new itinerary arrives.
  useEffect(() => {
    const instance = map.current;
    if (!instance) return;

    function draw() {
      if (!instance) return;
      for (const { id } of layerIds.current) {
        if (instance.getLayer(id)) instance.removeLayer(id);
        if (instance.getSource(id)) instance.removeSource(id);
      }
      layerIds.current = [];
      markers.current.forEach(({ marker }) => marker.remove());
      markers.current.clear();
      if (!itinerary) return;

      for (const day of itinerary.day_plans) {
        const color = dayColor(day.day_index);
        if (day.route_geojson) {
          const id = `day-${day.day_index}`;
          instance.addSource(id, {
            type: 'geojson',
            data: { type: 'Feature', properties: {}, geometry: day.route_geojson },
          });
          instance.addLayer({
            id,
            type: 'line',
            source: id,
            layout: { 'line-cap': 'round', 'line-join': 'round' },
            paint: { 'line-color': color, 'line-width': 4, 'line-opacity': 0.9 },
          });
          layerIds.current.push({ id, day: day.day_index });
        }
        day.stops.forEach((stop, index) => {
          const marker = new mapboxgl.Marker({ element: markerElement(index + 1, color) })
            .setLngLat([stop.lng, stop.lat])
            .setPopup(
              new mapboxgl.Popup({ offset: 18, closeButton: false }).setText(
                `Day ${day.day_index}, ${stop.arrival_time}: ${stop.name}`,
              ),
            )
            .addTo(instance);
          markers.current.set(stop.poi_id, { marker, day: day.day_index });
        });
      }
      frame(instance, itinerary, null);
    }

    if (instance.isStyleLoaded()) draw();
    else instance.once('load', draw);
  }, [itinerary]);

  // Bring one day forward: fade the rest and frame it.
  useEffect(() => {
    const instance = map.current;
    if (!instance || !itinerary || !instance.isStyleLoaded()) return;
    for (const { id, day } of layerIds.current) {
      if (instance.getLayer(id)) {
        const dim = focusedDay !== null && day !== focusedDay;
        instance.setPaintProperty(id, 'line-opacity', dim ? 0.15 : 0.9);
      }
    }
    markers.current.forEach(({ marker, day }) => {
      marker.getElement().classList.toggle('is-dim', focusedDay !== null && day !== focusedDay);
    });
    frame(instance, itinerary, focusedDay);
  }, [focusedDay, itinerary]);

  // Lift the marker the list is pointing at.
  useEffect(() => {
    markers.current.forEach(({ marker }, poiId) => {
      marker.getElement().classList.toggle('is-hovered', poiId === hoveredStopId);
    });
  }, [hoveredStopId]);

  if (!MAPBOX_TOKEN) {
    return (
      <div className="map-placeholder">
        <p>
          Add a Mapbox token to <code>frontend/.env.local</code> as <code>VITE_MAPBOX_TOKEN</code>{' '}
          and restart the dev server to see routes. The plan itself works without it.
        </p>
      </div>
    );
  }

  return <div className="map-canvas" ref={container} />;
}

function frame(instance: mapboxgl.Map, itinerary: ItineraryResponse, day: number | null) {
  const bounds = new mapboxgl.LngLatBounds();
  for (const plan of itinerary.day_plans) {
    if (day !== null && plan.day_index !== day) continue;
    for (const stop of plan.stops) bounds.extend([stop.lng, stop.lat]);
  }
  if (!bounds.isEmpty()) {
    instance.fitBounds(bounds, { padding: 80, maxZoom: 15, duration: 700 });
  }
}
