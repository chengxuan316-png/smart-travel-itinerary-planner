import { useState } from 'react';
import type { FormEvent } from 'react';
import type { Companion, PlaceSummary, TravellerTally } from '../types/itinerary';
import { INTERESTS, PACES } from '../types/itinerary';
import TravellerBadge from './TravellerBadge';

interface Props {
  companions: Companion[];
  tallies: TravellerTally[];
  notes: string[];
  /** The city's places, to pick must-sees and places to skip from. */
  places: PlaceSummary[];
  isBusy: boolean;
  onChange: (next: Companion[]) => void;
}

/** Tokyo's reviewed places say how much walking each takes; elsewhere this has no effect. */
const WALKING: { label: string; value: Companion['walking'] }[] = [
  { label: 'Any', value: null },
  { label: 'Some', value: 'medium' },
  { label: 'Little', value: 'low' },
];

const EMPTY: Companion = { name: '', interests: [], stops_per_day: null, must_visit: [], avoid: [] };

/**
 * Who is coming, and what each of them wants. The planner blends everyone's
 * interests (each person counts the same however many they tick), plans
 * every must-see, leaves out what someone would rather skip, and goes at the
 * slowest pace. The tallies show whether that came out fair.
 */
export default function CompanionsPanel({ companions, tallies, notes, places, isBusy, onChange }: Props) {
  const [editing, setEditing] = useState<number | 'new' | null>(null);
  const tallyFor = (name: string) => tallies.find((t) => t.name === name);
  const you = tallyFor('You');

  return (
    <section className="companions" aria-label="Travelling with">
      <div className="companions-row">
        <span className="companions-label">Travelling with</span>
        {companions.length === 0 && <span className="companions-none">just you</span>}
        {companions.map((companion, index) => (
          <button
            key={companion.name}
            type="button"
            className={`companion-chip ${editing === index ? 'is-open' : ''}`}
            onClick={() => setEditing(editing === index ? null : index)}
            disabled={isBusy}
          >
            <TravellerBadge name={companion.name} />
            {companion.name}
            <TallyText tally={tallyFor(companion.name)} />
          </button>
        ))}
        <button
          type="button"
          className="btn-small"
          onClick={() => setEditing(editing === 'new' ? null : 'new')}
          disabled={isBusy || companions.length >= 8}
        >
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M8 3v10M3 8h10" />
          </svg>
          Add someone
        </button>
      </div>

      {companions.length > 0 && you && (
        <p className="companions-you">
          <TravellerBadge name="You" /> <TallyText tally={you} />
        </p>
      )}

      {notes.length > 0 && (
        <ul className="companions-notes">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}

      {editing !== null && (
        <CompanionEditor
          key={editing}
          initial={editing === 'new' ? EMPTY : companions[editing]}
          isNew={editing === 'new'}
          taken={companions.filter((_, i) => i !== editing).map((c) => c.name.toLowerCase())}
          places={places}
          isBusy={isBusy}
          onSave={(saved) => {
            onChange(
              editing === 'new' ? [...companions, saved] : companions.map((c, i) => (i === editing ? saved : c)),
            );
            setEditing(null);
          }}
          onRemove={
            editing === 'new'
              ? undefined
              : () => {
                  onChange(companions.filter((_, i) => i !== editing));
                  setEditing(null);
                }
          }
          onCancel={() => setEditing(null)}
        />
      )}
    </section>
  );
}

function TallyText({ tally }: { tally: TravellerTally | undefined }) {
  if (!tally) return null;
  if (tally.is_you && tally.stops_for_them === 0 && tally.must_visit_total === 0) {
    // Nothing picked yet, so nothing to count: not an unfair plan.
    return <span className="companion-tally">pick interests above or save places to be counted too</span>;
  }
  const missing = tally.must_visit_total - tally.must_visit_placed;
  return (
    <span className={`companion-tally ${missing > 0 ? 'is-short' : ''}`}>
      {tally.stops_for_them} {tally.stops_for_them === 1 ? 'stop' : 'stops'} for {tally.is_you ? 'you' : 'them'}
      {tally.must_visit_total > 0 && `, ${tally.must_visit_placed} of ${tally.must_visit_total} must-sees`}
    </span>
  );
}

function CompanionEditor({
  initial,
  isNew,
  taken,
  places,
  isBusy,
  onSave,
  onRemove,
  onCancel,
}: {
  initial: Companion;
  isNew: boolean;
  taken: string[];
  places: PlaceSummary[];
  isBusy: boolean;
  onSave: (companion: Companion) => void;
  onRemove?: () => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<Companion>(initial);
  const name = draft.name.trim();
  const clash = taken.includes(name.toLowerCase()) || name.toLowerCase() === 'you';
  const byId = new Map(places.map((p) => [p.poi_id, p]));

  function toggleInterest(tag: string) {
    setDraft((d) => ({
      ...d,
      interests: d.interests.includes(tag) ? d.interests.filter((t) => t !== tag) : [...d.interests, tag],
    }));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!name || clash) return;
    onSave({ ...draft, name });
  }

  return (
    <form className="companion-editor" onSubmit={submit}>
      <label className="companion-field">
        <span>Name</span>
        <input
          value={draft.name}
          onChange={(event) => setDraft((d) => ({ ...d, name: event.target.value }))}
          maxLength={40}
          placeholder="e.g. Mum, Alex"
          autoFocus={isNew}
        />
      </label>
      {clash && <p className="note note-warn">Someone in the group already has that name.</p>}

      <fieldset className="companion-field">
        <legend>Likes</legend>
        <div className="companion-interests">
          {INTERESTS.map((interest) => (
            <button
              key={interest.tag}
              type="button"
              className={`chip ${draft.interests.includes(interest.tag) ? 'is-on' : ''}`}
              aria-pressed={draft.interests.includes(interest.tag)}
              onClick={() => toggleInterest(interest.tag)}
            >
              {interest.label}
            </button>
          ))}
        </div>
      </fieldset>

      <fieldset className="companion-field">
        <legend>Pace</legend>
        <div className="companion-pace" role="radiogroup">
          {[{ label: 'Any', cap: null as number | null }, ...PACES.map((p) => ({ label: p.label, cap: p.cap }))].map(
            (pace) => (
              <button
                key={pace.label}
                type="button"
                role="radio"
                aria-checked={draft.stops_per_day === pace.cap}
                className={draft.stops_per_day === pace.cap ? 'is-selected' : ''}
                onClick={() => setDraft((d) => ({ ...d, stops_per_day: pace.cap }))}
              >
                {pace.label}
              </button>
            ),
          )}
        </div>
      </fieldset>

      <fieldset className="companion-field">
        <legend>Walking</legend>
        <div className="companion-pace" role="radiogroup">
          {WALKING.map((option) => (
            <button
              key={option.label}
              type="button"
              role="radio"
              aria-checked={(draft.walking ?? null) === option.value}
              className={(draft.walking ?? null) === option.value ? 'is-selected' : ''}
              onClick={() => setDraft((d) => ({ ...d, walking: option.value }))}
            >
              {option.label}
            </button>
          ))}
        </div>
      </fieldset>

      <PlacePicker
        label="Must see"
        chosen={draft.must_visit}
        places={places}
        byId={byId}
        onChange={(must_visit) =>
          setDraft((d) => ({ ...d, must_visit, avoid: d.avoid.filter((id) => !must_visit.includes(id)) }))
        }
      />
      <PlacePicker
        label="Rather skip"
        chosen={draft.avoid}
        places={places}
        byId={byId}
        onChange={(avoid) =>
          setDraft((d) => ({ ...d, avoid, must_visit: d.must_visit.filter((id) => !avoid.includes(id)) }))
        }
      />

      <div className="companion-actions">
        <button type="submit" className="btn-secondary" disabled={isBusy || !name || clash}>
          {isNew ? 'Add to the trip' : 'Save'}
        </button>
        <button type="button" className="link" onClick={onCancel}>
          Cancel
        </button>
        {onRemove && (
          <button type="button" className="link companion-remove" onClick={onRemove} disabled={isBusy}>
            Remove from the group
          </button>
        )}
      </div>
    </form>
  );
}

function PlacePicker({
  label,
  chosen,
  places,
  byId,
  onChange,
}: {
  label: string;
  chosen: string[];
  places: PlaceSummary[];
  byId: Map<string, PlaceSummary>;
  onChange: (next: string[]) => void;
}) {
  const [query, setQuery] = useState('');
  const needle = query.trim().toLowerCase();
  const matches = needle
    ? places.filter((p) => !chosen.includes(p.poi_id) && p.name.toLowerCase().includes(needle)).slice(0, 6)
    : [];

  return (
    <div className="companion-field">
      <span>{label}</span>
      {chosen.length > 0 && (
        <ul className="companion-places">
          {chosen.map((id) => (
            <li key={id}>
              {byId.get(id)?.name ?? id}
              <button
                type="button"
                aria-label={`Take ${byId.get(id)?.name ?? id} off`}
                onClick={() => onChange(chosen.filter((c) => c !== id))}
              >
                <svg viewBox="0 0 12 12" aria-hidden="true">
                  <path d="M3 3l6 6M9 3l-6 6" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}
      <input
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search this city's places"
        aria-label={`${label}: search places`}
      />
      {matches.length > 0 && (
        <ul className="companion-matches">
          {matches.map((place) => (
            <li key={place.poi_id}>
              <button
                type="button"
                onClick={() => {
                  onChange([...chosen, place.poi_id]);
                  setQuery('');
                }}
              >
                {place.name}
                <span>{place.district}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
