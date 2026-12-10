import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { AgentStep } from '../types/itinerary';

/** One entry in the conversation, with what the assistant did for it. */
export interface ChatEntry {
  role: 'user' | 'assistant';
  content: string;
  steps?: AgentStep[];
  /** The assistant ran out of tool rounds before finishing. */
  cutShort?: boolean;
}

interface Props {
  entries: ChatEntry[];
  isAsking: boolean;
  error: string | null;
  onAsk: (message: string) => void;
}

const SUGGESTIONS = [
  'Make day 1 lighter',
  'We have tickets for Skytree at 15:00 on day 2',
  'Start every day at 10:00',
];

/**
 * Ask for changes in words. The assistant edits the same plan the buttons
 * edit (places, bookings, hours, pace) and the planner re-solves it, so a
 * reply never describes days the planner did not build.
 */
export default function AssistantPanel({ entries, isAsking, error, onAsk }: Props) {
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
            {SUGGESTIONS.map((text) => (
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
          placeholder="e.g. 第二天轻松点，晚上想去涩谷"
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
