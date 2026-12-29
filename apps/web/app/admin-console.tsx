'use client';

import Link from 'next/link';
import { useCallback, useState } from 'react';

type Dashboard = {
  version: string; deployment: string; uptime_seconds: number;
  resources: Record<string, number | null>;
  metrics: { searches: number; errors: number; cache_hits: number; cache_mode: string; provider_health: ProviderHealth[] };
  users: { id: string; username: string; role: string; active: boolean; must_change_password: boolean }[];
  providers: { id: string; name: string; kind: string; capabilities: string[]; limits: Record<string, number>;
    options: Record<string, unknown>; credential_configured: boolean; enabled: boolean; runtime_available: boolean; updated_at: string }[];
  provider_candidates: { kind: string; capabilities: string[] }[];
  application_settings: { registration_enabled: boolean; max_party_size: number; max_origins: number; max_destinations: number; max_search_days: number; notification_limit_per_hour: number; provider_enabled: boolean; provider_requests_per_minute: number; provider_max_concurrency: number; provider_cache_ttl_seconds: number; provider_failure_cooldown_seconds: number; observation_retention_days: number };
  schedule: { interval_seconds: number; max_wishes_per_run: number; history_days: number; audit_days: number;
    discovery_enabled: boolean; discovery_catalog_auto_update: boolean;
    discovery_budget_per_run: number; discovery_request_units_per_run: number; discovery_origins: string[];
    discovery_daily_budget: number; discovery_requests_per_minute: number;
    discovery_interactive_reserve_per_minute: number; discovery_early_booking_days: number;
    discovery_early_every_runs: number; discovery_max_stops: number; discovery_return_nights: number[];
    discovery_catalog_refresh_days: number; discovery_party: number };
  scanner: { checks_today: number; successful_observations_today: number; gowild_opportunities_today: number;
    active_route_coverage_30d_percent: number; cache_efficiency_today_percent: number;
    priority_route_last_checked_at: string | null; failed_or_partial_today: number;
    request_units_today: number; daily_request_unit_budget: number };
  route_catalog_status: { source: string; status: string; route_kind: string; route_count?: number;
    period_start?: string | null; period_end?: string | null; refreshed_at?: string; last_attempt_at?: string;
    error_type?: string; priority_route_count?: number;
    horizon_days?: number; estimated_priority_cycle_hours: number | null; estimated_full_cycle_hours: number | null };
  scan_runs: { id: string; origin: string; status: string; requested_at: string; scanned: number; queued: number; sent: number; error_type: string | null }[];
  worker: { status: string; heartbeat_at: string; last_success_at: string | null; next_scan_at: string | null } | null;
  scan_tasks: { id: string; source: string; origin: string; destination: string; travel_date: string;
    party: number; priority_tier: string; state: string; last_checked_at: string | null; updated_at: string;
    last_failure_code: string | null; provider_diagnostic: { stage?: string | null; http_status?: number | null; retry_after?: string | null } | null }[];
  route_catalog: { id: string; origin: string; destination: string; source: string; route_kind: string; last_seen: string;
    observations: number; enabled: boolean }[];
  notifications: { channels: Record<string, boolean>; ready: Record<string, boolean> };
  notification_history: { id: string; channel: string; status: string; created_at: string; failure_code: string | null }[];
  counts: Record<string, number | null>;
  flags: { maintenance?: boolean; calendar_enabled?: boolean };
  audit: { id: string; action: string; target: string; created_at: string; detail: Record<string, unknown> }[];
};
type ProviderHealth = { source: string; demo: boolean; requests_per_minute: number; requests: number;
  errors: number; cache_hits: number; latency_ms_avg: number; last_success: string | null; backing_off: boolean };

const candidates: Record<string, string[]> = {
  frontier_gowild: ['pass'], frontier_paid: ['paid'], duffel_travelport: ['paid'],
  oag_schedules: ['schedule'], flightaware_status: ['schedule', 'status'],
};

export default function AdminConsole() {
  const [token, setToken] = useState('');
  const [csrf, setCsrf] = useState('');
  const [adminUsername, setAdminUsername] = useState('');
  const [adminPassword, setAdminPassword] = useState('');
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [provider, setProvider] = useState({ name: '', kind: 'duffel_travelport', rpm: 10, ttl: 900, credential: '', authorization: '', options: '{}' });
  const [scanInterval, setScanInterval] = useState(43200);
  const [maxWishes, setMaxWishes] = useState(30);
  const [historyDays, setHistoryDays] = useState(30);
  const [auditDays, setAuditDays] = useState(90);
  const [discoveryEnabled, setDiscoveryEnabled] = useState(false);
  const [catalogAutoUpdate, setCatalogAutoUpdate] = useState(false);
  const [discoveryBudget, setDiscoveryBudget] = useState(0);
  const [discoveryDailyBudget, setDiscoveryDailyBudget] = useState(12);
  const [discoveryRunUnits, setDiscoveryRunUnits] = useState(12);
  const [discoveryRpm, setDiscoveryRpm] = useState(2);
  const [interactiveReserve, setInteractiveReserve] = useState(6);
  const [earlyDays, setEarlyDays] = useState(30);
  const [earlyEvery, setEarlyEvery] = useState(4);
  const [maxStops, setMaxStops] = useState(1);
  const [returnNights, setReturnNights] = useState('1, 2');
  const [discoveryOrigins, setDiscoveryOrigins] = useState('');
  const [catalogRefreshDays, setCatalogRefreshDays] = useState(30);
  const [discoveryParty, setDiscoveryParty] = useState(2);
  const [candidateRoutes, setCandidateRoutes] = useState('');
  const [userSearch, setUserSearch] = useState('');
  const [applicationSettings, setApplicationSettings] = useState({ registration_enabled: true, max_party_size: 9, max_origins: 8, max_destinations: 12, max_search_days: 180, notification_limit_per_hour: 20, provider_enabled: true, provider_requests_per_minute: 12, provider_max_concurrency: 1, provider_cache_ttl_seconds: 1800, provider_failure_cooldown_seconds: 300, observation_retention_days: 30 });

  const request = useCallback(async (path: string, init: RequestInit = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    const headers = new Headers(init.headers);
    headers.set('Content-Type', 'application/json');
    if (token) headers.set('Authorization', `Bearer ${token}`);
    if (csrf && !['GET', 'HEAD', 'OPTIONS'].includes(method)) headers.set('X-CSRF-Token', csrf);
    const response = await fetch(`/api${path}`, {
      ...init, cache: 'no-store', headers,
    });
    const body = response.status === 204 ? null : await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.detail || `Request failed (${response.status})`);
    return body;
  }, [token, csrf]);

  const refresh = useCallback(async () => {
    setBusy(true);
    try { const next = await request('/admin/dashboard') as Dashboard; setDashboard(next); setScanInterval(next.schedule.interval_seconds); setMaxWishes(next.schedule.max_wishes_per_run); setHistoryDays(next.schedule.history_days); setAuditDays(next.schedule.audit_days); setDiscoveryEnabled(next.schedule.discovery_enabled); setCatalogAutoUpdate(next.schedule.discovery_catalog_auto_update); setDiscoveryBudget(next.schedule.discovery_budget_per_run); setDiscoveryDailyBudget(next.schedule.discovery_daily_budget); setDiscoveryRunUnits(next.schedule.discovery_request_units_per_run); setDiscoveryRpm(next.schedule.discovery_requests_per_minute); setInteractiveReserve(next.schedule.discovery_interactive_reserve_per_minute); setEarlyDays(next.schedule.discovery_early_booking_days); setEarlyEvery(next.schedule.discovery_early_every_runs); setMaxStops(next.schedule.discovery_max_stops); setReturnNights(next.schedule.discovery_return_nights.join(', ')); setDiscoveryOrigins(next.schedule.discovery_origins.join(', ')); setCatalogRefreshDays(next.schedule.discovery_catalog_refresh_days); setDiscoveryParty(next.schedule.discovery_party); setApplicationSettings(next.application_settings); setError(''); }
    catch (reason) { setDashboard(null); setError((reason as Error).message); }
    finally { setBusy(false); }
  }, [request]);

  async function action(path: string, init: RequestInit, message: string) {
    setBusy(true); setError(''); setNotice('');
    try { await request(path, init); setNotice(message); await refresh(); }
    catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function loginAccount(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const response = await fetch('/api/auth/login', { method: 'POST', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: adminUsername, password: adminPassword }) });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(body?.detail || `Request failed (${response.status})`);
      setCsrf(body.csrf_token); setAdminPassword(''); setToken('');
      const dashboardResponse = await fetch('/api/admin/dashboard', { cache: 'no-store' });
      const dashboardBody = await dashboardResponse.json().catch(() => null);
      if (!dashboardResponse.ok) throw new Error(dashboardBody?.detail || 'Administrator access denied.');
      const next = dashboardBody as Dashboard;
      setDashboard(next); setScanInterval(next.schedule.interval_seconds); setMaxWishes(next.schedule.max_wishes_per_run);
      setHistoryDays(next.schedule.history_days); setAuditDays(next.schedule.audit_days);
      setDiscoveryEnabled(next.schedule.discovery_enabled); setDiscoveryBudget(next.schedule.discovery_budget_per_run);
      setDiscoveryDailyBudget(next.schedule.discovery_daily_budget); setDiscoveryRunUnits(next.schedule.discovery_request_units_per_run); setDiscoveryRpm(next.schedule.discovery_requests_per_minute);
      setInteractiveReserve(next.schedule.discovery_interactive_reserve_per_minute); setEarlyDays(next.schedule.discovery_early_booking_days);
      setEarlyEvery(next.schedule.discovery_early_every_runs); setMaxStops(next.schedule.discovery_max_stops); setReturnNights(next.schedule.discovery_return_nights.join(', '));
      setCatalogAutoUpdate(next.schedule.discovery_catalog_auto_update); setDiscoveryOrigins(next.schedule.discovery_origins.join(', ')); setCatalogRefreshDays(next.schedule.discovery_catalog_refresh_days); setDiscoveryParty(next.schedule.discovery_party); setApplicationSettings(next.application_settings);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function findUsers() {
    try { setDashboard(await request(`/admin/dashboard?q=${encodeURIComponent(userSearch)}`) as Dashboard); }
    catch (reason) { setError((reason as Error).message); }
  }

  async function lockConsole() {
    if (csrf) {
      try { await request('/auth/logout', { method: 'POST' }); } catch { /* Clear local console state even if the session expired. */ }
    }
    setDashboard(null); setToken(''); setCsrf(''); setAdminUsername(''); setAdminPassword('');
  }

  async function saveProvider(event: React.FormEvent) {
    event.preventDefault();
    try {
      const options = JSON.parse(provider.options);
      await action('/admin/providers', { method: 'POST', body: JSON.stringify({
        name: provider.name, kind: provider.kind, capabilities: candidates[provider.kind],
        requests_per_minute: Number(provider.rpm), ttl_seconds: Number(provider.ttl),
        credential: provider.credential || null, authorization_reference: provider.authorization || null,
        options, enabled: false,
      }) }, 'Provider configuration stored encrypted and kept disabled.');
    } catch (reason) { setError(reason instanceof SyntaxError ? 'Provider options must be valid JSON.' : (reason as Error).message); }
    setProvider(p => ({ ...p, credential: '' }));
  }

  return <>
    <div className="demo-bar"><span className="status-dot" /> PRIVATE OWNER CONSOLE · UPSTREAM SCANS REMAIN BOUNDED</div>
    <header className="site-header"><Link className="brand" href="/">↗ fare<span>wander</span>.</Link><nav aria-label="Main navigation"><Link href="/discover">Discover</Link><Link href="/wishes">Dream trips</Link><Link href="/diagnostics">Diagnostics</Link></nav><button className="account-button" onClick={() => { void lockConsole(); }}>Lock console</button></header>
    <main className="admin-console">
      <section className="admin-intro"><span className="eyebrow">PRIVATE OPERATIONS</span><h1>Make the details<br /><em>work for you.</em></h1><p className="intro">Provider credentials stay protected. The configured live provider uses bounded, shared-cache requests and may return incomplete observations.</p></section>
      {!dashboard ? <><form className="admin-login" onSubmit={loginAccount}>
        <h2>Administrator account</h2>
        <label>Username<input autoComplete="username" value={adminUsername} onChange={event => setAdminUsername(event.target.value)} required /></label>
        <label>Password<input type="password" autoComplete="current-password" value={adminPassword} onChange={event => setAdminPassword(event.target.value)} required /></label>
        <button disabled={busy || !adminUsername || !adminPassword}>{busy ? 'Checking…' : 'Open administrator console'}</button>
        {error && <p className="admin-error" role="alert">{error}</p>}
      </form><details className="admin-login"><summary>Use the protected operator token</summary>
        <label>Operator token<input type="password" autoComplete="off" value={token} onChange={event => setToken(event.target.value)} /></label>
        <button type="button" disabled={!token || busy} onClick={() => { void refresh(); }}>{busy ? 'Checking…' : 'Open private console'}</button>
      </details></> : <>
        <div className="admin-topline"><p>Version {dashboard.version} · deployment <code>{dashboard.deployment.slice(0, 12)}</code> · up {Math.round(dashboard.uptime_seconds / 60)} min</p><button className="outline-button" disabled={busy} onClick={() => { void refresh(); }}>Refresh</button></div>
        {error && <p className="admin-error" role="alert">{error}</p>}{notice && <p className="admin-notice" role="status">{notice}</p>}
        <section className="admin-stats" aria-label="Application metrics">
          <article><span>Accounts</span><strong>{dashboard.counts.users ?? '—'}</strong><small>{dashboard.counts.active_users ?? '—'} active</small></article>
          <article><span>Searches</span><strong>{dashboard.metrics.searches}</strong><small>{dashboard.metrics.cache_hits} cache hits · {dashboard.metrics.cache_mode}</small></article>
          <article><span>Errors</span><strong>{dashboard.metrics.errors}</strong><small>API process since restart</small></article>
          <article><span>Storage</span><strong>{dashboard.counts.database_bytes == null ? '—' : `${(dashboard.counts.database_bytes / 1048576).toFixed(1)} MB`}</strong><small>{dashboard.counts.observations} fare observations</small></article>
        </section>

        <section className="admin-section"><div className="section-title"><div><span className="eyebrow">SUPPLY</span><h2>Providers</h2></div><span className="admin-badge">{dashboard.metrics.provider_health.some(item => !item.demo) ? 'LIVE PROVIDER ACTIVE' : 'NO LIVE PROVIDER'}</span></div>
          <p>The configured provider state is shown below. Schedule feeds describe planned service and never confirm seats or fares.</p>
          <div className="admin-table-wrap"><table><thead><tr><th>Source</th><th>Scope</th><th>Request rate</th><th>Calls / errors</th><th>Cached</th><th>Latency</th><th>Last success</th><th>State</th></tr></thead><tbody>{dashboard.metrics.provider_health.map(source => <tr key={source.source}><th>{source.source}{source.demo && <small>DEMO</small>}</th><td> {source.demo ? 'Synthetic fares' : 'Unverified'}</td><td>{source.requests_per_minute || 'Local'}/min</td><td>{source.requests} / {source.errors}</td><td>{source.cache_hits}</td><td>{source.latency_ms_avg} ms avg</td><td>{source.last_success ? new Date(source.last_success).toLocaleString() : '—'}</td><td>{source.backing_off ? 'Backoff' : 'Ready'}</td></tr>)}</tbody></table></div>
          {dashboard.providers.map(item => <div className="provider-saved" key={item.id}><b>{item.name}</b><span>{item.kind} · {item.capabilities.join(', ')}</span><span>{item.limits.requests_per_minute}/min · TTL {item.limits.ttl_seconds}s · {JSON.stringify(item.options)}</span><span>Credential {item.credential_configured ? 'encrypted and set' : 'not set'}</span><span>{item.enabled ? (item.runtime_available ? 'Enabled · runtime available' : 'Enabled · runtime unavailable') : 'Disabled'}</span><button className="text-button" disabled={busy} onClick={() => { void action(`/admin/providers/${item.id}`, { method: 'DELETE' }, 'Provider configuration removed.'); }}>Remove</button></div>)}
          <form className="provider-form" onSubmit={event => { void saveProvider(event); }}><h3>Add provider configuration</h3><div className="admin-form-grid"><label>Name<input required minLength={2} maxLength={80} value={provider.name} onChange={e => setProvider({ ...provider, name: e.target.value })} /></label><label>Provider type<select value={provider.kind} onChange={e => setProvider({ ...provider, kind: e.target.value })}>{dashboard.provider_candidates.map(p => <option key={p.kind} value={p.kind}>{p.kind} · {p.capabilities.join(', ')}</option>)}</select></label><label>Requests per minute<input type="number" min="1" max="1000" value={provider.rpm} onChange={e => setProvider({ ...provider, rpm: +e.target.value })} /></label><label>Cache TTL, seconds<input type="number" min="30" max="86400" value={provider.ttl} onChange={e => setProvider({ ...provider, ttl: +e.target.value })} /></label><label>Credential (never displayed)<input type="password" autoComplete="new-password" value={provider.credential} onChange={e => setProvider({ ...provider, credential: e.target.value })} /></label><label>Written authorization reference<input maxLength={120} value={provider.authorization} onChange={e => setProvider({ ...provider, authorization: e.target.value })} /></label><label>Non-secret provider options · JSON<textarea rows={2} value={provider.options} onChange={e => setProvider({ ...provider, options: e.target.value })} /></label></div><button disabled={busy || !provider.name}>Save disabled configuration</button></form>
        </section>

        <section className="admin-section"><span className="eyebrow">ROUTE COVERAGE</span><h2>Candidate and observed routes</h2><p>{dashboard.counts.candidate_routes ?? 0} historical/operator candidates · {dashboard.counts.provider_observed_routes ?? 0} provider-observed routes. The BTS catalog is historical route evidence only. It does not confirm current service, schedules, fares or inventory.</p><p>Catalog: {dashboard.route_catalog_status.status} · {dashboard.route_catalog_status.period_start || 'no period'} to {dashboard.route_catalog_status.period_end || 'no period'} · refreshed {dashboard.route_catalog_status.refreshed_at ? new Date(dashboard.route_catalog_status.refreshed_at).toLocaleString() : 'not yet'}{dashboard.route_catalog_status.error_type ? ` · ${dashboard.route_catalog_status.error_type}` : ''}. Priority routes: {dashboard.route_catalog_status.priority_route_count ?? 0} · priority {dashboard.route_catalog_status.horizon_days ?? 14}-day coverage estimate: {dashboard.route_catalog_status.estimated_priority_cycle_hours == null ? 'not scheduled' : `${Math.ceil(dashboard.route_catalog_status.estimated_priority_cycle_hours / 24)} days`} · full catalog {dashboard.route_catalog_status.horizon_days ?? 14}-day coverage estimate: {dashboard.route_catalog_status.estimated_full_cycle_hours == null ? 'not scheduled' : `${Math.ceil(dashboard.route_catalog_status.estimated_full_cycle_hours / 24)} days`} at current budget.</p><form className="provider-form" onSubmit={async event => { event.preventDefault(); try { const parsed = JSON.parse(candidateRoutes); if (!Array.isArray(parsed.routes)) throw new Error('Use a JSON routes array.'); const response = await request('/admin/route-candidates', { method: 'POST', body: JSON.stringify(parsed) }); setNotice(`${response.accepted} route candidates saved; they are not confirmed service or inventory.`); setCandidateRoutes(''); await refresh(); } catch (reason) { setError(reason instanceof SyntaxError ? 'Candidate routes must be valid JSON.' : (reason as Error).message); } }}><label>Operator route candidates · up to 3000 pairs<textarea rows={3} value={candidateRoutes} onChange={event => setCandidateRoutes(event.target.value)} placeholder={'{"routes":["DFW-LAS","DFW-MCO"]}'} /></label><button disabled={busy || !candidateRoutes}>Import unverified candidates</button></form><div className="admin-table-wrap"><table><thead><tr><th>Route</th><th>Kind</th><th>Source</th><th>Observations</th><th>Last seen</th><th>Explore</th></tr></thead><tbody>{dashboard.route_catalog.map(route => <tr key={route.id}><th>{route.origin} → {route.destination}</th><td>{route.route_kind === 'candidate' ? 'Candidate · unverified' : 'Provider observed · unofficial'}</td><td>{route.source}</td><td>{route.observations}</td><td>{new Date(route.last_seen).toLocaleString()}</td><td><button className="text-button" disabled={busy} onClick={() => { void action(`/admin/routes/${route.id}`, { method: 'PATCH', body: JSON.stringify({ enabled: !route.enabled }) }, route.enabled ? 'Route hidden from anywhere search.' : 'Route included in anywhere search.'); }}>{route.enabled ? 'Included' : 'Hidden'}</button></td></tr>)}</tbody></table></div></section>

        <div className="admin-columns"><section className="admin-section"><span className="eyebrow">PEOPLE</span><h2>Accounts and roles</h2><label>Find account<input value={userSearch} onChange={e => setUserSearch(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); void findUsers(); } }} /><button type="button" className="text-button" onClick={() => { void findUsers(); }}>Search accounts</button></label><div className="admin-table-wrap"><table><thead><tr><th>Username</th><th>Role</th><th>Status</th><th>Change</th></tr></thead><tbody>{dashboard.users.map(user => <tr key={user.id}><th>{user.username}</th><td><select aria-label={`Role for ${user.username}`} value={user.role} onChange={e => { void action(`/admin/users/${user.id}`, { method: 'PATCH', body: JSON.stringify({ role: e.target.value }) }, 'Account role updated.'); }}><option value="user">User</option><option value="admin">Admin</option></select></td><td>{user.active ? 'Active' : 'Disabled'}{user.must_change_password ? ' · password change pending' : ''}</td><td><button className="text-button" disabled={busy} onClick={() => { void action(`/admin/users/${user.id}`, { method: 'PATCH', body: JSON.stringify({ active: !user.active }) }, user.active ? 'Account disabled.' : 'Account reactivated.'); }}>{user.active ? 'Disable account' : 'Reactivate'}</button><button type="button" className="text-button" disabled={busy} onClick={() => { const password = window.prompt(`Set a new password for ${user.username} (12 to 128 characters). Existing sessions will be signed out.`); if (password) void action(`/admin/users/${user.id}/password`, { method: 'PUT', body: JSON.stringify({ new_password: password }) }, 'Password reset; all existing sessions were revoked.'); }}>Reset password</button></td></tr>)}</tbody></table></div></section>
        <section className="admin-section"><span className="eyebrow">APPLICATION CONFIGURATION</span><h2>Runtime limits</h2><p>Saved in PostgreSQL and applied to new registration and provider requests immediately. Provider concurrency remains single-request.</p><form className="schedule-form" onSubmit={event => { event.preventDefault(); void action('/admin/application-settings', { method: 'PUT', body: JSON.stringify(applicationSettings) }, 'Application settings updated.'); }}><label className="admin-toggle"><input type="checkbox" checked={applicationSettings.registration_enabled} onChange={e => setApplicationSettings({ ...applicationSettings, registration_enabled: e.target.checked })} />Public registration enabled</label><label>Maximum travelers<input type="number" min="1" max="9" value={applicationSettings.max_party_size} onChange={e => setApplicationSettings({ ...applicationSettings, max_party_size: +e.target.value })} /></label><label>Maximum origins per search<input type="number" min="1" max="8" value={applicationSettings.max_origins} onChange={e => setApplicationSettings({ ...applicationSettings, max_origins: +e.target.value })} /></label><label>Maximum destinations per search<input type="number" min="1" max="12" value={applicationSettings.max_destinations} onChange={e => setApplicationSettings({ ...applicationSettings, max_destinations: +e.target.value })} /></label><label>Maximum search horizon · days<input type="number" min="1" max="365" value={applicationSettings.max_search_days} onChange={e => setApplicationSettings({ ...applicationSettings, max_search_days: +e.target.value })} /></label><label>Notification budget · per user/hour<input type="number" min="1" max="120" value={applicationSettings.notification_limit_per_hour} onChange={e => setApplicationSettings({ ...applicationSettings, notification_limit_per_hour: +e.target.value })} /></label><label className="admin-toggle"><input type="checkbox" checked={applicationSettings.provider_enabled} onChange={e => setApplicationSettings({ ...applicationSettings, provider_enabled: e.target.checked })} />Live provider enabled</label><label>Provider request budget · requests/minute<input type="number" min="1" max="60" value={applicationSettings.provider_requests_per_minute} onChange={e => setApplicationSettings({ ...applicationSettings, provider_requests_per_minute: +e.target.value })} /></label><label>Provider cache expiry · seconds<input type="number" min="300" max="21600" value={applicationSettings.provider_cache_ttl_seconds} onChange={e => setApplicationSettings({ ...applicationSettings, provider_cache_ttl_seconds: +e.target.value })} /></label><label>Provider failure cooldown · seconds<input type="number" min="30" max="86400" value={applicationSettings.provider_failure_cooldown_seconds} onChange={e => setApplicationSettings({ ...applicationSettings, provider_failure_cooldown_seconds: +e.target.value })} /></label><label>Provider concurrency · single request<input type="number" value={applicationSettings.provider_max_concurrency} disabled /></label><label>Observation retention · days<input type="number" min="1" max="90" value={applicationSettings.observation_retention_days} onChange={e => setApplicationSettings({ ...applicationSettings, observation_retention_days: +e.target.value })} /></label><button className="outline-button" disabled={busy}>Save application limits</button></form></section>
        <section className="admin-section"><span className="eyebrow">SCANS</span><h2>Worker and schedule</h2><p>Worker: <b>{dashboard.worker?.status || 'No heartbeat yet'}</b> · last seen {dashboard.worker ? new Date(dashboard.worker.heartbeat_at).toLocaleString() : '—'} · next scheduled check {dashboard.worker?.next_scan_at ? new Date(dashboard.worker.next_scan_at).toLocaleString() : 'pending first cycle'}</p><p>Open work · scans {dashboard.counts.scan_queued ?? 0} queued / {dashboard.counts.scan_running ?? 0} running · candidate routes {dashboard.counts.candidate_routes ?? 0} · email/push {dashboard.counts.delivery_pending ?? 0} · Discord {dashboard.counts.discord_pending ?? 0} · delivery failures {dashboard.counts.delivery_failed ?? 0}</p><form className="schedule-form" onSubmit={event => { event.preventDefault(); void action('/admin/schedule', { method: 'PUT', body: JSON.stringify({ interval_seconds: scanInterval, max_wishes_per_run: maxWishes, history_days: historyDays, audit_days: auditDays, discovery_enabled: discoveryEnabled, discovery_catalog_auto_update: catalogAutoUpdate, discovery_budget_per_run: discoveryBudget, discovery_daily_budget: discoveryDailyBudget, discovery_request_units_per_run: discoveryRunUnits, discovery_requests_per_minute: discoveryRpm, discovery_interactive_reserve_per_minute: interactiveReserve, discovery_early_booking_days: earlyDays, discovery_early_every_runs: earlyEvery, discovery_max_stops: maxStops, discovery_return_nights: returnNights.split(',').map(value => Number(value.trim())).filter(Boolean), discovery_origins: discoveryOrigins.split(',').map(value => value.trim()).filter(Boolean), discovery_catalog_refresh_days: catalogRefreshDays, discovery_party: discoveryParty }) }, 'Scan schedule updated.'); }}><label>Scan interval (seconds)<input type="number" min="300" max="86400" value={scanInterval} onChange={e => setScanInterval(+e.target.value)} /></label><label>Wishes per scan<input type="number" min="1" max="30" value={maxWishes} onChange={e => setMaxWishes(+e.target.value)} /></label><label>Fare history (days)<input type="number" min="1" max="90" value={historyDays} onChange={e => setHistoryDays(+e.target.value)} /></label><label>Admin audit (days)<input type="number" min="1" max="365" value={auditDays} onChange={e => setAuditDays(+e.target.value)} /></label><label className="admin-toggle"><input type="checkbox" checked={discoveryEnabled} onChange={e => setDiscoveryEnabled(e.target.checked)} />Operator candidate discovery enabled</label><label className="admin-toggle"><input type="checkbox" checked={catalogAutoUpdate} onChange={e => setCatalogAutoUpdate(e.target.checked)} />Refresh public BTS historical candidates automatically</label><label>Checks per scan · max 6<input type="number" min="0" max="6" value={discoveryBudget} onChange={e => setDiscoveryBudget(+e.target.value)} /></label><label>Provider request units per scan<input type="number" min="0" max="120" value={discoveryRunUnits} onChange={e => setDiscoveryRunUnits(+e.target.value)} /></label><label>Provider request units per day<input type="number" min="0" max="120" value={discoveryDailyBudget} onChange={e => setDiscoveryDailyBudget(+e.target.value)} /></label><label>Scanner request units per minute<input type="number" min="0" max="12" value={discoveryRpm} onChange={e => setDiscoveryRpm(+e.target.value)} /></label><label>Reserved interactive units per minute<input type="number" min="1" max="60" value={interactiveReserve} onChange={e => setInteractiveReserve(+e.target.value)} /></label><label>Early booking target · days<input type="number" min="0" max="180" value={earlyDays} onChange={e => setEarlyDays(+e.target.value)} /></label><label>Early scan cadence · every N runs<input type="number" min="1" max="30" value={earlyEvery} onChange={e => setEarlyEvery(+e.target.value)} /></label><label>GoWild return stay nights · comma separated<input value={returnNights} onChange={e => setReturnNights(e.target.value)} /></label><label>Maximum stops in background searches<input type="number" min="0" max="2" value={maxStops} onChange={e => setMaxStops(+e.target.value)} /></label><label>Catalog refresh (days)<input type="number" min="14" max="90" value={catalogRefreshDays} onChange={e => setCatalogRefreshDays(+e.target.value)} /></label><label>Discovery party size<input type="number" min="1" max="9" value={discoveryParty} onChange={e => setDiscoveryParty(+e.target.value)} /></label><label>Priority origins · comma separated<input value={discoveryOrigins} onChange={e => setDiscoveryOrigins(e.target.value.toUpperCase())} placeholder="Owner-selected airports, e.g. DFW" /></label><button className="outline-button" disabled={busy}>Save schedule</button><button disabled={busy} type="button" onClick={() => { void action('/admin/scans', { method: 'POST' }, 'Scan queued for the private worker.'); }}>Run scan now</button></form><div className="admin-table-wrap"><table><thead><tr><th>Origin</th><th>Status</th><th>Requested</th><th>Wishes</th><th>Alerts</th><th>Sends</th></tr></thead><tbody>{dashboard.scan_runs.map(run => <tr key={run.id}><td>{run.origin}</td><td>{run.status}{run.error_type && ` · ${run.error_type}`}</td><td>{new Date(run.requested_at).toLocaleString()}</td><td>{run.scanned}</td><td>{run.queued}</td><td>{run.sent}</td></tr>)}</tbody></table></div><h3>Scanner performance</h3><p>Today: {dashboard.scanner.checks_today} checks · {dashboard.scanner.successful_observations_today} successful · {dashboard.scanner.gowild_opportunities_today} GoWild observations · {dashboard.scanner.failed_or_partial_today} failed/partial · {dashboard.scanner.request_units_today}/{dashboard.scanner.daily_request_unit_budget} request units.</p><p>30 day active route coverage {dashboard.scanner.active_route_coverage_30d_percent}% · today cache efficiency {dashboard.scanner.cache_efficiency_today_percent}% · priority route last checked {dashboard.scanner.priority_route_last_checked_at ? new Date(dashboard.scanner.priority_route_last_checked_at).toLocaleString() : 'not checked'}.</p><h3>Selected route/date work</h3><p>Only bounded tasks selected for recent wish scans are listed. Partial checks never count as confirmed no availability.</p><div className="admin-table-wrap"><table><thead><tr><th>Route/date</th><th>Party</th><th>Priority</th><th>State</th><th>Provider error</th><th>Last check</th></tr></thead><tbody>{dashboard.scan_tasks.map(task => <tr key={task.id}><th>{task.origin} → {task.destination} · {task.travel_date}</th><td>{task.party}</td><td>{task.priority_tier}</td><td>{task.state}</td><td>{task.last_failure_code ? [task.last_failure_code, task.provider_diagnostic?.stage, task.provider_diagnostic?.http_status ? `HTTP ${task.provider_diagnostic.http_status}` : null].filter(Boolean).join(' · ') : '—'}</td><td>{task.last_checked_at ? new Date(task.last_checked_at).toLocaleString() : 'Queued'}</td></tr>)}</tbody></table></div></section></div>

        <div className="admin-columns"><section className="admin-section"><span className="eyebrow">NOTIFICATIONS</span><h2>Delivery switches</h2><p>Per-user opt-in stays separate. A channel cannot be enabled until protected config and the explicit egress overlay are present.</p>{(['discord', 'email', 'browser_push'] as const).map(channel => <label className="admin-toggle" key={channel}><input type="checkbox" checked={dashboard.notifications.channels[channel] || false} disabled={!dashboard.notifications.ready[channel] || busy} onChange={e => { void action('/admin/notifications', { method: 'PUT', body: JSON.stringify({ ...dashboard.notifications.channels, [channel]: e.target.checked }) }, `${channel} setting saved.`); }} />{channel.replace('_', ' ')} · {dashboard.notifications.ready[channel] ? 'protected config ready' : 'not configured'}{dashboard.notifications.channels[channel] ? ' · enabled' : ' · disabled'}</label>)}<div className="admin-table-wrap"><table><thead><tr><th>Channel</th><th>Status</th><th>Time</th><th>Failure code</th></tr></thead><tbody>{dashboard.notification_history.map(item => <tr key={item.id}><td>{item.channel}</td><td>{item.status}</td><td>{new Date(item.created_at).toLocaleString()}</td><td>{item.failure_code || '—'}</td></tr>)}</tbody></table></div></section>
        <section className="admin-section"><span className="eyebrow">GUARDRAILS</span><h2>Features and maintenance</h2><label className="admin-toggle"><input type="checkbox" checked={dashboard.flags.maintenance || false} disabled={busy} onChange={e => { void action('/admin/flags', { method: 'PUT', body: JSON.stringify({ ...dashboard.flags, maintenance: e.target.checked }) }, e.target.checked ? 'Maintenance mode enabled.' : 'Maintenance mode disabled.'); }} />Maintenance mode</label><label className="admin-toggle"><input type="checkbox" checked={dashboard.flags.calendar_enabled !== false} disabled={busy} onChange={e => { void action('/admin/flags', { method: 'PUT', body: JSON.stringify({ ...dashboard.flags, calendar_enabled: e.target.checked }) }, e.target.checked ? 'Search calendar enabled.' : 'Search calendar hidden.'); }} />Interactive search calendar</label><p>Admin and readiness endpoints stay available. Public API requests receive 503 while maintenance is enabled.</p><div className="resource-lines">{Object.entries(dashboard.resources).map(([key, value]) => <p key={key}><span>{key.replaceAll('_', ' ')}</span><b>{value == null ? 'Not available' : key.endsWith('_bytes') ? `${(value / 1048576).toFixed(1)} MB` : value}</b></p>)}</div><p>Database: {dashboard.counts.database_bytes == null ? 'size unavailable' : `${(dashboard.counts.database_bytes / 1048576).toFixed(1)} MB`} · {dashboard.counts.changes} fare changes retained · {dashboard.schedule.history_days} days</p></section></div>
        <section className="admin-section"><span className="eyebrow">ACCOUNTABILITY</span><h2>Administrative activity</h2><div className="admin-table-wrap"><table><thead><tr><th>Action</th><th>Target</th><th>Details</th><th>Time</th></tr></thead><tbody>{dashboard.audit.map(item => <tr key={item.id}><th>{item.action}</th><td>{item.target}</td><td>{JSON.stringify(item.detail)}</td><td>{new Date(item.created_at).toLocaleString()}</td></tr>)}</tbody></table></div></section>
      </>}
    </main>
    <footer><Link className="brand" href="/">fare<span>wander</span>.</Link><p>Private console. No airline data is exposed here.</p></footer>
  </>;
}
