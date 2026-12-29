'use client';

import { FormEvent, useEffect, useState } from 'react';

type Status = { enabled: boolean; configured: boolean; status: string | null; cooldown_minutes: number };
type RequestApi = (path: string, init?: RequestInit) => Promise<unknown>;

export default function DiscordSettings({ api, csrf }: { api: RequestApi; csrf: string }) {
  const [state, setState] = useState<Status | null>(null);
  const [webhook, setWebhook] = useState('');
  const [cooldown, setCooldown] = useState(30);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    api('/discord').then(value => {
      if (!active) return;
      const status = value as Status;
      setState(status);
      setCooldown(status.cooldown_minutes);
    }).catch(() => { if (active) setMessage('Could not load Discord settings.'); });
    return () => { active = false; };
  }, [api]);

  async function update(method: 'PUT' | 'POST' | 'DELETE' | 'GET', event?: FormEvent) {
    event?.preventDefault();
    setBusy(true);
    try {
      await api(method === 'POST' ? '/discord/test' : '/discord', {
        method, headers: { 'X-CSRF-Token': csrf },
        body: method === 'PUT' ? JSON.stringify({ webhook: webhook || null, cooldown_minutes: cooldown }) : undefined,
      });
      if (method === 'PUT') setWebhook('');
      setState(await api('/discord') as Status);
      setMessage(method === 'POST' ? 'Test queued. Check Discord or refresh the status in a minute.' :
        method === 'DELETE' ? 'Webhook removed.' : method === 'PUT' ? 'Discord settings saved.' : 'Delivery status refreshed.');
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="preferences" aria-labelledby="discord-title">
    <h2 id="discord-title">Discord notifications</h2>
    {state?.enabled ? <>
      <p>Save a webhook and opt individual wishes in. Test messages are marked as tests; fare alerts identify the source and observation time.</p>
      <form onSubmit={event => { void update('PUT', event); }}>
        <div className="filter-row">
          <label>Discord webhook URL
            <input type="password" autoComplete="off" value={webhook} required={!state.configured}
              placeholder={state.configured ? 'Leave blank to keep saved webhook' : 'https://discord.com/api/webhooks/…'}
              onChange={event => setWebhook(event.target.value)} />
          </label>
          <label>Cooldown (minutes)
            <input type="number" min="5" max="1440" value={cooldown} required
              onChange={event => setCooldown(Number(event.target.value))} />
          </label>
        </div>
        <div className="wish-actions">
          <button type="submit" disabled={busy}>Save Discord settings</button>
          {state.configured && <>
            <button type="button" disabled={busy} onClick={() => { void update('POST'); }}>Send test</button>
            <button type="button" className="text-button" disabled={busy} onClick={() => { void update('GET'); }}>Refresh status</button>
            <button type="button" className="text-button" disabled={busy} onClick={() => { void update('DELETE'); }}>Remove webhook</button>
          </>}
        </div>
      </form>
      {state.status && <p>Delivery status: {state.status}</p>}
    </> : <p>{state ? 'Discord delivery is not enabled on this deployment.' : 'Loading delivery settings…'}</p>}
    {message && <p role="status">{message}</p>}
  </section>;
}
