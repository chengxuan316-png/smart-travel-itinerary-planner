import type { ItineraryResponse } from '../types/itinerary';

export function downloadItinerary(itinerary: ItineraryResponse) {
  const city = itinerary.meta.poi_city || itinerary.preferences.city;
  const lines = [city, `${itinerary.day_plans.length}-day itinerary`];

  for (const day of itinerary.day_plans) {
    const label = day.route_title || day.district_label;
    lines.push('', `Day ${day.day_index}${label ? ' — ' + label : ''}`);
    if (!day.stops.length) lines.push('No scheduled stops.');
    for (const stop of day.stops) {
      lines.push(`${stop.arrival_time}–${stop.departure_time}  ${stop.name}${stop.booked ? ' (booked)' : ''}`);
    }
    for (const note of day.notes ?? []) lines.push(note);
  }

  const url = URL.createObjectURL(new Blob([lines.join('\n') + '\n'], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = (city.replace(/[^\p{L}\p{N}_-]+/gu, '-').slice(0, 80) || 'trip') + '-itinerary.txt';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
