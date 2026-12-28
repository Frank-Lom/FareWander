'use client';

import { FormEvent, useEffect, useState } from 'react';
type RequestApi = (path: string, init?: RequestInit) => Promise<unknown>;

type Preferences = {
  email_address: string | null; email_enabled: boolean; push_enabled: boolean;
  timezone: string; quiet_start: number; quiet_end: number; cooldown_minutes: number;
  push_subscribed: boolean; push_count: number; email_ready: boolean; push_ready: boolean;
  push_public_key: string | null;
};
type HistoryItem = { channel: string; status: string; created_at: string; failure_code: string | null };

function decodeKey(value: string) {
  const padding = '='.repeat((4 - value.length % 4) % 4);
  const decoded = atob(value.replace(/-/g, '+').replace(/_/g, '/') + padding);
  return Uint8Array.from(decoded, c => c.charCodeAt(0)).buffer as ArrayBuffer;
}

export default function NotificationSettings({ api, csrf }: { api: RequestApi; csrf: string }) {
  const [settings, setSettings] = useState<Preferences | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState('');

  async function refresh() {
    const [prefs, delivery] = await Promise.all([
      api('/notification-preferences'), api('/notifications/history'),
    ]);
    const next = prefs as Preferences;
    setSettings(next); setEmail(next.email_address || '');
    setHistory((delivery as { items: HistoryItem[] }).items);
  }
  useEffect(() => { let alive = true; Promise.all([api('/notification-preferences'), api('/notifications/history')])
    .then(([prefs, delivery]) => { if (!alive) return; const next = prefs as Preferences; setSettings(next); setEmail(next.email_address || ''); setHistory((delivery as { items: HistoryItem[] }).items); })
    .catch(() => { if (alive) setMessage('Notification settings could not be loaded.'); });
    return () => { alive = false; };
  }, [api]);

  async function save(event?: FormEvent) {
    event?.preventDefault();
    if (!settings) return;
    setBusy(true); setMessage('');
    try {
      await api('/notification-preferences', { method: 'PUT', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ email_address: email || null, email_enabled: settings.email_enabled,
          push_enabled: settings.push_enabled, timezone: settings.timezone,
          quiet_start: settings.quiet_start, quiet_end: settings.quiet_end,
          cooldown_minutes: settings.cooldown_minutes }) });
      await refresh(); setMessage('Notification preferences saved.');
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function enablePush() {
    if (!settings?.push_ready || !settings.push_public_key || !('serviceWorker' in navigator) || !('PushManager' in window)) {
      setMessage('Browser push is not configured or supported on this browser.'); return;
    }
    setBusy(true); setMessage('');
    try {
      const permission = await Notification.requestPermission();
      if (permission !== 'granted') throw new Error('Browser notification permission was not granted.');
      const registration = await navigator.serviceWorker.register('/push-sw.js');
      const ready = await navigator.serviceWorker.ready;
      let subscription = await ready.pushManager.getSubscription();
      if (!subscription) subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: decodeKey(settings.push_public_key),
      });
      await api('/notifications/push-subscription', { method: 'POST', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify(subscription.toJSON()) });
      const updated = { ...settings, push_subscribed: true, push_enabled: true };
      setSettings(updated);
      await api('/notification-preferences', { method: 'PUT', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ email_address: email || null, email_enabled: updated.email_enabled,
          push_enabled: true, timezone: updated.timezone, quiet_start: updated.quiet_start,
          quiet_end: updated.quiet_end, cooldown_minutes: updated.cooldown_minutes }) });
      setMessage('Browser push is enabled for this account.');
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function test(channel: 'email' | 'browser_push') {
    setBusy(true); setMessage('');
    try { await api(`/notifications/${channel}/test`, { method: 'POST', headers: { 'X-CSRF-Token': csrf } });
      await refresh(); setMessage('A clearly labeled demo test was queued.');
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function removePush() {
    if (!settings) return;
    setBusy(true);
    try {
      const registration = await navigator.serviceWorker.getRegistration('/');
      const subscription = await registration?.pushManager.getSubscription();
      await subscription?.unsubscribe();
      await api('/notifications/push-subscription', { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } });
      setSettings({ ...settings, push_subscribed: false, push_enabled: false });
      setMessage('Browser push subscription removed.');
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="preferences notification-preferences" aria-labelledby="notification-title">
    <span className="eyebrow">YOUR PREFERENCES</span><h2 id="notification-title">A note when a dream moves closer.</h2>
    {!settings ? <p>Loading notification settings…</p> : <>
      <p>Every message is opt-in and labeled DEMO while FareWander uses fixtures. Quiet hours and cooldowns apply to saved-trip matches.</p>
      <form onSubmit={event => { void save(event); }}>
        <div className="filter-row"><label>Email address<input type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" /></label><label>Timezone<input maxLength={64} value={settings.timezone} onChange={e => setSettings({ ...settings, timezone: e.target.value })} /></label><label>Cooldown (minutes)<input type="number" min="5" max="1440" value={settings.cooldown_minutes} onChange={e => setSettings({ ...settings, cooldown_minutes: +e.target.value })} /></label></div>
        <div className="filter-row"><label>Quiet from (hour)<input type="number" min="0" max="23" value={settings.quiet_start} onChange={e => setSettings({ ...settings, quiet_start: +e.target.value })} /></label><label>Quiet until (hour)<input type="number" min="0" max="23" value={settings.quiet_end} onChange={e => setSettings({ ...settings, quiet_end: +e.target.value })} /></label></div>
        <label className="checkbox"><input type="checkbox" checked={settings.email_enabled} disabled={!settings.email_ready} onChange={e => setSettings({ ...settings, email_enabled: e.target.checked })} />Email matches · {settings.email_ready ? 'operator configured' : 'external delivery disabled'}</label>
        <label className="checkbox"><input type="checkbox" checked={settings.push_enabled} disabled={!settings.push_ready || !settings.push_subscribed} onChange={e => setSettings({ ...settings, push_enabled: e.target.checked })} />Browser push · {settings.push_subscribed ? `${settings.push_count} subscription(s)` : settings.push_ready ? 'subscription not set up' : 'external delivery disabled'}</label>
        <div className="wish-actions"><button type="submit" disabled={busy}>Save preferences</button>{settings.push_ready && !settings.push_subscribed && <button type="button" className="outline-button" disabled={busy} onClick={() => { void enablePush(); }}>Enable browser push</button>}{settings.push_subscribed && <button type="button" className="text-button" disabled={busy} onClick={() => { void removePush(); }}>Remove browser subscription</button>}{settings.email_ready && settings.email_enabled && <button type="button" className="outline-button" disabled={busy} onClick={() => { void test('email'); }}>Test email</button>}{settings.push_ready && settings.push_enabled && <button type="button" className="outline-button" disabled={busy} onClick={() => { void test('browser_push'); }}>Test browser push</button>}</div>
      </form>
      {message && <p role="status">{message}</p>}
      <details className="delivery-history"><summary>Recent notification delivery</summary>{history.length ? <ul>{history.slice(0, 12).map((item, index) => <li key={`${item.channel}-${item.created_at}-${index}`}><b>{item.channel}</b> · {item.status}{item.failure_code && ` · ${item.failure_code}`}<small>{new Date(item.created_at).toLocaleString()}</small></li>)}</ul> : <p>No delivery attempts yet.</p>}</details>
    </>}
  </section>;
}
