'use client';

import { FormEvent, useMemo, useState } from 'react';
import AirportPicker, { type AirportOption } from './airport-picker';
import DiscordSettings from './discord-settings';
import NotificationSettings from './notification-settings';

type Search = {
  origins: string[]; destinations: string[]; start_date: string; end_date: string; return_end_date: string | null;
  alternate_returns: boolean; return_fare: 'any' | 'paid' | 'pass' | 'award'; party: number;
  trip_type: string; fare_mode: string; min_stay_hours: number; max_stay_hours: number | null;
  max_stops: number; max_total_cents: number | null; departure_after: string; departure_before: string;
  arrival_after: string; arrival_before: string; return_after: string; return_before: string;
  return_arrival_after: string; return_arrival_before: string; sort: string;
};
type Alerts = { enabled: boolean; discord?: boolean; email?: boolean; browser_push?: boolean; timezone: string;
  quiet_start: number; quiet_end: number; minimum_drop_cents: number; discord_webhook_ids?: string[] };
type Wish = { id: string; name: string; search: Search; alerts: Alerts; watch_mode?: 'fixed' | 'rolling'; rolling_days?: number;
  last_scan_at?: string | null; next_scan_at?: string | null; matching_observations?: number; created_at?: string };
type FareImport = { id: string; claimed_provider: string; origin: string; destination: string; date: string;
  cash_fares: Record<string, { reported_cents: number }>; award: { party_miles: number; party_cash_fees_cents: number | null } | null;
  observed_at: string | null };
type RequestApi = (path: string, init?: RequestInit) => Promise<any>;
type Preferences = { home_origin: string | null; nearby_origins: string[]; favorite_destinations: string[];
  party_size: number; gowild_pass: boolean };

const emptyAlerts = (): Alerts => ({ enabled: false, discord: false, email: false, browser_push: false,
  timezone: 'America/Chicago', quiet_start: 22, quiet_end: 8, minimum_drop_cents: 500, discord_webhook_ids: [] });
const amount = (cents: number | null) => cents === null ? 'Unknown' : new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(cents / 100);
const routeName = (codes: string[]) => codes.length ? codes.join(', ') : 'Anywhere';
const watchKey = (w: Pick<Wish, 'search' | 'watch_mode' | 'rolling_days'>) =>
  JSON.stringify([w.search, w.watch_mode || 'fixed', w.rolling_days || 14]);

export default function AccountCenter({ api, csrf, username, initialSearch, wishes, airports,
  preferences, setPreferences, setHomeOrigin, setNearbyOrigins, setFavoriteDestinations,
  saveAirportPreferences, loadWishes, fareObservations, loadFareObservations, onError, onNotice }: {
  api: RequestApi; csrf: string; username: string; initialSearch: Search; wishes: Wish[]; airports: AirportOption[];
  preferences: Preferences; setPreferences: (update: (current: Preferences) => Preferences) => void;
  setHomeOrigin: (value: string) => void; setNearbyOrigins: (value: string[]) => void;
  setFavoriteDestinations: (value: string[]) => void; saveAirportPreferences: () => Promise<void>;
  loadWishes: () => Promise<void>; fareObservations: FareImport[]; loadFareObservations: () => Promise<void>;
  onError: (message: string) => void; onNotice: (message: string) => void;
}) {
  const [section, setSection] = useState<'watches' | 'preferences' | 'notifications' | 'advanced'>('watches');
  const [draft, setDraft] = useState<Search>(initialSearch);
  const [draftName, setDraftName] = useState('My next escape');
  const [watchMode, setWatchMode] = useState<'fixed' | 'rolling'>('fixed');
  const [rollingDays, setRollingDays] = useState(14);
  const [alerts, setAlerts] = useState<Alerts>(emptyAlerts());
  const [editingId, setEditingId] = useState('');
  const [saving, setSaving] = useState(false);
  const [targets, setTargets] = useState<{ id: string; name: string; enabled: boolean }[]>([]);
  const [history, setHistory] = useState<any>(null);
  const [preview, setPreview] = useState<any>(null);
  const [importMode, setImportMode] = useState<'form' | 'json'>('form');
  const [importJson, setImportJson] = useState('');
  const [previewInput, setPreviewInput] = useState<any>(null);
  const [importForm, setImportForm] = useState({ provider: 'Frontier', origin: '', destination: '', date: '',
    party_size: 1, standard_fare: '', discounted_fare: '', saver_fare: '', miles: '', miles_fees: '',
    price_basis: 'per_person', miles_basis: 'per_person', fees_basis: 'per_person', source_note: '' });
  const [importPreview, setImportPreview] = useState<any>(null);
  const duplicateGroups = useMemo(() => {
    const groups = new Map<string, Wish[]>();
    for (const item of wishes) groups.set(watchKey(item), [...(groups.get(watchKey(item)) || []), item]);
    return [...groups.values()].filter(group => group.length > 1);
  }, [wishes]);

  function edit(wish: Wish) {
    setEditingId(wish.id); setDraft(wish.search); setDraftName(wish.name);
    setWatchMode(wish.watch_mode || 'fixed'); setRollingDays(wish.rolling_days || 14);
    setAlerts({ ...emptyAlerts(), ...wish.alerts });
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  async function saveWatch(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true); onError(''); onNotice('');
    try {
      const response = await api(editingId ? `/wishes/${editingId}` : '/wishes', {
        method: editingId ? 'PUT' : 'POST', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ name: draftName.trim(), search: draft, alerts, watch_mode: watchMode, rolling_days: rollingDays }),
      });
      await loadWishes();
      onNotice(response.duplicate ? `A matching watch already exists: ${response.name}. It was left unchanged.` :
        editingId ? 'Flight watch updated.' : 'Flight watch created.');
      if (!editingId && !response.duplicate) setDraftName('My next escape');
      if (response.duplicate) setEditingId(response.id);
    } catch (error) { onError((error as Error).message); }
    finally { setSaving(false); }
  }

  async function updateWatch(wish: Wish, nextAlerts: Alerts) {
    await api(`/wishes/${wish.id}`, { method: 'PUT', headers: { 'X-CSRF-Token': csrf },
      body: JSON.stringify({ name: wish.name, search: wish.search, alerts: nextAlerts,
        watch_mode: wish.watch_mode || 'fixed', rolling_days: wish.rolling_days || 14 }) });
    await loadWishes();
  }

  async function removeWatch(wish: Wish) {
    if (!window.confirm(`Delete “${wish.name}”? This removes the saved watch and its linked history.`)) return;
    try { await api(`/wishes/${wish.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); await loadWishes(); }
    catch (error) { onError((error as Error).message); }
  }

  async function mergeDuplicate(keep: Wish, remove: Wish) {
    if (!window.confirm(`Merge “${remove.name}” into “${keep.name}” and remove the duplicate watch?`)) return;
    const combined = { ...keep.alerts,
      enabled: keep.alerts.enabled || remove.alerts.enabled,
      discord: keep.alerts.discord || remove.alerts.discord,
      email: keep.alerts.email || remove.alerts.email,
      browser_push: keep.alerts.browser_push || remove.alerts.browser_push,
      discord_webhook_ids: [...new Set([...(keep.alerts.discord_webhook_ids || []), ...(remove.alerts.discord_webhook_ids || [])])],
    };
    try { await updateWatch(keep, combined); await api(`/wishes/${remove.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); await loadWishes(); }
    catch (error) { onError((error as Error).message); }
  }

  async function importFare(event: FormEvent) {
    event.preventDefault();
    try {
      const payload = importMode === 'json' ? JSON.parse(importJson) : {
        record_kind: 'day_fare', provider: importForm.provider, origin: importForm.origin,
        destination: importForm.destination, date: importForm.date, party_size: importForm.party_size,
        price_basis: importForm.price_basis, miles_basis: importForm.miles_basis, fees_basis: importForm.fees_basis,
        standard_fare: importForm.standard_fare || null, discounted_fare: importForm.discounted_fare || null,
        saver_fare: importForm.saver_fare || null, miles: importForm.miles === '' ? null : +importForm.miles,
        miles_fees: importForm.miles_fees || null, source_note: importForm.source_note || 'User-provided quote',
      };
      const result = await api('/account/fare-observations/preview', { method: 'POST', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify(payload) });
      setImportPreview(result); setPreviewInput(payload);
      onNotice('Quote fields validated. Review the private import preview before saving.');
    } catch (error) { onError(error instanceof SyntaxError ? 'Check the JSON syntax or use the structured fields.' : (error as Error).message); }
  }

  async function saveImport() {
    if (!previewInput) return;
    try {
      const result = await api('/account/fare-observations', { method: 'POST', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify(previewInput) });
      await loadFareObservations();
      onNotice(result.duplicate ? 'That quote is already in your private observations.' :
        'Saved as a private user-supplied observation. It is not provider-verified inventory.');
      setImportPreview(null); setPreviewInput(null); setImportJson('');
    } catch (error) { onError((error as Error).message); }
  }

  const tabs = [
    ['watches', 'Flight watches'], ['preferences', 'Travel preferences'],
    ['notifications', 'Notifications'], ['advanced', 'Advanced tools'],
  ] as const;

  return <section className="inner-page account-center">
    <span className="eyebrow">YOUR ACCOUNT</span><h1>Plan the trips<br /><em>you want.</em></h1>
    <p className="intro">Private watches and preferences for {username}. Fare observations can be partial and are never reservations.</p>
    <nav className="account-tabs" aria-label="Account sections">{tabs.map(([id, title]) =>
      <button key={id} type="button" className={section === id ? 'active' : ''} aria-current={section === id ? 'page' : undefined}
        onClick={() => setSection(id)}>{title}</button>)}</nav>

    {section === 'watches' && <div className="account-section">
      <div className="section-heading"><div><span className="eyebrow">WATCH THE ROUTES AND DATES THAT MATTER</span><h2>{editingId ? 'Edit flight watch' : 'Create a flight watch'}</h2></div>
        {editingId && <button type="button" className="text-button" onClick={() => { setEditingId(''); setDraft(initialSearch); setDraftName('My next escape'); }}>Cancel edit</button>}</div>
      <form className="watch-form" onSubmit={saveWatch}>
        <div className="watch-form-grid"><label>Watch name<input value={draftName} maxLength={80} required onChange={event => setDraftName(event.target.value)} /></label>
          <AirportPicker label="Departing airports" value={draft.origins} airports={airports} onChange={origins => setDraft({ ...draft, origins })} hint="Pick at least one origin for a watch." />
          <AirportPicker label="Destinations" value={draft.destinations} airports={airports} onChange={destinations => setDraft({ ...draft, destinations })} hint="Leave empty to watch anywhere in the selected route catalog." />
          <label>Watch type<select value={watchMode} onChange={event => setWatchMode(event.target.value as 'fixed' | 'rolling')}><option value="fixed">Fixed travel dates</option><option value="rolling">Rolling date window</option></select></label>
          {watchMode === 'rolling' ? <label>Days ahead<input type="number" min="1" max="31" value={rollingDays} onChange={event => setRollingDays(+event.target.value)} /></label> : <>
            <label>Depart from<input type="date" value={draft.start_date} onChange={event => setDraft({ ...draft, start_date: event.target.value })} required /></label>
            <label>Depart through<input type="date" min={draft.start_date} value={draft.end_date} onChange={event => setDraft({ ...draft, end_date: event.target.value })} required /></label>
          </>}
          <label>Trip type<select value={draft.trip_type} onChange={event => setDraft({ ...draft, trip_type: event.target.value, return_end_date: event.target.value === 'one_way' ? null : draft.return_end_date })}><option value="round_trip">Round trip</option><option value="same_day">Same day</option><option value="one_way">One way</option></select></label>
          {draft.trip_type !== 'one_way' && <label>Return through<input type="date" min={draft.end_date} value={draft.return_end_date || draft.end_date} onChange={event => setDraft({ ...draft, return_end_date: event.target.value })} /></label>}
          <label>Travelers<input type="number" min="1" max="9" value={draft.party} onChange={event => setDraft({ ...draft, party: +event.target.value })} /></label>
          <label>Fare preference<select value={draft.fare_mode} onChange={event => setDraft({ ...draft, fare_mode: event.target.value })}><option value="mixed">GoWild and paid</option><option value="pass">GoWild</option><option value="paid">Paid fares</option><option value="award">Award fares</option></select></label>
          <label>Party budget · USD<input type="number" min="0" step="0.01" placeholder="No limit" value={draft.max_total_cents === null ? '' : draft.max_total_cents / 100} onChange={event => setDraft({ ...draft, max_total_cents: event.target.value === '' ? null : Math.round(+event.target.value * 100) })} /></label>
          <label>Shortest stay · hours<input type="number" min="0" max="2160" value={draft.min_stay_hours} onChange={event => setDraft({ ...draft, min_stay_hours: +event.target.value })} /></label>
          <label>Longest stay · hours<input type="number" min="0" max="2160" placeholder="No limit" value={draft.max_stay_hours ?? ''} onChange={event => setDraft({ ...draft, max_stay_hours: event.target.value === '' ? null : +event.target.value })} /></label>
        </div>
        <fieldset className="watch-alerts"><legend>Scanning and delivery</legend>
          <label className="checkbox"><input type="checkbox" checked={alerts.enabled} onChange={event => setAlerts({ ...alerts, enabled: event.target.checked })} /> Scan this watch on the regular schedule</label>
          <label className="checkbox"><input type="checkbox" checked={alerts.discord} onChange={event => setAlerts({ ...alerts, discord: event.target.checked })} /> Discord match alerts</label>
          <label className="checkbox"><input type="checkbox" checked={alerts.email} onChange={event => setAlerts({ ...alerts, email: event.target.checked })} /> Email match alerts</label>
          <label className="checkbox"><input type="checkbox" checked={alerts.browser_push} onChange={event => setAlerts({ ...alerts, browser_push: event.target.checked })} /> Browser push match alerts</label>
          {alerts.discord && targets.length > 0 && <div className="webhook-selection"><strong>Send to</strong>{targets.map(item => <label className="checkbox" key={item.id}><input type="checkbox" disabled={!item.enabled} checked={(alerts.discord_webhook_ids || []).includes(item.id)} onChange={event => setAlerts({ ...alerts, discord_webhook_ids: event.target.checked ? [...(alerts.discord_webhook_ids || []), item.id] : (alerts.discord_webhook_ids || []).filter(id => id !== item.id) })} />{item.name}{item.enabled ? '' : ' · disabled'}</label>)}</div>}
        </fieldset>
        <button type="submit" disabled={saving || !draft.origins.length}>{saving ? 'Saving watch…' : editingId ? 'Save watch changes' : 'Create watch'}</button>
      </form>
      {duplicateGroups.length > 0 && <section className="duplicate-review"><h3>Possible duplicate watches</h3><p>Nothing was removed. Review and merge only the pair you select.</p>{duplicateGroups.map(group => <div className="duplicate-row" key={watchKey(group[0])}><span>{group.map(item => item.name).join(' · ')}</span><div>{group.slice(1).map(item => <button key={item.id} className="text-button" onClick={() => void mergeDuplicate(group[0], item)}>Merge into {group[0].name}</button>)}</div></div>)}</section>}
      <div className="watch-list"><h2>Your flight watches</h2>{wishes.length ? wishes.map(wish => <article className="watch-card" key={wish.id}>
        <div className="watch-card-head"><div><span className="tag">{wish.watch_mode === 'rolling' ? `ROLLING · ${wish.rolling_days || 14} DAYS` : 'FIXED DATES'}</span><h3>{wish.name}</h3></div><span className={`status-pill ${wish.alerts.enabled ? 'status-on' : 'status-off'}`}>{wish.alerts.enabled ? 'Scanning on' : 'Paused'}</span></div>
        <p>{routeName(wish.search.origins)} → {routeName(wish.search.destinations)} · {wish.search.party} travelers · {wish.search.trip_type.replace('_', ' ')} · {wish.search.fare_mode} fares</p>
        <div className="watch-meta"><span>Last scan <b>{wish.last_scan_at ? new Date(wish.last_scan_at).toLocaleString() : 'No completed observation yet'}</b></span><span>Next worker cycle <b>{wish.next_scan_at ? new Date(wish.next_scan_at).toLocaleString() : 'Not scheduled'}</b></span><span>Available observations <b>{wish.matching_observations ?? 0}</b></span><span>Alerts <b>{[wish.alerts.discord && 'Discord', wish.alerts.email && 'email', wish.alerts.browser_push && 'browser push'].filter(Boolean).join(', ') || 'off'}</b></span></div>
        <div className="wish-actions"><button type="button" className="text-button" onClick={() => edit(wish)}>Edit</button>
          <button type="button" className="text-button" onClick={() => void updateWatch(wish, { ...wish.alerts, enabled: !wish.alerts.enabled })}>{wish.alerts.enabled ? 'Pause' : 'Resume'}</button>
          <button type="button" className="text-button" onClick={async () => { try { setHistory(await api(`/wishes/${wish.id}/history`)); } catch (error) { onError((error as Error).message); } }}>Fare history</button>
          <button type="button" className="text-button" onClick={async () => { try { setPreview(await api(`/wishes/${wish.id}/preview`)); } catch (error) { onError((error as Error).message); } }}>Preview match</button>
          <button type="button" className="text-button" onClick={() => void removeWatch(wish)}>Delete watch</button></div>
      </article>) : <p className="empty-state">No flight watches yet. Create one above or save a search from Discover.</p>}</div>
      {history && <section className="watch-history"><h3>Observed fare history</h3>{history.observations?.length ? history.observations.map((item: any, index: number) => <p key={`${item.label}-${index}`}><b>{item.label}</b> · {item.demo ? 'Demo' : item.source} · {item.available ? amount(item.current_cents) : 'Not observed in latest complete scan'}<small>Last seen {new Date(item.last_seen).toLocaleString()}</small></p>) : <p>No completed observation for this search.</p>}<button className="text-button" onClick={() => setHistory(null)}>Close history</button></section>}
      {preview && <section className="watch-history"><h3>Notification preview · nothing sent</h3><pre>{JSON.stringify(preview, null, 2)}</pre><button className="text-button" onClick={() => setPreview(null)}>Close preview</button></section>}
    </div>}

    {section === 'preferences' && <section className="preferences account-section"><span className="eyebrow">YOUR DEFAULTS</span><h2>Travel preferences</h2><p>These airport preferences apply only to your account. Candidate routes are not a promise of current service.</p>
      <div className="watch-form-grid"><AirportPicker label="Home airport" value={preferences.home_origin ? [preferences.home_origin] : []} airports={airports} max={1} onChange={value => setHomeOrigin(value[0] || '')} />
        <AirportPicker label="Nearby departure airports" value={preferences.nearby_origins} airports={airports} onChange={setNearbyOrigins} />
        <AirportPicker label="Favorite destinations" value={preferences.favorite_destinations} airports={airports} onChange={setFavoriteDestinations} />
        <label>Usual travelers<input type="number" min="1" max="9" value={preferences.party_size} onChange={event => setPreferences(current => ({ ...current, party_size: +event.target.value }))} /></label></div>
      <label className="checkbox"><input type="checkbox" checked={preferences.gowild_pass} onChange={event => setPreferences(current => ({ ...current, gowild_pass: event.target.checked }))} /> I have a GoWild pass. Include these fares in my default searches.</label>
      <button type="button" onClick={() => void saveAirportPreferences()}>Save travel preferences</button>
    </section>}

    {section === 'notifications' && <div className="account-section notification-sections"><DiscordSettings api={api} csrf={csrf} onChange={setTargets} /><NotificationSettings api={api} csrf={csrf} /></div>}

    {section === 'advanced' && <section className="preferences account-section"><span className="eyebrow">PRIVATE RECORDS</span><h2>Fare observation import</h2>
      <p>Only enter a quote you obtained legitimately. These records stay private to your account and never become provider-verified inventory.</p>
      <div className="import-mode" role="group" aria-label="Import format"><button type="button" className={importMode === 'form' ? 'active' : ''} onClick={() => setImportMode('form')}>Structured form</button><button type="button" className={importMode === 'json' ? 'active' : ''} onClick={() => setImportMode('json')}>Optional JSON mode</button></div>
      <form className="watch-form" onSubmit={importFare}>{importMode === 'form' ? <div className="watch-form-grid">
        <label>Supplier<input value={importForm.provider} maxLength={80} onChange={event => setImportForm({ ...importForm, provider: event.target.value })} required /></label>
        <AirportPicker label="Origin" value={importForm.origin ? [importForm.origin] : []} airports={airports} max={1} onChange={value => setImportForm({ ...importForm, origin: value[0] || '' })} />
        <AirportPicker label="Destination" value={importForm.destination ? [importForm.destination] : []} airports={airports} max={1} onChange={value => setImportForm({ ...importForm, destination: value[0] || '' })} />
        <label>Travel date<input type="date" value={importForm.date} onChange={event => setImportForm({ ...importForm, date: event.target.value })} required /></label>
        <label>Party size<input type="number" min="1" max="9" value={importForm.party_size} onChange={event => setImportForm({ ...importForm, party_size: +event.target.value })} /></label>
        <label>Price basis<select value={importForm.price_basis} onChange={event => setImportForm({ ...importForm, price_basis: event.target.value })}><option value="per_person">Per person</option><option value="party_total">Entire party</option></select></label>
        <label>Standard fare · USD<input type="number" min="0" step="0.01" value={importForm.standard_fare} onChange={event => setImportForm({ ...importForm, standard_fare: event.target.value })} /></label>
        <label>Discount Den fare · USD<input type="number" min="0" step="0.01" value={importForm.discounted_fare} onChange={event => setImportForm({ ...importForm, discounted_fare: event.target.value })} /></label>
        <label>GoWild or saver fare · USD<input type="number" min="0" step="0.01" value={importForm.saver_fare} onChange={event => setImportForm({ ...importForm, saver_fare: event.target.value })} /></label>
        <label>Award miles<input type="number" min="0" step="1" value={importForm.miles} onChange={event => setImportForm({ ...importForm, miles: event.target.value })} /></label>
        <label>Award fees · USD<input type="number" min="0" step="0.01" value={importForm.miles_fees} onChange={event => setImportForm({ ...importForm, miles_fees: event.target.value })} /></label>
        <label>Source note<input maxLength={240} value={importForm.source_note} onChange={event => setImportForm({ ...importForm, source_note: event.target.value })} placeholder="Where you saw the quote" /></label>
      </div> : <label>Quote record JSON<textarea value={importJson} rows={8} spellCheck={false} onChange={event => setImportJson(event.target.value)} placeholder="Use the documented fare import shape." /></label>}
        <button type="submit" disabled={importMode === 'json' && !importJson.trim()}>Validate and save private quote</button>
      </form>
      {importPreview && <div className="import-preview"><h3>Validated quote preview</h3><pre>{JSON.stringify(importPreview, null, 2)}</pre><small>USER SUPPLIED · UNVERIFIED · this preview is not stored, live inventory or bookable.</small><div className="wish-actions"><button type="button" onClick={() => void saveImport()}>Save private observation</button><button type="button" className="text-button" onClick={() => { setImportPreview(null); setPreviewInput(null); }}>Edit quote</button></div></div>}
      {fareObservations.length > 0 && <div className="watch-list"><h3>Your private imports</h3>{fareObservations.map(item => <article className="watch-card" key={item.id}><span className="tag">USER SUPPLIED · UNVERIFIED</span><h3>{item.origin} → {item.destination} · {item.date}</h3><p>Supplier: {item.claimed_provider}</p><p>{Object.entries(item.cash_fares).map(([tier, fare]) => `${tier}: ${amount(fare.reported_cents)} per traveler`).join(' · ')}</p>{item.award && <p>{item.award.party_miles.toLocaleString()} award miles for party · fees {amount(item.award.party_cash_fees_cents)}</p>}<small>{item.observed_at ? `Observed ${new Date(item.observed_at).toLocaleString()}` : 'Observation time not supplied'} · never provider verified.</small><button className="text-button" onClick={async () => { if (!window.confirm('Delete this private imported observation?')) return; await api(`/account/fare-observations/${item.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); await loadFareObservations(); }}>Delete private observation</button></article>)}</div>}
    </section>}
  </section>;
}
