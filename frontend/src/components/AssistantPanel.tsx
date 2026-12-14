import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import TripExtras from './TripExtras';
import { assistantPrompts } from '../data/assistant';
import type { AgentStep, ItineraryResponse, PlaceSummary } from '../types/itinerary';

/** One entry in the conversation, with what the assistant did for it. */
export interface ChatEntry {
  /** Stable across updates, so a reply can be found again after awaits. */
  id?: number;
  role: 'user' | 'assistant';
  content: string;
  sources?: {title:string; source:string; checked:string}[];
  steps?: AgentStep[];
  /** The assistant ran out of tool rounds before finishing. */
  cutShort?: boolean;
  usage?: string;
  undo?: 'ready' | 'pending' | 'done';
  /** What the change does to the days. */
  impact?: string[];
  /** Parts of the assistant's change that gave way to edits made meanwhile. */
  conflicts?: string[];
  /** A what-if, and whether the traveller used it. */
  preview?: 'open' | 'applied' | 'dismissed' | 'applying';
}

interface Props {
  itinerary: ItineraryResponse;
  places: PlaceSummary[];
  entries: ChatEntry[];
  isAsking: boolean;
  error: string | null;
  /** When the model key's rate limit lets the next message through (ms since epoch), if it is limited. */
  retryAt: number | null;
  /** The wait is over: the page can drop the rate-limit message. */
  onRetryReady: () => void;
  calendar?: {start_date: string | null; rainy_days: number[]};
  onAsk: (message: string, settings?: {start_date: string | null; rainy_days: number[]}) => void;
  /** Use a what-if (by its entry's id), or set it aside. */
  onApplyPreview: (id: number) => void;
  onDismissPreview: (id: number) => void;
  onUndo: (id: number) => void;
}

/**
 * Ask for changes in words. The assistant edits the same plan the buttons
 * edit (places, bookings, hours, pace) and the planner re-solves it, so a
 * reply never describes days the planner did not build.
 */
export default function AssistantPanel({
  itinerary,
  places,
  entries,
  isAsking,
  error,
  retryAt,
  onRetryReady,
  onAsk, calendar,
  onApplyPreview,
  onDismissPreview, onUndo,
}: Props) {
  const prompts = useMemo(() => assistantPrompts(itinerary, places), [itinerary, places]);
  const [draft, setDraft] = useState('');
  const [open, setOpen] = useState(entries.length > 0);
  const listRef = useRef<HTMLDivElement>(null);
  const waitSeconds = useCountdown(retryAt, onRetryReady);
  const waiting = waitSeconds > 0;

  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [entries.length, isAsking]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || isAsking || waiting) return;
    setDraft('');
    onAsk(message);
  }

  if (!open) {
    return (
      <button type="button" className="assistant-open" onClick={() => setOpen(true)}>
        Ask the assistant to change the plan
      </button>
    );
  }

  return (
    <section className="assistant" aria-label="Trip assistant">
      <header className="assistant-head">
        <h3>Trip assistant</h3>
        <button type="button" className="link" onClick={() => setOpen(false)}>
          Hide
        </button>
      </header>

      {calendar && (
        <details style={{padding:'8px 14px',fontSize:'0.87rem'}}>
          <summary style={{cursor:'pointer'}}>Dates &amp; rainy days</summary>
          <form key={JSON.stringify(calendar)} style={{display:'grid',gap:10,marginTop:10}}
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              const start_date = String(data.get('start') || '') || null;
              const rainy_days = data.getAll('rain').map(Number);
              // Reopening a dismissed preview must show the committed dates.
              event.currentTarget.reset();
              event.currentTarget.closest('details')?.removeAttribute('open');
              onAsk('Preview dates and rainy days', { start_date, rainy_days });
            }}>
            <label>Trip starts <input type="date" name="start" defaultValue={calendar.start_date ?? ''} /></label>
            <div>Prefer indoor stops on</div>
            <div style={{display:'flex',gap:12,flexWrap:'wrap'}}>
              {itinerary.day_plans.map(d => (
                <label key={d.day_index}><input type="checkbox" name="rain" value={d.day_index}
                  defaultChecked={calendar.rainy_days.includes(d.day_index)} /> Day {d.day_index}</label>
              ))}
            </div>
            <button type="submit" className="btn-secondary" disabled={isAsking}>Preview changes</button>
          </form>
        </details>
      )}
      {calendar && <TripExtras key={JSON.stringify(calendar)} calendar={calendar} itinerary={itinerary}
        busy={isAsking} preview={onAsk} />}
      <div className="assistant-log" ref={listRef} aria-live="polite">
        {entries.length === 0 && (
          <div className="assistant-suggestions">
            {prompts.chips.map((text) => (
              <button key={text} type="button" className="chip" onClick={() => onAsk(text)} disabled={isAsking}>
                {text}
              </button>
            ))}
          </div>
        )}
        {entries.map((entry, index) => (
          <div key={index} className={`assistant-msg assistant-msg-${entry.role}`}>
            <p>{entry.content}</p>
            {entry.sources?.map((item, n) => (
              <small key={n} style={{display:'block'}}>
                <a target="_blank" rel="noopener noreferrer" href={item.source}>
                  [{n+1}] {item.title}
                </a> · {item.checked}
              </small>
            ))}
            {entry.impact && entry.impact.length > 0 && (
              <div className={`assistant-impact ${entry.preview ? 'is-preview' : ''}`}>
                <p className="assistant-impact-title">
                  {entry.preview ? 'If you make this change' : 'What changed'}
                </p>
                <ul>
                  {entry.impact.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
                {entry.preview === 'open' && (
                  <div className="assistant-impact-actions">
                    <button
                      type="button"
                      className="btn-small is-primary"
                      onClick={() => entry.id !== undefined && onApplyPreview(entry.id)}
                      disabled={isAsking}
                    >
                      Use this plan
                    </button>
                    <button type="button" className="link" onClick={() => entry.id !== undefined && onDismissPreview(entry.id)}>
                      Keep the current plan
                    </button>
                  </div>
                )}
                {entry.preview === 'applying' && <p className="assistant-impact-state">Applying…</p>}
                {entry.preview === 'applied' && entry.undo !== 'done' && <p className="assistant-impact-state">Used.</p>}
                {entry.preview === 'dismissed' && <p className="assistant-impact-state">Kept the current plan.</p>}
              </div>
            )}
            {entry.undo === 'done' && <p role="status">Change undone.</p>}
            {entry.undo && entry.undo !== 'done' && <button type="button" className="link"
              disabled={isAsking || entry.undo === 'pending'} onClick={() => entry.id !== undefined && onUndo(entry.id)}>
              {entry.undo === 'pending' ? 'Undoing…' : 'Undo this change'}
            </button>}
            {entry.usage && <small style={{display:'block',marginTop:6}}>{entry.usage}</small>}
            {entry.conflicts && entry.conflicts.length > 0 && (
              <ul className="assistant-conflicts">
                {entry.conflicts.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            )}
            {entry.steps && entry.steps.length > 0 && (
              <details className="assistant-steps">
                <summary>
                  {entry.steps.length} step{entry.steps.length === 1 ? '' : 's'}
                  {entry.cutShort ? ' · stopped at the step limit' : ''}
                </summary>
                <ol>
                  {entry.steps.map((step, i) => (
                    <li key={i} className={step.ok ? '' : 'is-failed'}>
                      <code>{step.tool}</code> {step.summary}
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </div>
        ))}
        {isAsking && <p className="assistant-thinking">Working on it…</p>}
      </div>

      {waiting ? (
        <p className="note note-warn" role="status">
          The assistant is busy right now. You can send again in {waitSeconds} s.
        </p>
      ) : (
        error && <p className="note note-warn">{error}</p>
      )}

      <form className="assistant-input" onSubmit={submit}>
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder={prompts.placeholder}
          maxLength={1000}
          disabled={isAsking}
          aria-label="Message to the trip assistant"
        />
        <button type="submit" className="btn-secondary" disabled={isAsking || waiting || !draft.trim()}>
          {waiting ? `Wait ${waitSeconds} s` : 'Send'}
        </button>
      </form>
    </section>
  );
}

/** Whole seconds left until `until`, ticking down; calls `onDone` once it reaches zero. */
function useCountdown(until: number | null, onDone: () => void): number {
  const left = () => (until === null ? 0 : Math.max(0, Math.ceil((until - Date.now()) / 1000)));
  const [seconds, setSeconds] = useState(left);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    setSeconds(left());
    if (until === null) return;
    const timer = window.setInterval(() => {
      const remaining = left();
      setSeconds(remaining);
      if (remaining === 0) {
        window.clearInterval(timer);
        done.current();
      }
    }, 250);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [until]);

  return seconds;
}
