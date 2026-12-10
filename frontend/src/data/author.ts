/** The name this browser goes by in shared trips, kept between visits. */
const KEY = 'itinerary-planner.author';

export function readAuthor(): string {
  try {
    return window.localStorage.getItem(KEY) ?? '';
  } catch {
    return '';
  }
}

export function writeAuthor(name: string): void {
  try {
    window.localStorage.setItem(KEY, name);
  } catch {
    // Private mode or storage off: the name lasts for this visit only.
  }
}
