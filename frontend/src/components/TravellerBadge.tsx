import { travellerColor } from '../types/itinerary';

/** A traveller's initial in their colour: who a stop is for, at a glance. */
export default function TravellerBadge({ name }: { name: string }) {
  return (
    <span className="traveller-badge" style={{ background: travellerColor(name) }} title={name}>
      {name === 'You' ? 'You' : name.slice(0, 1).toUpperCase()}
    </span>
  );
}

