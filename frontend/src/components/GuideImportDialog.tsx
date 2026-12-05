import { useEffect, useRef, useState } from 'react';
import { ItineraryError, readGuide } from '../api/itineraryClient';
import type { GuideMatch, GuideResponse, PlaceSummary } from '../types/itinerary';

interface Props {
  /** The city query, e.g. "Tokyo, Japan": the guide's places are looked up there. */
  city: string;
  /** True once there is a plan: places go straight into the days. */
  planning: boolean;
  known: Set<string>;
  onAdd: (picked: { place: PlaceSummary; tip: string }[]) => void;
  onClose: () => void;
}

/**
 * Paste a guide (a Xiaohongshu note, a blog post, an itinerary) or its link;
 * get the places it names, found on Google Maps, each with the guide's tip.
 * Pick which to keep and add them in one go.
 */
export default function GuideImportDialog({ city, planning, known, onAdd, onClose }: Props) {
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  const [mode, setMode] = useState<'text' | 'link'>('text');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<GuideResponse | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const field = useRef<HTMLTextAreaElement>(null);
  const cityName = city.split(',')[0];

  useEffect(() => {
    field.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  async function read() {
    setBusy(true);
    setError(null);
    try {
      const body = await readGuide(city, mode === 'text' ? { text } : { url });
      setResult(body);
      setPicked(
        new Set(
          body.matches
            .filter((m) => m.place && !m.uncertain && !known.has(m.place.poi_id))
            .map((m) => m.place?.poi_id ?? ''),
        ),
      );
    } catch (caught) {
      setError(caught instanceof ItineraryError ? caught.message : 'Could not read that guide. Try again.');
    } finally {
      setBusy(false);
    }
  }

  const found = result?.matches.filter((m): m is GuideMatch & { place: PlaceSummary } => !!m.place) ?? [];
  const missing = result?.matches.filter((m) => !m.place) ?? [];
  const chosen = found.filter((m) => picked.has(m.place.poi_id));
  const otherCity =
    result?.guide_city && !result.guide_city.toLowerCase().includes(cityName.toLowerCase())
      ? result.guide_city
      : null;

  function toggle(id: string) {
    setPicked((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog guide-dialog" role="dialog" aria-modal="true" aria-labelledby="guide-title">
        <header className="dialog-head">
          <h2 id="guide-title">Import places from a guide</h2>
          <button type="button" className="dialog-close" onClick={onClose} aria-label="Close">
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
          </button>
        </header>

        {!result ? (
          <div className="dialog-body guide-input">
            <div className="guide-modes" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'text'}
                className={mode === 'text' ? 'is-on' : ''}
                onClick={() => setMode('text')}
              >
                Paste text
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'link'}
                className={mode === 'link' ? 'is-on' : ''}
                onClick={() => setMode('link')}
              >
                Link
              </button>
            </div>
            {mode === 'text' ? (
              <textarea
                ref={field}
                className="guide-text"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={`Paste a Xiaohongshu note, a blog post or an itinerary for ${cityName}, in any language.`}
              />
            ) : (
              <>
                <input
                  className="dialog-search"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://…"
                  inputMode="url"
                />
                <p className="guide-hint">
                  Works for most blogs and articles. Xiaohongshu notes usually need a login to read,
                  so for those, copy the note's text and paste it instead.
                </p>
              </>
            )}
            {error && <p className="guide-error">{error}</p>}
          </div>
        ) : (
          <div className="dialog-body">
            <p className="guide-summary">
              {found.length} {found.length === 1 ? 'place' : 'places'} found in {cityName}
              {result.title ? `, from “${result.title}”` : ''}.
            </p>
            {otherCity && (
              <p className="guide-error">
                This guide looks like it is about {otherCity}, but your trip is to {cityName}. Only
                places in {cityName} are listed.
              </p>
            )}
            <ul className="guide-list">
              {found.map((match) => {
                const place = match.place;
                const already = known.has(place.poi_id);
                return (
                  <li key={place.poi_id}>
                    <label className={already ? 'is-known' : ''}>
                      <input
                        type="checkbox"
                        checked={already || picked.has(place.poi_id)}
                        disabled={already}
                        onChange={() => toggle(place.poi_id)}
                      />
                      <span className="guide-place">
                        <span className="place-name">{place.name}</span>
                        <span className="place-meta">
                          <span>{place.district}</span>
                          {place.rating ? <span>★ {place.rating.toFixed(1)}</span> : null}
                          {match.name !== place.name && <span>“{match.name}” in the guide</span>}
                          {already && <span>Already in your trip</span>}
                        </span>
                        {match.uncertain && (
                          <span className="guide-check">
                            Google found a place with a different name. Check it is “{match.name}” before adding.
                          </span>
                        )}
                        {match.tip && <span className="guide-tip">{match.tip}</span>}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
            {missing.length > 0 && (
              <p className="guide-missing">
                Not added: {missing.map((m) => `${m.name} (${(m.reason ?? '').toLowerCase()})`).join(', ')}
              </p>
            )}
          </div>
        )}

        <footer className="guide-foot">
          {!result ? (
            <>
              <p>Places are read by Claude and checked on Google Maps. Tips come from the guide.</p>
              <button
                type="button"
                className="guide-go"
                disabled={busy || (mode === 'text' ? text.trim().length < 10 : !url.trim())}
                onClick={read}
              >
                {busy ? 'Reading the guide…' : 'Find places'}
              </button>
            </>
          ) : (
            <>
              <button type="button" className="link" onClick={() => setResult(null)}>
                Read another guide
              </button>
              <button
                type="button"
                className="guide-go"
                disabled={chosen.length === 0}
                onClick={() => onAdd(chosen.map((m) => ({ place: m.place, tip: m.tip })))}
              >
                {planning
                  ? `Add ${chosen.length} to my days`
                  : `Save ${chosen.length} as must-sees`}
              </button>
            </>
          )}
        </footer>
      </div>
    </div>
  );
}
