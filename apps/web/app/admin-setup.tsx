'use client';

import Link from 'next/link';
import { useState } from 'react';

export default function AdminSetup() {
  const [token, setToken] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function changePassword(event: React.FormEvent) {
    event.preventDefault();
    setError('');
    if (password !== confirm) { setError('The passwords do not match.'); return; }
    setBusy(true);
    try {
      const response = await fetch('/api/admin/bootstrap/password', {
        method: 'POST', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ new_password: password }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(body?.detail || `Request failed (${response.status})`);
      setToken(''); setPassword(''); setConfirm(''); setDone(true);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <div className="demo-bar"><span className="status-dot" /> PROTECTED FIRST-ADMIN SETUP · DEFAULT PASSWORD LOGIN DISABLED</div>
    <header className="site-header"><Link className="brand" href="/">↗ fare<span>wander</span>.</Link><nav aria-label="Main navigation"><Link href="/discover">Discover</Link><Link href="/wishes">Dream trips</Link><Link href="/admin">Operations</Link></nav></header>
    <main className="admin-console"><section className="admin-intro"><span className="eyebrow">ONE-TIME OWNER SETUP</span><h1>Secure your<br /><em>administrator account.</em></h1><p className="intro">The initial default password cannot be used to sign in. Use the root-managed setup token and choose a new password before opening the owner console.</p></section>
      {done ? <section className="preferences"><h2>Password changed</h2><p>The initial password is disabled. Sign in to your account before opening the administrator console.</p><Link className="outline-button" href="/wishes">Go to account sign-in</Link></section> : <form className="admin-login" onSubmit={changePassword}>
        <label>Protected setup token<input type="password" autoComplete="off" value={token} onChange={event => setToken(event.target.value)} required /></label>
        <label>New password · at least 12 characters<input type="password" autoComplete="new-password" minLength={12} maxLength={128} value={password} onChange={event => setPassword(event.target.value)} required /></label>
        <label>Confirm new password<input type="password" autoComplete="new-password" minLength={12} maxLength={128} value={confirm} onChange={event => setConfirm(event.target.value)} required /></label>
        <button disabled={busy}>{busy ? 'Changing password…' : 'Change the initial password'}</button>
        {error && <p className="admin-error" role="alert">{error}</p>}
      </form>}
    </main><footer><Link className="brand" href="/">fare<span>wander</span>.</Link><p>Administrator credentials are never returned by the API.</p></footer>
  </>;
}
