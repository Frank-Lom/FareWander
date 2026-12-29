'use client';

import { useId, useState } from 'react';

export type AirportOption = {
  code: string;
  city: string;
  service_status: 'provider_observed' | 'candidate_route' | 'no_route_candidate';
};

function statusLabel(status: AirportOption['service_status']) {
  if (status === 'provider_observed') return 'Route observed';
  if (status === 'candidate_route') return 'Historical route candidate';
  return 'No route candidate recorded';
}

export default function AirportPicker({ label, value, airports, onChange, hint, max = 8 }: {
  label: string;
  value: string[];
  airports: AirportOption[];
  onChange: (next: string[]) => void;
  hint?: string;
  max?: number;
}) {
  const listId = useId();
  const [candidate, setCandidate] = useState('');
  const byCode = new Map(airports.map(item => [item.code, item]));

  function add() {
    const code = candidate.trim().toUpperCase();
    if (!byCode.has(code) || value.includes(code) || value.length >= max) return;
    onChange([...value, code]);
    setCandidate('');
  }

  return <div className="airport-picker">
    <label>{label}<span className="airport-entry"><input list={listId} value={candidate}
      onChange={event => setCandidate(event.target.value)}
      onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); add(); } }}
      placeholder="Search by airport or city" /><button type="button" className="outline-button"
        onClick={add} disabled={!candidate.trim() || value.length >= max}>Add</button></span></label>
    <datalist id={listId}>{airports.map(item => <option key={item.code} value={item.code}
      label={`${item.city} · ${statusLabel(item.service_status)}`} />)}</datalist>
    {hint && <small className="field-hint">{hint}</small>}
    {value.length > 0 && <ul className="airport-chips">{value.map(code => {
      const airport = byCode.get(code);
      return <li key={code}><span><strong>{code}</strong>{airport && ` · ${airport.city}`}
        <small>{airport ? statusLabel(airport.service_status) : 'Airport not in catalog'}</small></span>
        <button type="button" aria-label={`Remove ${code}`} onClick={() => onChange(value.filter(item => item !== code))}>×</button>
      </li>;
    })}</ul>}
  </div>;
}
