export type CalendarDay = {
  date: string;
  matches: number;
  complete: number;
  pass_matches: number;
  prices: Partial<Record<'pass' | 'paid' | 'mixed' | 'award', number>>;
  award_miles?: { award?: number };
};

const dateLabel = new Intl.DateTimeFormat('en-US', {
  weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC',
});
const priceLabel = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });

export default function FareCalendar({ days, party, demo, selected, onSelect, onClear }: {
  days: CalendarDay[];
  party: number;
  demo: boolean;
  selected: string | null;
  onSelect: (date: string) => void;
  onClear: () => void;
}) {
  if (!days.length) return null;

  return <section className="fare-calendar" aria-labelledby="calendar-title">
    <div className="calendar-heading">
      <div>
        <h2 id="calendar-title">Compare departure dates</h2>
        <p>{demo ? 'Synthetic demo prices' : 'Reported flight prices'} for {party} {party === 1 ? 'traveler' : 'travelers'}. Choose a day to see matching trips.</p>
      </div>
      {selected && <button type="button" className="text-button" onClick={onClear}>Show all dates</button>}
    </div>
    <div className="calendar-days">
      {days.map(day => <button key={day.date} type="button" className="calendar-day"
        aria-pressed={selected === day.date} onClick={() => onSelect(day.date)}>
        <time dateTime={day.date}>{dateLabel.format(new Date(day.date))}</time>
        <span className="calendar-state">{day.pass_matches
          ? `${day.pass_matches} ${demo ? 'demo ' : ''}GoWild ${demo ? (day.pass_matches === 1 ? 'match' : 'matches') : (day.pass_matches === 1 ? 'observation' : 'observations')}`
          : day.complete ? `No ${demo ? 'demo ' : ''}GoWild match${demo ? '' : ' observed'}` : day.matches ? 'No complete trip' : demo ? 'No fixture matches' : 'No fare observed'}</span>
        <dl>
          {([['pass', 'GoWild'], ['mixed', 'Mixed'], ['paid', 'Paid'], ['award', 'Award fees']] as const).map(([mode, label]) =>
            day.prices[mode] !== undefined && <div key={mode}><dt>{label}</dt>
              <dd>{priceLabel.format(day.prices[mode]! / 100)}{mode === 'award' && day.award_miles?.award !== undefined &&
                <small> + {day.award_miles.award.toLocaleString()} miles</small>}</dd></div>)}
        </dl>
      </button>)}
    </div>
  </section>;
}
