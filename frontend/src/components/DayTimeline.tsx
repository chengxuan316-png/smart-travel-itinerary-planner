import type { DayPlan } from '../types/itinerary';
import { LEG_LABELS, clock, duration, toMinutes } from '../types/itinerary';

interface Props {
  day: DayPlan;
  dayStart: number;
  dayEnd: number;
  color: string;
}

interface Segment {
  kind: 'visit' | 'travel' | 'wait';
  from: number;
  to: number;
  title: string;
}

/**
 * The day as one bar from the traveller's start to end: time at stops, time
 * moving between them, and time waiting for somewhere to open. Shows at a
 * glance whether a day is crammed or full of dead time.
 */
export default function DayTimeline({ day, dayStart, dayEnd, color }: Props) {
  const span = Math.max(dayEnd - dayStart, 1);
  const segments: Segment[] = [];

  day.stops.forEach((stop, i) => {
    const arrive = toMinutes(stop.arrival_time);
    const leave = arrive + stop.avg_stay_minutes;
    segments.push({
      kind: 'visit',
      from: arrive,
      to: leave,
      title: `${stop.name}, ${clock(arrive)}–${clock(leave)}`,
    });

    const next = day.stops[i + 1];
    const leg = day.legs[i];
    if (!next) return;
    const nextArrive = toMinutes(next.arrival_time);
    const travel = leg ? Math.min(leg.minutes, Math.max(nextArrive - leave, 0)) : 0;
    if (travel > 0) {
      segments.push({
        kind: 'travel',
        from: leave,
        to: leave + travel,
        title: `${LEG_LABELS[leg.mode]} ${duration(travel)} to ${next.name}`,
      });
    }
    if (nextArrive - (leave + travel) >= 5) {
      segments.push({
        kind: 'wait',
        from: leave + travel,
        to: nextArrive,
        title: `${duration(nextArrive - leave - travel)} free before ${next.name}`,
      });
    }
  });

  const pct = (minute: number) =>
    `${(Math.min(Math.max(minute - dayStart, 0), span) / span) * 100}%`;
  const width = (from: number, to: number) =>
    `${((Math.min(to, dayEnd) - Math.max(from, dayStart)) / span) * 100}%`;

  const visiting = segments.filter((s) => s.kind === 'visit').reduce((t, s) => t + s.to - s.from, 0);
  const moving = segments.filter((s) => s.kind === 'travel').reduce((t, s) => t + s.to - s.from, 0);
  const waiting = segments.filter((s) => s.kind === 'wait').reduce((t, s) => t + s.to - s.from, 0);

  const midHour = Math.round((dayStart + span / 2) / 60) * 60;

  return (
    <figure className="timeline" style={{ ['--day' as string]: color }}>
      <div className="timeline-bar" role="img" aria-label={`Day ${day.day_index} timeline`}>
        {segments.map((s, i) => (
          <span
            key={i}
            className={`tl-${s.kind}`}
            style={{ left: pct(s.from), width: width(s.from, s.to) }}
            title={s.title}
          />
        ))}
      </div>
      <div className="timeline-scale" aria-hidden="true">
        <span style={{ left: 0 }}>{clock(dayStart)}</span>
        <span style={{ left: pct(midHour) }}>{clock(midHour)}</span>
        <span style={{ right: 0 }}>{clock(dayEnd)}</span>
      </div>
      <figcaption className="timeline-key">
        <span className="key-visit">{duration(visiting)} at stops</span>
        <span className="key-travel">{duration(moving)} moving</span>
        {waiting > 0 && <span className="key-wait">{duration(waiting)} free</span>}
      </figcaption>
    </figure>
  );
}
