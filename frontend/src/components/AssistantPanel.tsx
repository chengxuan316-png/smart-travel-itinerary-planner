import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { assistantPrompts } from '../data/assistant';
import type { AgentStep, ItineraryResponse, PlaceSummary } from '../types/itinerary';

/** One entry in the conversation, with what the assistant did for it. */
export interface ChatEntry {
  role: 'user' | 'assistant';
  content: string;
  steps?: AgentStep[];
  /** The assistant ran out of tool rounds before finishing. */
  cutShort?: boolean;
}

interface Props {
  itinerary: ItineraryResponse;
  places: PlaceSummary[];
  entries: ChatEntry[];
  isAsking: boolean;
  error: string | null;
  onAsk: (message: string) => void;
}

/**
 * Ask for changes in words. The assistant edits the same plan the buttons
 * edit (places, bookings, hours, pace) and the planner re-solves it, so a
 * reply never describes days the planner did not build.
 */
export default function AssistantPanel({ itinerary, places, entries, isAsking, error, onAsk }: Props) {
  const prompts = useMemo(() => assistantPrompts(itinerary, places), [itinerary, places]);
  const [draft, setDraft] = useState('');
  const [open, setOpen] = useState(entries.length > 0);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [entries.length, isAsking]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || isAsking) return;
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

      {error && <p className="note note-warn">{error}</p>}

      <form className="assistant-input" onSubmit={submit}>
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder={prompts.placeholder}
          maxLength={1000}
          disabled={isAsking}
          aria-label="Message to the trip assistant"
        />
        <button type="submit" className="btn-secondary" disabled={isAsking || !draft.trim()}>
          Send
        </button>
      </form>
    </section>
  );
}
