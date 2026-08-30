import { useState } from 'react';
import type { FormEvent } from 'react';

const EXAMPLE = 'Tokyo, 5 days, medium budget, relaxed, minimal walking, lots of cafes';

interface Props {
  onPlan: (text: string, days: number) => void;
  isPlanning: boolean;
}

export default function PreferenceInput({ onPlan, isPlanning }: Props) {
  const [text, setText] = useState(EXAMPLE);
  const [days, setDays] = useState(5);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    onPlan(text, days);
  }

  return (
    <form className="preference-input" onSubmit={handleSubmit}>
      <label className="field">
        <span className="field-label">What kind of trip?</span>
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={3}
          placeholder={EXAMPLE}
        />
      </label>

      <div className="field-row">
        <label className="field field-days">
          <span className="field-label">Days</span>
          <input
            type="number"
            min={1}
            max={14}
            value={days}
            onChange={(event) => setDays(Number(event.target.value))}
          />
        </label>

        <button type="submit" disabled={isPlanning}>
          {isPlanning ? 'Solving…' : 'Plan trip'}
        </button>
      </div>
    </form>
  );
}
