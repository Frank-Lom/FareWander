'use client';

import { FormEvent, useEffect, useState } from 'react';

type Webhook = { id: string; name: string; enabled: boolean; status: string; cooldown_minutes: number;
  last_success_at?: string | null; next_test_at?: number; last_validation_at?: number };
type Delivery = { id: string; channel: string; status: string; created_at: string; updated_at?: string | null;
  completed_at?: string | null; failure_code: string | null; failure_diagnostic?: Record<string, unknown> | null;
  webhook_id?: string | null; is_test?: boolean };
type Status = { enabled: boolean; delivery_available: boolean; webhooks: Webhook[] };
type RequestApi = (path: string, init?: RequestInit) => Promise<any>;

function wait(ms: number) { return new Promise(resolve => window.setTimeout(resolve, ms)); }
function finalState(value: string) { return ['delivered', 'failed', 'expired', 'cancelled'].includes(value); }

export default function DiscordSettings({ api, csrf, onChange }: {
  api: RequestApi; csrf: string; onChange?: (items: Webhook[]) => void;
}) {
  const [state, setState] = useState<Status | null>(null);
  const [history, setHistory] = useState<Delivery[]>([]);
  const [name, setName] = useState('');
  const [webhook, setWebhook] = useState('');
  const [cooldown, setCooldown] = useState(30);
  const [edit, setEdit] = useState<{ id: string; name: string; cooldown: number; webhook: string } | null>(null);
  const [message, setMessage] = useState('');
  const [testStatus, setTestStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [clock, setClock] = useState(Math.floor(Date.now() / 1000));
  const [validation, setValidation] = useState<Record<string, string>>({});

  useEffect(() => { const timer = window.setInterval(() => setClock(Math.floor(Date.now() / 1000)), 1000); return () => window.clearInterval(timer); }, []);

  async function refresh() {
    const [next, delivery] = await Promise.all([api('/discord'), api('/notifications/history')]);
    setState(next as Status); setHistory(delivery.items.filter((item: Delivery) => item.channel === 'discord'));
    onChange?.((next as Status).webhooks);
    return delivery.items as Delivery[];
  }

  useEffect(() => {
    let active = true;
    Promise.all([api('/discord'), api('/notifications/history')]).then(([next, delivery]) => {
      if (!active) return;
      setState(next as Status);
      setHistory(delivery.items.filter((item: Delivery) => item.channel === 'discord'));
      onChange?.((next as Status).webhooks);
    }).catch(() => { if (active) setMessage('Could not load Discord settings.'); });
    return () => { active = false; };
  }, [api, onChange]);

  async function add(event: FormEvent) {
    event.preventDefault(); if (busy) return;
    setBusy(true); setMessage('');
    try {
      await api('/discord/webhooks', { method: 'POST', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ name: name.trim(), webhook, cooldown_minutes: cooldown }) });
      setName(''); setWebhook(''); await refresh();
      setMessage('Webhook saved. Its URL is encrypted and will not be shown again.');
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function update(id: string, input: Record<string, unknown>) {
    await api(`/discord/webhooks/${id}`, { method: 'PATCH', headers: { 'X-CSRF-Token': csrf },
      body: JSON.stringify(input) });
    await refresh();
  }

  async function test(item: Webhook) {
    if (busy || (item.next_test_at ?? 0) > clock) return;
    setBusy(true); setMessage(''); setTestStatus('Queued · waiting for delivery result…');
    try {
      const queued = await api(`/discord/webhooks/${item.id}/test`, { method: 'POST',
        headers: { 'X-CSRF-Token': csrf } });
      let result: Delivery | undefined;
      for (let attempt = 0; attempt < 24; attempt += 1) {
        const items = await refresh();
        result = items.find((entry: Delivery) => entry.id === queued.job_id);
        if (result && finalState(result.status)) break;
        await wait(750);
      }
      if (result && finalState(result.status)) {
        setTestStatus(result.status === 'delivered' ? `Delivered at ${result.completed_at ? new Date(result.completed_at).toLocaleTimeString() : 'now'}.` :
          `${result.status}: ${failureText(result.failure_diagnostic, result.failure_code)}`);
      } else setTestStatus('Still queued. This page will refresh its delivery history when you return.');
    } catch (error) { setTestStatus(`Test could not be queued: ${(error as Error).message}`); }
    finally { setBusy(false); }
  }

  async function validate(item: Webhook) {
    if (busy) return;
    setBusy(true); setValidation(previous => ({ ...previous, [item.id]: 'Checking webhook without sending a message…' }));
    try {
      const result = await api(`/discord/webhooks/${item.id}/validate`, { method: 'POST', headers: { 'X-CSRF-Token': csrf } });
      const diagnostic = result.diagnostic || {};
      const details = [result.message, diagnostic.http_status ? `HTTP ${diagnostic.http_status}` : null,
        diagnostic.discord_code ? `Discord code ${diagnostic.discord_code}` : null,
        diagnostic.cloudflare_ray_id ? `Ray ${diagnostic.cloudflare_ray_id}` : null,
        diagnostic.retry_after ? `Retry after ${diagnostic.retry_after}` : null].filter(Boolean).join(' · ');
      setValidation(previous => ({ ...previous, [item.id]: details }));
      await refresh();
    } catch (error) { setValidation(previous => ({ ...previous, [item.id]: (error as Error).message })); }
    finally { setBusy(false); }
  }

  async function remove(item: Webhook) {
    if (!window.confirm(`Delete the private webhook “${item.name}”?`)) return;
    setBusy(true);
    try { await api(`/discord/webhooks/${item.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); await refresh(); }
    catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="preferences discord-settings" aria-labelledby="discord-title">
    <span className="eyebrow">PRIVATE DELIVERY</span><h2 id="discord-title">Discord webhooks</h2>
    <p>Each destination belongs only to your account. Test messages are sent only when you choose Test. External delivery status is controlled by the administrator.</p>
    {!state ? <p>Loading Discord settings…</p> : !state.enabled ? <p className="channel-state unavailable">Webhook encryption is not installed. Discord delivery is unavailable.</p> : <>
      <p className={`channel-state ${state.delivery_available ? 'available' : 'unavailable'}`} role="status">
        {state.delivery_available ? 'Discord delivery is enabled by the administrator.' : 'Discord delivery is currently unavailable.'}
      </p>
      <div className="webhook-list">{state.webhooks.map(item => <article className="webhook-card" key={item.id}>
        <div className="webhook-card-head"><div><span className="tag">PRIVATE WEBHOOK</span><h3>{item.name}</h3></div>
          <span className={`status-pill ${item.enabled ? 'status-on' : 'status-off'}`}>{item.enabled ? 'Enabled' : 'Disabled'}</span></div>
        <p>Delivery state: <b>{item.status}</b> · cooldown {item.cooldown_minutes} minutes</p>
        <p>Last successful delivery: <b>{item.last_success_at ? new Date(item.last_success_at).toLocaleString() : 'None yet'}</b></p>
        <div className="wish-actions"><button className="text-button" disabled={busy} onClick={() => setEdit({ id: item.id, name: item.name, cooldown: item.cooldown_minutes, webhook: '' })}>Edit</button>
          <button className="text-button" disabled={busy} onClick={() => void update(item.id, { enabled: !item.enabled })}>{item.enabled ? 'Disable' : 'Enable'}</button>
          <button className="text-button" disabled={busy || !item.enabled} onClick={() => void validate(item)}>Validate · no message sent</button>
          <button className="text-button" disabled={busy || !item.enabled || !state.delivery_available || (item.next_test_at ?? 0) > clock} onClick={() => void test(item)}>
            {(item.next_test_at ?? 0) > clock ? `Test available in ${item.next_test_at! - clock}s` : 'Send explicit test'}</button>
          <button className="text-button danger-button" disabled={busy} onClick={() => void remove(item)}>Delete</button></div>
        {validation[item.id] && <p className="delivery-result" role="status">{validation[item.id]}</p>}
        {edit?.id === item.id && <form className="webhook-edit" onSubmit={event => { event.preventDefault(); setBusy(true); void update(item.id, { name: edit.name.trim(), cooldown_minutes: edit.cooldown, ...(edit.webhook ? { webhook: edit.webhook } : {}) }).then(() => { setEdit(null); setMessage('Webhook settings updated.'); }).catch(error => setMessage((error as Error).message)).finally(() => setBusy(false)); }}>
          <label>Name<input value={edit.name} maxLength={80} onChange={event => setEdit({ ...edit, name: event.target.value })} required /></label>
          <label>Cooldown · minutes<input type="number" min="5" max="1440" value={edit.cooldown} onChange={event => setEdit({ ...edit, cooldown: +event.target.value })} /></label>
          <label>Replace webhook URL · optional<input type="password" autoComplete="new-password" value={edit.webhook} onChange={event => setEdit({ ...edit, webhook: event.target.value })} placeholder="Leave blank to keep the saved URL" /></label>
          <div className="wish-actions"><button type="submit" disabled={busy}>Save changes</button><button type="button" className="text-button" onClick={() => setEdit(null)}>Cancel</button></div>
        </form>}
      </article>)}</div>
      <form className="webhook-add" onSubmit={add}><h3>Add a webhook</h3>
        <div className="watch-form-grid"><label>Name<input value={name} onChange={event => setName(event.target.value)} maxLength={80} required /></label>
          <label>Webhook URL<input type="password" autoComplete="new-password" value={webhook} onChange={event => setWebhook(event.target.value)} required placeholder="https://discord.com/api/webhooks/…" /></label>
          <label>Cooldown · minutes<input type="number" min="5" max="1440" value={cooldown} onChange={event => setCooldown(+event.target.value)} /></label></div>
        <button type="submit" disabled={busy || state.webhooks.length >= 10}>{busy ? 'Working…' : 'Add private webhook'}</button>
      </form>
      {testStatus && <p className="delivery-result" role="status" aria-live="polite">{testStatus}</p>}
      {message && <p role="status">{message}</p>}
      <section className="delivery-history"><h3>Discord delivery history</h3>{history.length ? <ol>{history.slice(0, 20).map(item => <li key={item.id}>
        <span><b>{item.status === 'queued' ? 'Queued · not delivered yet' : item.status}</b>{item.failure_code && ` · ${failureText(item.failure_diagnostic, item.failure_code)}`}</span>
        <small>Queued {new Date(item.created_at).toLocaleString()}{item.completed_at && ` · finished ${new Date(item.completed_at).toLocaleString()}`}</small>
      </li>)}</ol> : <p>No Discord deliveries yet.</p>}</section>
    </>}
  </section>;
}

function failureText(diagnostic?: Record<string, unknown> | null, fallback?: string | null) {
  const category = String(diagnostic?.category || fallback || '');
  const descriptions: Record<string, string> = {
    invalid_or_deleted_webhook: 'Discord could not find this webhook. Check that it still exists.',
    missing_permissions: 'Discord reports missing channel or webhook permissions.',
    invalid_payload: 'Discord rejected the message payload.',
    rate_limited: 'Discord rate limited this webhook.',
    cloudflare_rejection: 'Discord edge protection rejected the request.',
    upstream_forbidden: 'Discord refused the request; no specific cause was returned.',
    upstream_server_error: 'Discord returned a server error.',
    dns_resolution_failed: 'Worker DNS lookup for Discord failed.', tls_failure: 'Verified TLS connection to Discord failed.',
    delivery_timeout: 'Discord connection timed out. It was not automatically retried.',
    network_failure: 'Worker could not connect to Discord.',
  };
  const details = [diagnostic?.http_status ? `HTTP ${diagnostic.http_status}` : null,
    diagnostic?.discord_code ? `Discord code ${diagnostic.discord_code}` : null,
    diagnostic?.cloudflare_ray_id ? `Cloudflare Ray ${diagnostic.cloudflare_ray_id}` : null,
    diagnostic?.retry_after ? `Retry-After ${diagnostic.retry_after}` : null].filter(Boolean).join(' · ');
  return `${descriptions[category] || category || 'No additional detail'}${details ? ` (${details})` : ''}`;
}
