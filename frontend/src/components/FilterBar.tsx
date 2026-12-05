import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import type { Choices } from '../types/itinerary';
import { BUDGETS, INTEREST_GROUPS, INTEREST_HINTS, INTERESTS, PACES, clock } from '../types/itinerary';

interface Props {
  choices: Choices;
  onChange: (choices: Choices) => void;
  disabled: boolean;
  /** Places per interest in this city; interests with none are hidden. */
  counts: Record<string, number> | null;
}

type Open = 'budget' | 'hours' | 'more' | null;

/** Shown as toggles in the row; the rest live under "More interests". */
const INLINE = ['shrine_temple', 'cafe', 'museum', 'park', 'food', 'nightlife'];

const STARTS = [6, 7, 8, 9, 10, 11, 12].map((h) => h * 60);
const ENDS = [15, 16, 17, 18, 19, 20, 21, 22, 23, 24].map((h) => h * 60);

/**
 * The trip's shape, set by tapping rather than typing: pace, budget, day
 * hours and interests. Before planning these are just choices; after, each
 * change re-plans.
 */
export default function FilterBar({ choices, onChange, disabled, counts }: Props) {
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

  function set(change: Partial<Choices>) {
    onChange({ ...choices, ...change });
  }

  function toggleInterest(tag: string) {
    const has = choices.interests.includes(tag);
    set({
      interests: has ? choices.interests.filter((t) => t !== tag) : [...choices.interests, tag],
    });
  }

  // An interest the city has nothing for would only lead to an empty list.
  const offered = INTERESTS.filter(
    (i) => !counts || (counts[i.tag] ?? 0) > 0 || choices.interests.includes(i.tag),
  );
  const inline = offered.filter(
    (i) => INLINE.includes(i.tag) || choices.interests.includes(i.tag),
  );
  const more = offered.filter((i) => !inline.includes(i));
  const budget = BUDGETS.find((b) => b.value === choices.budget) ?? BUDGETS[2];
  const customPace = !PACES.some((p) => p.cap === choices.cap);

  return (
    <div className="filters" ref={root}>
      <div className="pace" role="radiogroup" aria-label="Pace">
        {PACES.map((pace) => (
          <button
            key={pace.value}
            type="button"
            role="radio"
            aria-checked={choices.cap === pace.cap}
            className={choices.cap === pace.cap ? 'is-selected' : ''}
            onClick={() => set({ cap: pace.cap })}
            disabled={disabled}
            title={`${pace.cap} stops a day`}
          >
            {pace.label}
          </button>
        ))}
        {customPace && (
          <button type="button" role="radio" aria-checked className="is-selected" disabled>
            {choices.cap} a day
          </button>
        )}
      </div>

      <Popover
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
              className={`pop-option ${b.value === choices.budget ? 'is-selected' : ''}`}
              onClick={() => {
                setOpen(null);
                set({ budget: b.value });
              }}
            >
              {b.label}
            </button>
          ))}
        </div>
      </Popover>

      <Popover
        label={`${clock(choices.dayStart)}–${clock(choices.dayEnd)}`}
        isOpen={open === 'hours'}
        onToggle={() => setOpen(open === 'hours' ? null : 'hours')}
        disabled={disabled}
      >
        <HoursEditor
          start={choices.dayStart}
          end={choices.dayEnd}
          onApply={(dayStart, dayEnd) => {
            setOpen(null);
            set({ dayStart, dayEnd });
          }}
        />
      </Popover>

      <span className="filters-rule" aria-hidden="true" />

      {inline.map((interest) => {
        const on = choices.interests.includes(interest.tag);
        return (
          <button
            key={interest.tag}
            type="button"
            className={`chip chip-toggle ${on ? 'is-on' : ''}`}
            aria-pressed={on}
            onClick={() => toggleInterest(interest.tag)}
            disabled={disabled}
          >
            {on && (
              <svg viewBox="0 0 12 12" aria-hidden="true">
                <path d="M2.5 6.2 5 8.5l4.5-5" />
              </svg>
            )}
            {interest.label}
          </button>
        );
      })}

      {more.length > 0 && (
        <Popover
          label="More interests"
          variant="add"
          isOpen={open === 'more'}
          onToggle={() => setOpen(open === 'more' ? null : 'more')}
          disabled={disabled}
        >
          <p className="pop-title">Add an interest</p>
          {INTEREST_GROUPS.map((group) => {
            const items = more.filter((i) => i.group === group);
            if (items.length === 0) return null;
            return (
              <div key={group} className="pop-group">
                <p className="pop-group-title">{group}</p>
                <div className="pop-wrap">
                  {items.map((i) => (
                    <button
                      key={i.tag}
                      type="button"
                      className="pop-pill"
                      title={INTEREST_HINTS[i.tag]}
                      onClick={() => {
                        setOpen(null);
                        toggleInterest(i.tag);
                      }}
                    >
                      {i.label}
                      {counts && <span className="pop-count">{counts[i.tag] ?? 0}</span>}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </Popover>
      )}
    </div>
  );
}

function Popover({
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
  const pop = useRef<HTMLDivElement>(null);
  const [alignRight, setAlignRight] = useState(false);

  // Open toward whichever side has room, so a chip near the right edge
  // does not push its menu off screen.
  useLayoutEffect(() => {
    if (!isOpen) {
      setAlignRight(false);
      return;
    }
    const box = pop.current?.getBoundingClientRect();
    if (box && box.right > window.innerWidth - 12) setAlignRight(true);
  }, [isOpen]);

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
      {isOpen && (
        <div ref={pop} className={`pop ${alignRight ? 'is-right' : ''}`}>
          {children}
        </div>
      )}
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
        disabled={to <= from}
        onClick={() => onApply(from, to)}
      >
        Update hours
      </button>
    </>
  );
}
