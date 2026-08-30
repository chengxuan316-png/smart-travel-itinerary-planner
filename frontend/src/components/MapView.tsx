import { useEffect, useRef } from 'react';
import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';
import type { ItineraryResponse } from '../types/itinerary';
import { dayColor } from '../types/itinerary';

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN;
const MAP_STYLE = 'mapbox://styles/mapbox/light-v11';
const TOKYO_CENTER: [number, number] = [139.7671, 35.6812];

interface Props {
  itinerary: ItineraryResponse | null;
  hoveredStopId: string | null;
}

function markerElement(label: number, color: string): HTMLElement {
  const element = document.createElement('div');
  element.className = 'map-marker';
  element.style.background = color;
  element.textContent = String(label);
  return element;
}

export default function MapView({ itinerary, hoveredStopId }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<mapboxgl.Map | null>(null);
  const markers = useRef<Map<string, mapboxgl.Marker>>(new Map());
  const layerIds = useRef<string[]>([]);

  // Create the map once. Re-creating it on every itinerary change would
  // throw away the user's pan and zoom.
  useEffect(() => {
    if (!MAPBOX_TOKEN || !container.current || map.current) return;

    mapboxgl.accessToken = MAPBOX_TOKEN;
    map.current = new mapboxgl.Map({
      container: container.current,
      style: MAP_STYLE,
      center: TOKYO_CENTER,
      zoom: 11,
    });
    map.current.addControl(new mapboxgl.NavigationControl(), 'top-right');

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

      for (const id of layerIds.current) {
        if (instance.getLayer(id)) instance.removeLayer(id);
        if (instance.getSource(id)) instance.removeSource(id);
      }
      layerIds.current = [];

      markers.current.forEach((marker) => marker.remove());
      markers.current.clear();

      if (!itinerary) return;

      const bounds = new mapboxgl.LngLatBounds();

      for (const day of itinerary.day_plans) {
        const color = dayColor(day.day_index);

        if (day.route_geojson) {
          const id = `day-${day.day_index}`;
          instance.addSource(id, {
            type: 'geojson',
            data: {
              type: 'Feature',
              properties: {},
              geometry: day.route_geojson,
            },
          });
          instance.addLayer({
            id,
            type: 'line',
            source: id,
            layout: { 'line-cap': 'round', 'line-join': 'round' },
            paint: { 'line-color': color, 'line-width': 3, 'line-opacity': 0.85 },
          });
          layerIds.current.push(id);
        }

        for (const stop of day.stops) {
          const marker = new mapboxgl.Marker({
            element: markerElement(stop.order_index + 1, color),
          })
            .setLngLat([stop.lng, stop.lat])
            .setPopup(
              new mapboxgl.Popup({ offset: 16 }).setText(
                `Day ${day.day_index} · ${stop.name}`,
              ),
            )
            .addTo(instance);

          markers.current.set(stop.poi_id, marker);
          bounds.extend([stop.lng, stop.lat]);
        }
      }

      if (!bounds.isEmpty()) {
        instance.fitBounds(bounds, { padding: 70, maxZoom: 14, duration: 600 });
      }
    }

    // Sources cannot be added before the style finishes loading.
    if (instance.isStyleLoaded()) {
      draw();
    } else {
      instance.once('load', draw);
    }
  }, [itinerary]);

  // Lift the marker the sidebar is pointing at.
  useEffect(() => {
    markers.current.forEach((marker, poiId) => {
      marker.getElement().classList.toggle('is-hovered', poiId === hoveredStopId);
    });
  }, [hoveredStopId]);

  if (!MAPBOX_TOKEN) {
    return (
      <div className="map-placeholder">
        <p>
          Add a Mapbox token to <code>frontend/.env.local</code> as{' '}
          <code>VITE_MAPBOX_TOKEN</code> and restart the dev server to see routes
          on the map. The itinerary itself is solved without it.
        </p>
      </div>
    );
  }

  return <div className="map-canvas" ref={container} />;
}
