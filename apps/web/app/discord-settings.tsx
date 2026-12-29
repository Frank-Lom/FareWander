'use client';

import { FormEvent, useEffect, useState } from 'react';

type Webhook = { id: string; name: string; enabled: boolean; status: string; cooldown_minutes: number };
type Status = { enabled: boolean; delivery_available: boolean; webhooks: Webhook[] };
type RequestApi = (path: string, init?: RequestInit) => Promise<unknown>;

export default function DiscordSettings({ api, csrf, onChange }: { api: RequestApi; csrf: string; onChange?: (items: Webhook[]) => void }) {
  const [state, setState] = useState<Status | null>(null);
  const [name, setName] = useState('');
  const [webhook, setWebhook] = useState('');
  const [cooldown, setCooldown] = useState(30);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const next = await api('/discord') as Status;
    setState(next); onChange?.(next.webhooks);
  }

  useEffect(() => {
    let active = true;
    api('/discord').then(value => { if (active) { const next = value as Status; setState(next); onChange?.(next.webhooks); } })
      .catch(() => { if (active) setMessage('Could not load Discord settings.'); });
    return () => { active = false; };
  }, [api, onChange]);

  async function add(event: FormEvent) {
    event.preventDefault(); setBusy(true); setMessage('');
    try {
      await api('/discord/webhooks', { method: 'POST', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ name, webhook, cooldown_minutes: cooldown }) });
      setName(''); setWebhook('');
      setMessage('Private webhook saved. Its URL is encrypted and will not be shown again.');
      await refresh();
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function update(id: string, input: Partial<Pick<Webhook, 'enabled' | 'cooldown_minutes' | 'name'>>) {
    setBusy(true); setMessage('');
    try { await api(`/discord/webhooks/${id}`, { method: 'PATCH', headers: { 'X-CSRF-Token': csrf }, body: JSON.stringify(input) }); await refresh(); }
    catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function run(id: string, mode: 'test' | 'delete') {
    setBusy(true); setMessage('');
    try {
      await api(`/discord/webhooks/${id}${mode === 'test' ? '/test' : ''}`, {
        method: mode === 'test' ? 'POST' : 'DELETE', headers: { 'X-CSRF-Token': csrf },
      });
      setMessage(mode === 'test' ? 'Explicit test queued for this webhook.' : 'Webhook removed.');
      await refresh();
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="preferences" aria-labelledby="discord-title">
    <h2 id="discord-title">Discord webhooks</h2>
    <p>Each webhook is private to this account. Pick webhook destinations per dream trip. External delivery stays off until the administrator enables it.</p>
    {state?.enabled ? <>
      <p role="status">{state.delivery_available ? 'Administrator has enabled Discord delivery.' : 'Webhook encryption is ready; system-wide delivery is off.'}</p>
      {state.webhooks.map(item => <article className="wish-card" key={item.id}>
        <div className="filter-row"><label>Name<input value={item.name} maxLength={80} onChange={e => setState({ ...state, webhooks: state.webhooks.map(row => row.id === item.id ? { ...row, name: e.target.value } : row) })} onBlur={e => { if (e.target.value.trim()) void update(item.id, { name: e.target.value.trim() }); }} /></label>
          <label>Cooldown · minutes<input type="number" min="5" max="1440" value={item.cooldown_minutes} onChange={e => setState({ ...state, webhooks: state.webhooks.map(row => row.id === item.id ? { ...row, cooldown_minutes: +e.target.value } : row) })} onBlur={e => void update(item.id, { cooldown_minutes: +e.target.value })} /></label></div>
        <p>Delivery status: {item.status} · {item.enabled ? 'enabled' : 'disabled'}</p>
        <div className="wish-actions"><button className="text-button" disabled={busy} onClick={() => void update(item.id, { enabled: !item.enabled })}>{item.enabled ? 'Disable' : 'Enable'}</button>
          <button className="text-button" disabled={busy || !item.enabled || !state.delivery_available} onClick={() => void run(item.id, 'test')}>Send explicit test</button>
          <button className="text-button" disabled={busy} onClick={() => void run(item.id, 'delete')}>Remove</button></div>
      </article>)}
      <form className="admin-form" onSubmit={add}><label>Webhook name<input value={name} onChange={e => setName(e.target.value)} minLength={1} maxLength={80} required /></label>
        <label>Discord webhook URL<input type="password" autoComplete="new-password" value={webhook} onChange={e => setWebhook(e.target.value)} required placeholder="https://discord.com/api/webhooks/…" /></label>
        <label>Cooldown · minutes<input type="number" min="5" max="1440" value={cooldown} onChange={e => setCooldown(+e.target.value)} /></label>
        <button disabled={busy || state.webhooks.length >= 10 || !name || !webhook}>Add private webhook</button>
      </form>
    </> : <p>{state ? 'Discord encryption is not installed on this deployment.' : 'Loading Discord settings…'}</p>}
    {message && <p role="status">{message}</p>}
  </section>;
}
