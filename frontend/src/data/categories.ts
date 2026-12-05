/**
 * How each kind of place looks, everywhere it appears: card tiles, map
 * badges, map dots and the map key. One table so they cannot drift apart.
 */
export interface CategoryStyle {
  label: string;
  /** One place of this kind: "Museum", for a card or a stop. */
  one: string;
  /** Strong colour: map badge, dot and icon ink. */
  color: string;
  /** Pale wash: the card tile behind the icon. */
  tint: string;
  /** Line drawing on a 48×48 grid, stroked. */
  path: string;
}

const PIN =
  'M24 40s-12-11-12-20a12 12 0 0 1 24 0c0 9-12 20-12 20Zm0-15a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z';

export const CATEGORIES: Record<string, CategoryStyle> = {
  landmark: { label: 'Landmarks', one: 'Landmark', color: '#22272b', tint: '#e9eaeb', path: PIN },
  shrine_temple: {
    label: 'Temples & shrines',
    one: 'Temple or shrine',
    color: '#c0392b',
    tint: '#f8e3e0',
    path: 'M8 14c6 1.5 26 1.5 32 0M11 19h26M15 19v19M33 19v19M15 26h18M24 14v5',
  },
  museum: {
    label: 'Museums',
    one: 'Museum',
    color: '#3b4cc0',
    tint: '#e4e7f7',
    path: 'M8 18 24 9l16 9H8ZM11 18v16M18 18v16M30 18v16M37 18v16M8 37h32',
  },
  park: {
    label: 'Parks',
    one: 'Park or garden',
    color: '#2f7a3e',
    tint: '#e1f0e2',
    path: 'M24 38V22M24 26l-6-5M24 30l6-5M24 8c-8 0-12 7-12 12 0 4 4 7 12 7s12-3 12-7c0-5-4-12-12-12Z',
  },
  viewpoint: {
    label: 'Viewpoints',
    one: 'Viewpoint',
    color: '#1c8fd0',
    tint: '#ddeef8',
    path: 'M18 38l4-26h4l4 26M20 26h8M22 12l2-4 2 4M8 38h32',
  },
  market: {
    label: 'Markets',
    one: 'Market',
    color: '#a5730e',
    tint: '#f7ecd9',
    path: 'M8 18h32l-3-8H11l-3 8Zm0 0c0 3 3 4 5.3 4s5.4-1 5.4-4c0 3 2.7 4 5.3 4s5.3-1 5.3-4c0 3 3 4 5.4 4S40 21 40 18M11 22v16h26V22M20 38v-8h8v8',
  },
  cafe: {
    label: 'Cafés',
    one: 'Café',
    color: '#7a5236',
    tint: '#efe5dc',
    path: 'M10 18h22v8a9 9 0 0 1-9 9h-4a9 9 0 0 1-9-9v-8ZM32 20h3a4 4 0 0 1 0 8h-3M8 39h28M17 8c-1 2 1 3 0 5M23 8c-1 2 1 3 0 5',
  },
  nightlife: {
    label: 'Nightlife',
    one: 'Nightlife',
    color: '#6741d9',
    tint: '#ebe4f5',
    path: 'M12 10h24L24 24 12 10ZM24 24v13M17 38h14M30 16l3-3',
  },
  shopping: {
    label: 'Shopping',
    one: 'Shopping',
    color: '#a33ea1',
    tint: '#f5e3f4',
    path: 'M11 16h26l-2 22H13l-2-22ZM18 16v-2a6 6 0 0 1 12 0v2',
  },
  restaurant: {
    label: 'Restaurants',
    one: 'Restaurant',
    color: '#e8590c',
    tint: '#fde8dc',
    path: 'M14 8v9a5 5 0 0 0 10 0V8M19 8v32M33 40V8c-4 2-7 8-7 15h7',
  },
  waterfront: {
    label: 'Waterfront',
    one: 'Waterfront',
    color: '#0b9aa8',
    tint: '#dcf2f4',
    path: 'M6 24c3-3 6-3 9 0s6 3 9 0 6-3 9 0 6 3 9 0M6 33c3-3 6-3 9 0s6 3 9 0 6-3 9 0 6 3 9 0M24 8v8M16 11l3 5M32 11l-3 5',
  },
  theatre: {
    label: 'Shows',
    one: 'Show venue',
    color: '#c2255c',
    tint: '#fae1ea',
    path: 'M8 15h32v6a3 3 0 0 0 0 6v6H8v-6a3 3 0 0 0 0-6v-6ZM19 15v18M25 21h8M25 27h6',
  },
  family: {
    label: 'Family fun',
    one: 'Family fun',
    color: '#12b886',
    tint: '#dcf5ec',
    path: 'M24 30c-6 0-10-6-10-12a10 10 0 0 1 20 0c0 6-4 12-10 12Zm-2 0h4l-2 3-2-3Zm2 3c0 4-5 3-5 8',
  },
  attraction: { label: 'Attractions', one: 'Attraction', color: '#7a8086', tint: '#efefef', path: PIN },
};

export const FALLBACK_CATEGORY = 'attraction';

export function categoryStyle(category: string): CategoryStyle {
  return CATEGORIES[category] ?? CATEGORIES[FALLBACK_CATEGORY];
}
