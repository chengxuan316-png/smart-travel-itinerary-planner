import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import type { Preferences, PreferenceOverrides } from '../types/itinerary';
import { BUDGETS, INTERESTS, clock, interestLabel } from '../types/itinerary';

interface Props {
  preferences: Preferences;
  onChange: (overrides: PreferenceOverrides) => void;
  disabled: boolean;
}

type Open = 'pace' | 'budget' | 'hours' | 'interest' | null;

const STARTS = [6, 7, 8, 9, 10, 11, 12].map((h) => h * 60);
const ENDS = [15, 16, 17, 18, 19, 20, 21, 22, 23, 24].map((h) => h * 60);

/**
 * What the planner understood, as chips the traveller can correct.
 * A change is sent back as an override and the trip is re-planned.
 */
export default function PreferenceChips({ preferences, onChange, disabled }: Props) {
  const [open, setOpen] = useState<Open>(null);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(null);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(null);
    }
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  function apply(overrides: PreferenceOverrides) {
    setOpen(null);
    onChange(overrides);
  }

  const interests = Object.entries(preferences.tag_weights)
    .filter(([, weight]) => weight > 0)
    .sort((a, b) => b[1] - a[1]);
  const unused = INTERESTS.filter((i) => !(i.tag in preferences.tag_weights));
  const budget = BUDGETS.find((b) => b.value === preferences.budget_tier) ?? BUDGETS[2];

  return (
    <div className="chips" ref={root} aria-label="What the planner understood">
      <Chip
        label={`${preferences.daily_intensity_cap} stops a day`}
        isOpen={open === 'pace'}
        onToggle={() => setOpen(open === 'pace' ? null : 'pace')}
        disabled={disabled}
      >
        <p className="pop-title">Stops per day</p>
        <div className="pop-row">
          {[2, 3, 4, 5, 6, 7, 8].map((n) => (
            <button
              key={n}
              type="button"
              className={`pop-pill ${n === preferences.daily_intensity_cap ? 'is-selected' : ''}`}
              onClick={() => apply({ daily_intensity_cap: n })}
            >
              {n}
            </button>
          ))}
        </div>
        <p className="pop-note">Fewer stops leave more slack for wandering.</p>
      </Chip>

      <Chip
        label={budget.label}
        isOpen={open === 'budget'}
        onToggle={() => setOpen(open === 'budget' ? null : 'budget')}
        disabled={disabled}
      >
        <p className="pop-title">Budget</p>
        <div className="pop-stack">
          {BUDGETS.map((b) => (
            <button
              key={b.value}
              type="button"
              className={`pop-option ${b.value === preferences.budget_tier ? 'is-selected' : ''}`}
              onClick={() => apply({ budget_tier: b.value })}
            >
              {b.label}
            </button>
          ))}
        </div>
      </Chip>

      <Chip
        label={`${clock(preferences.day_start_minute)}–${clock(preferences.day_end_minute)}`}
        isOpen={open === 'hours'}
        onToggle={() => setOpen(open === 'hours' ? null : 'hours')}
        disabled={disabled}
      >
        <HoursEditor
          start={preferences.day_start_minute}
          end={preferences.day_end_minute}
          onApply={(start, end) => apply({ day_start_minute: start, day_end_minute: end })}
        />
      </Chip>

      {interests.map(([tag]) => (
        <span key={tag} className="chip chip-interest">
          {interestLabel(tag)}
          <button
            type="button"
            aria-label={`Remove ${interestLabel(tag)}`}
            disabled={disabled}
            onClick={() => {
              const next = { ...preferences.tag_weights };
              delete next[tag];
              apply({ tag_weights: next });
            }}
          >
            <svg viewBox="0 0 12 12" aria-hidden="true">
              <path d="M3 3l6 6M9 3l-6 6" />
            </svg>
          </button>
        </span>
      ))}

      <Chip
        label="Add interest"
        variant="add"
        isOpen={open === 'interest'}
        onToggle={() => setOpen(open === 'interest' ? null : 'interest')}
        disabled={disabled || unused.length === 0}
      >
        <p className="pop-title">Add an interest</p>
        <div className="pop-wrap">
          {unused.map((i) => (
            <button
              key={i.tag}
              type="button"
              className="pop-pill"
              onClick={() => apply({ tag_weights: { ...preferences.tag_weights, [i.tag]: 2 } })}
            >
              {i.label}
            </button>
          ))}
        </div>
      </Chip>
    </div>
  );
}

function Chip({
  label,
  isOpen,
  onToggle,
  disabled,
  variant,
  children,
}: {
  label: string;
  isOpen: boolean;
  onToggle: () => void;
  disabled: boolean;
  variant?: 'add';
  children: ReactNode;
}) {
  return (
    <span className="chip-wrap">
      <button
        type="button"
        className={`chip ${variant === 'add' ? 'chip-add' : ''} ${isOpen ? 'is-open' : ''}`}
        aria-expanded={isOpen}
        onClick={onToggle}
        disabled={disabled}
      >
        {variant === 'add' && (
          <svg viewBox="0 0 12 12" aria-hidden="true">
            <path d="M6 2v8M2 6h8" />
          </svg>
        )}
        {label}
        {variant !== 'add' && (
          <svg className="chip-caret" viewBox="0 0 12 12" aria-hidden="true">
            <path d="M3 4.5 6 7.5 9 4.5" />
          </svg>
        )}
      </button>
      {isOpen && <div className="pop">{children}</div>}
    </span>
  );
}

function HoursEditor({
  start,
  end,
  onApply,
}: {
  start: number;
  end: number;
  onApply: (start: number, end: number) => void;
}) {
  const [from, setFrom] = useState(start);
  const [to, setTo] = useState(end);
  const valid = to > from;

  return (
    <>
      <p className="pop-title">Your day runs</p>
      <div className="pop-hours">
        <label>
          From
          <select value={from} onChange={(e) => setFrom(Number(e.target.value))}>
            {[...new Set([...STARTS, start])].sort((a, b) => a - b).map((m) => (
              <option key={m} value={m}>
                {clock(m)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Until
          <select value={to} onChange={(e) => setTo(Number(e.target.value))}>
            {[...new Set([...ENDS, end])].sort((a, b) => a - b).map((m) => (
              <option key={m} value={m}>
                {clock(m)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <button
        type="button"
        className="pop-apply"
        disabled={!valid}
        onClick={() => onApply(from, to)}
      >
        Update hours
      </button>
    </>
  );
}
