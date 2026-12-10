/**
 * The destinations the location menus offer, continent → country or region → city.
 *
 * Tokyo is planned from the curated dataset; every other city needs live
 * place data on the server (GOOGLE_PLACES_API_KEY). Cities are sent as
 * "City, Country" so a live search is never ambiguous.
 */

export interface Country {
  name: string;
  cities: string[];
}

export interface Continent {
  name: string;
  countries: Country[];
}

export const CONTINENTS: Continent[] = [
  {
    name: 'Asia',
    countries: [
      { name: 'Japan', cities: ['Tokyo', 'Kyoto', 'Osaka', 'Nara', 'Sapporo', 'Fukuoka', 'Hiroshima', 'Yokohama'] },
      { name: 'China', cities: ['Beijing', 'Shanghai', 'Guangzhou', 'Chengdu', "Xi'an", 'Hangzhou'] },
      { name: 'South Korea', cities: ['Seoul', 'Busan'] },
      { name: 'Hong Kong', cities: ['Hong Kong'] },
      { name: 'Taiwan', cities: ['Taipei'] },
      { name: 'Thailand', cities: ['Bangkok', 'Chiang Mai', 'Phuket'] },
      { name: 'Vietnam', cities: ['Hanoi', 'Ho Chi Minh City'] },
      { name: 'Singapore', cities: ['Singapore'] },
      { name: 'Malaysia', cities: ['Kuala Lumpur'] },
      { name: 'Indonesia', cities: ['Bali'] },
      { name: 'United Arab Emirates', cities: ['Dubai'] },
      { name: 'Turkey', cities: ['Istanbul'] },
    ],
  },
  {
    name: 'Europe',
    countries: [
      { name: 'France', cities: ['Paris', 'Nice', 'Lyon'] },
      { name: 'United Kingdom', cities: ['London', 'Edinburgh'] },
      { name: 'Italy', cities: ['Rome', 'Florence', 'Venice', 'Milan'] },
      { name: 'Spain', cities: ['Barcelona', 'Madrid', 'Seville'] },
      { name: 'Portugal', cities: ['Lisbon', 'Porto'] },
      { name: 'Netherlands', cities: ['Amsterdam'] },
      { name: 'Germany', cities: ['Berlin', 'Munich'] },
      { name: 'Czechia', cities: ['Prague'] },
      { name: 'Austria', cities: ['Vienna'] },
      { name: 'Greece', cities: ['Athens'] },
    ],
  },
  {
    name: 'North America',
    countries: [
      { name: 'United States', cities: ['New York', 'San Francisco', 'Los Angeles', 'Chicago'] },
      { name: 'Canada', cities: ['Toronto', 'Vancouver'] },
      { name: 'Mexico', cities: ['Mexico City'] },
    ],
  },
  {
    name: 'South America',
    countries: [
      { name: 'Argentina', cities: ['Buenos Aires'] },
      { name: 'Peru', cities: ['Lima', 'Cusco'] },
      { name: 'Brazil', cities: ['Rio de Janeiro'] },
    ],
  },
  {
    name: 'Oceania',
    countries: [
      { name: 'Australia', cities: ['Sydney', 'Melbourne'] },
      { name: 'New Zealand', cities: ['Auckland', 'Queenstown'] },
    ],
  },
  {
    name: 'Africa',
    countries: [
      { name: 'Morocco', cities: ['Marrakech'] },
      { name: 'South Africa', cities: ['Cape Town'] },
      { name: 'Egypt', cities: ['Cairo'] },
    ],
  },
];

export interface Place {
  continent: string;
  country: string;
  city: string;
}

/** What the server is sent: the city with its country, unless they match. */
export function placeQuery(place: Place): string {
  return place.city === place.country ? place.city : `${place.city}, ${place.country}`;
}

export const DEFAULT_PLACE: Place = { continent: 'Asia', country: 'Japan', city: 'Tokyo' };

/** Six to start from on the home screen; the location menus have the rest. */
export const FEATURED: Place[] = [
  { continent: 'Asia', country: 'Japan', city: 'Tokyo' },
  { continent: 'Asia', country: 'Japan', city: 'Kyoto' },
  { continent: 'Europe', country: 'France', city: 'Paris' },
  { continent: 'Europe', country: 'Spain', city: 'Barcelona' },
  { continent: 'North America', country: 'United States', city: 'New York' },
  { continent: 'Oceania', country: 'Australia', city: 'Sydney' },
];

/** The place a shared trip's "City, Country" names, from the menus if it is there. */
export function placeFromQuery(query: string): Place {
  const [city, country] = query.split(',').map((part) => part.trim());
  for (const continent of CONTINENTS) {
    for (const each of continent.countries) {
      if (each.cities.includes(city) && (!country || each.name === country)) {
        return { continent: continent.name, country: each.name, city };
      }
    }
  }
  return { continent: '', country: country || city, city };
}
