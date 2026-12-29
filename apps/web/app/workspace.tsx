'use client';
import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import FareCalendar, { type CalendarDay } from './fare-calendar';
import DiscordSettings from './discord-settings';
import NotificationSettings from './notification-settings';

type History = {
  observations: { label: string; source: string; demo: boolean; fare_mode: string; current_cents: number | null;
    party: number; available: boolean; first_seen: string; last_seen: string }[];
  changes: { label: string; demo: boolean; changed_at: string; old_cents: number | null;
    new_cents: number | null; available: boolean }[];
};

type Segment = { origin: string; destination: string; departure: string; arrival: string; flight_number: string; base_cents: number; taxes_cents: number | null; mandatory_fees_cents: number | null; baggage_cents: number | null };
type Quote = { segments: Segment[]; fare_mode: string; fare_tier: string | null; reported_total_cents: number | null; price_basis: 'per_person' | 'party_total' | 'unknown'; capacity: number; remaining_seats: number | null; inventory_status: 'reported_sufficient' | 'reported_insufficient' | 'unknown' | 'not_applicable'; booking_url: string | null; miles: number | null; miles_fees_cents: number | null; source: string; confidence: string; observed_at: string; conditions: string };
type Trip = { id: string; outbound: Quote; inbound: Quote | null; party: number; total_cents: number | null; per_person_cents: number | null; outbound_party_cents: number | null; award_miles_per_person: number | null; award_miles_party: number | null; booking_url: string | null; source: string; confidence: string; demo: boolean; stay_hours: number | null; fare_mode: string; return_status: string; alternate_return: boolean };
type Search = { origins: string[]; destinations: string[]; start_date: string; end_date: string; return_end_date: string | null; alternate_returns: boolean; return_fare: 'any' | 'paid' | 'pass' | 'award'; party: number; trip_type: string; fare_mode: string; min_stay_hours: number; max_stay_hours: number | null; max_stops: number; max_total_cents: number | null; departure_after: string; departure_before: string; arrival_after: string; arrival_before: string; return_after: string; return_before: string; return_arrival_after: string; return_arrival_before: string; sort: string };
type Alerts = { enabled: boolean; discord?: boolean; email?: boolean; browser_push?: boolean; timezone: string; quiet_start: number; quiet_end: number; minimum_drop_cents: number; discord_webhook_ids?: string[] };
type Wish = { id: string; name: string; search: Search; alerts: Alerts };
type UserFareObservation = { id: string; claimed_provider: string; origin: string; destination: string; date: string;
  source: string; source_note: string | null; cash_fares: Record<string, { reported_cents: number; party_total_cents: number }>;
  award: { miles: number; party_miles: number; cash_fees_cents: number | null; party_cash_fees_cents: number | null } | null; observed_at: string | null };
type AccountPreferences = { home_origin: string | null; nearby_origins: string[]; favorite_destinations: string[]; party_size: number; gowild_pass: boolean };
type ProviderStatus = { source: string; fetched_at: string; expires_at: string; complete: boolean };
function chicagoDateAfter(days: number) {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', year: 'numeric', month: 'numeric', day: 'numeric' }).formatToParts(new Date());
  const part = Object.fromEntries(parts.map(value => [value.type, Number(value.value)]));
  return new Date(Date.UTC(part.year, part.month - 1, part.day + days)).toISOString().slice(0, 10);
}
const defaults: Search = { origins: ['DFW'], destinations: ['LAS', 'DTW', 'SRQ', 'MCO', 'JFK'], start_date: chicagoDateAfter(1), end_date: chicagoDateAfter(3), return_end_date: chicagoDateAfter(3), alternate_returns: false, return_fare: 'any', party: 2, trip_type: 'round_trip', fare_mode: 'mixed', min_stay_hours: 0, max_stay_hours: 48, max_stops: 1, max_total_cents: null, departure_after: '00:00', departure_before: '23:59', arrival_after: '00:00', arrival_before: '23:59', return_after: '00:00', return_before: '23:59', return_arrival_after: '00:00', return_arrival_before: '23:59', sort: 'price' };
const cities: Record<string, string> = { LAS: 'Las Vegas', DTW: 'Detroit', SRQ: 'Sarasota', TPA: 'Tampa', JFK: 'New York', LGA: 'New York', EWR: 'Newark', DEN: 'Denver', MCO: 'Orlando', DFW: 'Dallas–Fort Worth' };
const zones: Record<string, string> = { DFW: 'America/Chicago', LAS: 'America/Los_Angeles', DEN: 'America/Denver', DTW: 'America/Detroit' };
const internationalFixtureDestinations = new Set<string>();
const descriptions: Record<string, string> = { LAS: 'A little desert, a little after dark.', DTW: 'Good food. Great art. A fresh perspective.', SRQ: 'Trade your routine for a little Gulf breeze.', JFK: 'Your next New York minute.', LGA: 'A city with a thousand possibilities.', EWR: 'A new way into the city.', DEN: 'Follow the mountains west.', MCO: 'Make room for a little sunshine.' };
const money = (n: number | null) => n === null ? 'Unknown' : new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(n / 100);
const fareTier = (tier: string | null, mode: string) => ({ go_wild: 'GoWild', standard: 'Standard', discounted: 'Discount Den', award: 'Award' }[tier || ''] || mode);
function inventoryLabel(quote: Quote, party: number) {
  if (quote.fare_mode !== 'pass') return '';
  if (quote.remaining_seats === null || quote.inventory_status === 'unknown') {
    return `Remaining GoWild seats unknown · fare returned for requested party of ${party}`;
  }
  if (quote.remaining_seats < party || quote.inventory_status === 'reported_insufficient') {
    return `Insufficient reported GoWild seats · ${quote.remaining_seats} for ${party} travelers`;
  }
  return `Provider reported ${quote.remaining_seats} GoWild seats · recheck before booking`;
}
function legTotal(quote: Quote) {
  if (quote.reported_total_cents !== null) {
    if (quote.price_basis === 'unknown') return null;
    return quote.price_basis === 'party_total' ? Math.round(quote.reported_total_cents / Math.max(1, quote.capacity)) : quote.reported_total_cents;
  }
  let total = 0;
  for (const segment of quote.segments) {
    if (segment.taxes_cents === null || segment.mandatory_fees_cents === null) return null;
    total += segment.base_cents + segment.taxes_cents + segment.mandatory_fees_cents;
  }
  return total;
}
const when = (dt: string, airport: string) => new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: zones[airport] || 'America/New_York', timeZoneName: 'short' }).format(new Date(dt));
function windowCountdown(dt: string, origin: string, destination: string) {
  const zone = zones[origin] || 'America/New_York';
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: zone, year: 'numeric', month: 'numeric', day: 'numeric' }).formatToParts(new Date(dt));
  const date: Record<string, number> = Object.fromEntries(parts.map(part => [part.type, Number(part.value)]));
  const leadDays = internationalFixtureDestinations.has(destination) ? 10 : 1;
  const opens = Date.UTC(date.year, date.month - 1, date.day - leadDays);
  const todayParts = new Intl.DateTimeFormat('en-US', { timeZone: zone, year: 'numeric', month: 'numeric', day: 'numeric' }).formatToParts(new Date());
  const today: Record<string, number> = Object.fromEntries(todayParts.map(part => [part.type, Number(part.value)]));
  const days = Math.ceil((opens - Date.UTC(today.year, today.month - 1, today.day)) / 86400000);
  return days > 0 ? `Standard domestic window opens in ${days} day${days === 1 ? '' : 's'}` : 'Standard domestic booking window is open by date';
}
const codes = (value: string) => value.split(',').map(v => v.trim().toUpperCase()).filter(Boolean);
const statusText: Record<string, string> = { eligible_not_booked: 'Eligible fare · not booked', confirmed_eligible_fare_observed: 'Fare observed · not reserved', not_yet_in_booking_window: 'Outside booking window · no inventory claim', not_found: 'Return not found · incomplete trip', unknown: 'Return unknown / not requested' };

async function api(path: string, init?: RequestInit) {
  const response = await fetch(`/api${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const validationMessage = Array.isArray(body.detail) && body.detail[0]?.msg;
    throw new Error(typeof body.detail === 'string' ? body.detail :
      typeof validationMessage === 'string' ? validationMessage.replace(/^Value error, /, '') :
      'Check your search fields and try again.');
  }
  return response.status === 204 ? null : response.json();
}

function ResultCard({ trip, oneWay, onSave, onPaidReturn }: {
  trip: Trip; oneWay: boolean; onSave: () => void; onPaidReturn?: () => void;
}) {
  const out = trip.outbound.segments, first = out[0], last = out[out.length - 1];
  const destination = last.destination;
  const returnAirport = trip.inbound?.segments[0].origin || destination;
  return <article className={`trip-card destination-${destination}`}>
    <div className="destination-art" aria-hidden="true"><span className="art-orbit" /><span className="art-sun" /><span className="art-hill hill-one" /><span className="art-hill hill-two" /><span className="art-caption">{destination} / A CHANGE OF SCENERY</span></div>
    <div className="trip-content"><div className="card-top"><span className="tag">{trip.demo ? 'DEMO' : 'UNOFFICIAL OBSERVATION'} · {trip.fare_mode === 'mixed' ? 'PASS + PAID' : `${trip.fare_mode.toUpperCase()} FARE`}</span><button className="icon-button" onClick={onSave} aria-label={`Save ${cities[destination] || destination} trip`}>♡</button></div>
      <h3>{cities[destination] || destination} <span>{destination}</span></h3><p className="description">{descriptions[destination] || 'Somewhere new is waiting.'}</p>
      <div className="itinerary"><div><span className="leg-label">OUTBOUND · {fareTier(trip.outbound.fare_tier, trip.outbound.fare_mode)} · {out.length === 1 ? 'NONSTOP' : `${out.length - 1} STOP`}</span><strong>{first.origin} <span aria-hidden="true">→</span> {destination}</strong><small>{when(first.departure, first.origin)}</small><small>Arrives {when(last.arrival, destination)}</small></div>
        {!oneWay && <div><span className="leg-label">RETURN · {trip.inbound ? fareTier(trip.inbound.fare_tier, trip.inbound.fare_mode) : 'NO FARE OBSERVED'}</span><strong>{returnAirport} <span aria-hidden="true">→</span> {first.origin}</strong><small>{trip.inbound ? when(trip.inbound.segments[0].departure, returnAirport) : 'No return fare observed'}</small><small>{trip.stay_hours === null ? 'Trip total incomplete' : `${trip.stay_hours} hours to explore`}</small></div>}</div>
      {!oneWay && <p className={`return-state ${trip.inbound ? '' : 'warning'}`}>
        {trip.inbound?.fare_mode === 'paid' ? `${trip.demo ? 'Demo' : 'Observed'} paid return · separate fare` : statusText[trip.return_status]}
      </p>}
      {trip.outbound.fare_mode === 'pass' && trip.inbound && trip.inbound.fare_mode !== 'pass' && <p className="return-state warning">Frontier says GoWild cannot be combined with Standard or Discount Den on one reservation. Price these legs separately and confirm current terms before booking.</p>}
      {trip.outbound.fare_mode === 'pass' && <p className="booking-window"><b>GoWild timing guide</b> · {windowCountdown(first.departure, first.origin, destination)}. This observation does not verify membership, final fees or bookability.</p>}
      {trip.alternate_return && <p className="return-state warning">
        Return departs from {returnAirport}. Allow at least 3 hours for the transfer from {destination}.
        Ground transport and its cost are separate.
      </p>}
      {onPaidReturn && <button className="text-button" onClick={onPaidReturn}>Compare paid returns for this route</button>}
      <div className="price-row"><div><span className="price">{money(trip.total_cents)}</span><small>{trip.demo ? 'demo' : 'reported'} {trip.fare_mode === 'award' ? 'award fees' : trip.alternate_return ? 'flight subtotal' : 'trip total'} · {trip.party} travelers</small></div><div className="per-person">{money(trip.per_person_cents)}<small>per traveler</small></div></div>
      {trip.award_miles_party !== null && <p className="return-state">{trip.award_miles_party.toLocaleString()} award miles for {trip.party} travelers. Cash fees are shown separately.</p>}
      <details className="breakdown"><summary>View trip & price details <span aria-hidden="true">↗</span></summary><p><b>{trip.demo ? 'Demo only.' : 'Unofficial provider observation.'} No booking is available.</b> {trip.outbound.conditions}</p>
        {[trip.outbound, trip.inbound].filter((q): q is Quote => q !== null).map((q, i) => <div key={i}><h4>{i === 0 ? 'Outbound' : 'Return'} · {fareTier(q.fare_tier, q.fare_mode)} · {q.fare_mode === 'award' ? `${q.miles?.toLocaleString() || 'Unknown'} miles + ${money(q.miles_fees_cents)} fees` : q.price_basis === 'unknown' ? `${money(q.reported_total_cents)} source-reported · passenger basis unverified` : q.price_basis === 'party_total' ? `${money(q.reported_total_cents)} reported party total` : `${money(legTotal(q))} per traveler`}</h4>{inventoryLabel(q, trip.party) && <p>{inventoryLabel(q, trip.party)}</p>}{q.reported_total_cents === null && <p>Cash total not reported by the source.</p>}{q.segments.map((s, j) => <div className="segment" key={j}>{j > 0 && <p>Connection at {s.origin} · {Math.round(
          (Date.parse(s.departure) - Date.parse(q.segments[j - 1].arrival)) / 60000
        )} min layover</p>}<b>{s.flight_number} · {s.origin} → {s.destination}</b><small>{when(s.departure, s.origin)} — {when(s.arrival, s.destination)}</small>{trip.confidence === 'provider_observed' ? <p>Fare components and taxes are not broken out by the source.</p> : <dl><dt>Airfare</dt><dd>{money(s.base_cents)}</dd><dt>Taxes</dt><dd>{money(s.taxes_cents)}</dd><dt>Mandatory surcharges</dt><dd>{money(s.mandatory_fees_cents)}</dd><dt>Optional baggage / seats</dt><dd>Unknown</dd></dl>}</div>)}</div>)}
        <p>Source: {trip.source} · {trip.confidence} · observed {new Date(trip.outbound.observed_at).toISOString()}. Prices exclude unknown optional extras. Early-booking and peak-day charges are not separately identified by this response. This is not a reservation.</p>
        {!trip.demo && trip.outbound.booking_url && <a className="text-button" href={trip.outbound.booking_url} target="_blank" rel="noreferrer">Recheck outbound route and date on Frontier ↗</a>}
        {!trip.demo && trip.inbound?.booking_url && <a className="text-button" href={trip.inbound.booking_url} target="_blank" rel="noreferrer">Recheck return route and date on Frontier ↗</a>}
        <a className="text-button" href="https://www.flyfrontier.com/deals/gowild-pass/" target="_blank" rel="noreferrer">Review official GoWild rules ↗</a></details>
    </div></article>;
}

export default function FareWander({ view }: { view: 'discover' | 'wishes' | 'diagnostics' }) {
  const [originInput, setOriginInput] = useState(defaults.origins.join(', ')), [destinationInput, setDestinationInput] = useState(defaults.destinations.join(', '));
  const [query, setQuery] = useState<Search>(defaults), [trips, setTrips] = useState<Trip[]>([]), [loading, setLoading] = useState(false);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [retrieved, setRetrieved] = useState('');
  const [demoMode, setDemoMode] = useState(true);
  const [providerStatus, setProviderStatus] = useState<ProviderStatus[]>([]);
  const [providerUnavailable, setProviderUnavailable] = useState(false);
  const [clockNow, setClockNow] = useState(() => Date.now());
  const [username, setUsername] = useState(''), [csrf, setCsrf] = useState(''), [wishes, setWishes] = useState<Wish[]>([]);
  const [fareObservations, setFareObservations] = useState<UserFareObservation[]>([]);
  const [accountOpen, setAccountOpen] = useState(false), [authMode, setAuthMode] = useState('login'), [authName, setAuthName] = useState(''), [password, setPassword] = useState('');
  const [wishName, setWishName] = useState('My next escape'), [favorites, setFavorites] = useState<string[]>(['DFW']);
  const [accountPreferences, setAccountPreferences] = useState<AccountPreferences>({ home_origin: null, nearby_origins: [], favorite_destinations: [], party_size: 2, gowild_pass: false });
  const [homeOriginInput, setHomeOriginInput] = useState(''), [nearbyOriginsInput, setNearbyOriginsInput] = useState('');
  const [favoriteDestinationsInput, setFavoriteDestinationsInput] = useState('');
  const [alerts, setAlerts] = useState<Alerts>({ enabled: false, discord: false, email: false, browser_push: false, timezone: 'America/Chicago', quiet_start: 22, quiet_end: 8, minimum_drop_cents: 500, discord_webhook_ids: [] });
  const [discordTargets, setDiscordTargets] = useState<{ id: string; name: string; enabled: boolean }[]>([]);
  const [preview, setPreview] = useState<unknown>(null), [adminToken, setAdminToken] = useState(''), [diagnostics, setDiagnostics] = useState<unknown>(null);
  const [totalMatches, setTotalMatches] = useState(0), [visibleCount, setVisibleCount] = useState(6);
  const [submittedQuery, setSubmittedQuery] = useState<Search>(defaults);
  const [wishId, setWishId] = useState('');
  const [calendar, setCalendar] = useState<CalendarDay[]>([]);
  const [calendarQuery, setCalendarQuery] = useState<Search>(defaults);
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [fareObservationJson, setFareObservationJson] = useState('');
  const [truncated, setTruncated] = useState(false);
  const request = useRef<AbortController | null>(null);
  const applyQuery = useCallback((next: Search) => {
    setQuery(next);
    setOriginInput(next.origins.join(', '));
    setDestinationInput(next.destinations.join(', '));
  }, []);
  const update = (key: keyof Search, value: Search[keyof Search]) => { setQuery(q => ({ ...q, [key]: value })); if (key === 'origins') setOriginInput((value as string[]).join(', ')); if (key === 'destinations') setDestinationInput((value as string[]).join(', ')); };
  const loadWishes = useCallback(async () => { const data = await api('/wishes'); setWishes(data.wishes); }, []);
  const loadFareObservations = useCallback(async () => {
    const data = await api('/account/fare-observations');
    setFareObservations(data.observations);
  }, []);
  const search = useCallback(async (q: Search, keepCalendar = false) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError('');
    setNotice('');
    setProviderUnavailable(false);
    setVisibleCount(6);
    setSubmittedQuery(q);
    try {
      const result = await api('/search', {
        method: 'POST', body: JSON.stringify(q), signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setTrips(result.trips);
      setDemoMode(result.demo);
      setProviderStatus(result.provider_status || []);
      setProviderUnavailable((result.unavailable_sources || []).length > 0);
      setNotice(result.notice || '');
      if (!keepCalendar) {
        setCalendar(result.calendar || []);
        setCalendarQuery(q);
        setSelectedDay(null);
      }
      setTotalMatches(result.total_matches);
      setTruncated(result.truncated);
      setRetrieved(result.retrieved_at);
    } catch (e) {
      if (controller.signal.aborted) return;
      setTrips([]);
      if (!keepCalendar) setCalendar([]);
      setTotalMatches(0);
      setRetrieved('');
      setProviderStatus([]);
      setProviderUnavailable(true);
      setTruncated(false);
      setError((e as Error).message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    const timer = window.setInterval(() => setClockNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    let mounted = true;
    const profile = api('/auth/me').then(async data => {
      if (mounted) { setUsername(data.username); setCsrf(data.csrf_token); }
      if (view === 'wishes') {
        api('/discord').then(data => { if (mounted) setDiscordTargets(data.webhooks ?? []); }).catch(() => {});
        loadWishes().catch(e => { if (mounted) setError(e.message); });
        loadFareObservations().catch(e => { if (mounted) setError(e.message); });
      }
      const preferences = await api('/account/preferences') as AccountPreferences;
      if (mounted) {
        setAccountPreferences(preferences);
        setHomeOriginInput(preferences.home_origin ?? '');
        setNearbyOriginsInput(preferences.nearby_origins.join(', '));
        setFavoriteDestinationsInput(preferences.favorite_destinations.join(', '));
        setFavorites([...(preferences.home_origin ? [preferences.home_origin] : []), ...preferences.nearby_origins]);
      }
      return preferences;
    }).catch(() => null);
    api('/health').then(data => { if (mounted) setDemoMode(data.mode === 'demo'); }).catch(() => {});
    if (view !== 'discover') return () => { mounted = false; };
    const selected = new URLSearchParams(window.location.search).get('wish');
    if (!selected || !/^[a-f0-9]{32}$/.test(selected)) {
      void profile.then(preferences => {
        if (!mounted) return;
        const next = { ...defaults,
          origins: preferences ? (preferences.home_origin ? [preferences.home_origin, ...preferences.nearby_origins] : []) : defaults.origins,
          party: preferences?.party_size ?? defaults.party,
          fare_mode: preferences && !preferences.gowild_pass ? 'paid' : defaults.fare_mode,
          destinations: preferences?.favorite_destinations.length ? preferences.favorite_destinations : defaults.destinations,
        };
        applyQuery(next);
        if (next.origins.length) void search(next);
        else setNotice('Choose a home airport in Dream trips before searching as a signed-in traveler.');
      });
      return () => { mounted = false; };
    }
    api(`/wishes/${selected}`).then((wish: Wish) => {
      if (!mounted) return;
      const next = { ...defaults, ...wish.search };
      applyQuery(next);
      setWishId(wish.id);
      setWishName(wish.name);
      setAlerts(wish.alerts);
      void search(next);
    }).catch(e => { if (mounted) setError(e.message); });
    return () => { mounted = false; };
  }, [view, loadWishes, loadFareObservations, search, applyQuery]);
  async function authenticate(event: FormEvent) {
    event.preventDefault(); setError('');
    try {
      const data = await api(`/auth/${authMode}`, { method: 'POST', body: JSON.stringify({ username: authName, password }) });
      setUsername(data.username); setCsrf(data.csrf_token); setPassword(''); setAccountOpen(false);
      const preferences = await api('/account/preferences') as AccountPreferences;
      setAccountPreferences(preferences); setHomeOriginInput(preferences.home_origin ?? '');
      setNearbyOriginsInput(preferences.nearby_origins.join(', '));
      setFavoriteDestinationsInput(preferences.favorite_destinations.join(', '));
      setFavorites([...(preferences.home_origin ? [preferences.home_origin] : []), ...preferences.nearby_origins]);
      if (view === 'discover' && !wishId) {
        const next = { ...defaults,
          origins: preferences.home_origin ? [preferences.home_origin, ...preferences.nearby_origins] : [],
          party: preferences.party_size,
          fare_mode: preferences.gowild_pass ? 'mixed' : 'paid',
          destinations: preferences.favorite_destinations.length ? preferences.favorite_destinations : defaults.destinations };
        applyQuery(next);
        if (next.origins.length) void search(next);
        else setNotice('Choose a home airport in Dream trips before searching as a signed-in traveler.');
      }
      setNotice('Signed in. Your saved wishes and airport preferences are private to your account.');
      await loadWishes(); if (view === 'wishes') await loadFareObservations();
    }
    catch (e) { setError((e as Error).message); }
  }
  async function saveWish(searchToSave = query, name = wishName, id = wishId) {
    if (!username) {
      setAccountOpen(true);
      setNotice('Sign in or create an account to save this search.');
      return;
    }
    try {
      await api(id ? `/wishes/${id}` : '/wishes', {
        method: id ? 'PUT' : 'POST',
        headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ name, search: searchToSave, alerts }),
      });
      setNotice(id ? 'Dream trip updated.' : 'Dream trip saved.');
      await loadWishes();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function importFareObservation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      const payload = JSON.parse(fareObservationJson);
      const result = await api('/account/fare-observations', {
        method: 'POST', headers: { 'X-CSRF-Token': csrf }, body: JSON.stringify(payload),
      });
      setFareObservationJson('');
      await loadFareObservations();
      setNotice(result.duplicate ? 'That user-supplied observation was already saved.' : 'User-supplied observation saved. It is not verified inventory.');
    } catch (e) { setError(e instanceof SyntaxError ? 'Enter a valid JSON quote record.' : (e as Error).message); }
  }

  function selectDay(date: string) {
    setSelectedDay(date);
    const returnEnd = calendarQuery.trip_type === 'round_trip'
      ? calendarQuery.return_end_date ?? calendarQuery.end_date : null;
    void search({ ...calendarQuery, start_date: date, end_date: date, return_end_date: returnEnd }, true);
  }

  async function toggleDelivery(wish: Wish) {
    try {
      await api(`/wishes/${wish.id}`, {
        method: 'PUT', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({
          name: wish.name, search: wish.search,
          alerts: { ...wish.alerts, enabled: wish.alerts.discord ? wish.alerts.enabled : true, discord: !wish.alerts.discord },
        }),
      });
      await loadWishes();
    } catch (e) { setError((e as Error).message); }
  }

  async function toggleWishChannel(wish: Wish, channel: 'email' | 'browser_push') {
    const next = !wish.alerts[channel];
    try {
      await api(`/wishes/${wish.id}`, { method: 'PUT', headers: { 'X-CSRF-Token': csrf },
        body: JSON.stringify({ name: wish.name, search: wish.search,
          alerts: { ...wish.alerts, enabled: next ? true : wish.alerts.enabled,
            [channel]: next } }) });
      await loadWishes();
    } catch (e) { setError((e as Error).message); }
  }

  function routeSearch(trip: Trip): Search {
    return {
      ...submittedQuery,
      origins: [trip.outbound.segments[0].origin],
      destinations: [trip.outbound.segments.at(-1)!.destination],
    };
  }

  function comparePaidReturns(trip: Trip) {
    const next: Search = { ...routeSearch(trip), fare_mode: 'mixed', return_fare: 'paid' };
    applyQuery(next);
    void search(next);
    document.getElementById('results-title')?.focus();
  }

  async function signOut() { try { await api('/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': csrf } }); setUsername(''); setCsrf(''); setWishes([]); setWishId(''); setAccountPreferences({ home_origin: null, nearby_origins: [], favorite_destinations: [], party_size: 2, gowild_pass: false }); setHomeOriginInput(''); setFavorites([]); } catch (e) { setError((e as Error).message); } }
  async function saveAirportPreferences(next?: AccountPreferences) {
    if (!username) { setAccountOpen(true); setNotice('Sign in to save airport preferences to your account.'); return; }
    try {
        const value = next || { ...accountPreferences, home_origin: homeOriginInput.trim() || null,
          party_size: accountPreferences.party_size, gowild_pass: accountPreferences.gowild_pass,
        nearby_origins: codes(nearbyOriginsInput), favorite_destinations: codes(favoriteDestinationsInput) };
      const saved = await api('/account/preferences', { method: 'PUT', headers: { 'X-CSRF-Token': csrf }, body: JSON.stringify(value) }) as AccountPreferences;
      setAccountPreferences(saved); setHomeOriginInput(saved.home_origin ?? '');
      setNearbyOriginsInput(saved.nearby_origins.join(', ')); setFavoriteDestinationsInput(saved.favorite_destinations.join(', '));
      setFavorites([...(saved.home_origin ? [saved.home_origin] : []), ...saved.nearby_origins]);
      setNotice('Your default airports and preferred destinations are saved to your account.');
    } catch (e) { setError((e as Error).message); }
  }
  function favorite() {
    const nearby = Array.from(new Set([...accountPreferences.nearby_origins,
      ...query.origins.filter(code => code !== accountPreferences.home_origin)])).slice(0, 7);
    void saveAirportPreferences({ ...accountPreferences, nearby_origins: nearby });
  }
  function quickTrip(kind: 'same_day' | 'weekend' | 'one_two_nights') {
    let next: Search;
    if (kind === 'same_day') {
      next = { ...query, trip_type: 'same_day', start_date: chicagoDateAfter(1), end_date: chicagoDateAfter(1),
        return_end_date: chicagoDateAfter(1), min_stay_hours: 0, max_stay_hours: 16, sort: 'price' };
    } else if (kind === 'one_two_nights') {
      next = { ...query, trip_type: 'round_trip', start_date: chicagoDateAfter(1), end_date: chicagoDateAfter(1),
        return_end_date: chicagoDateAfter(3), min_stay_hours: 18, max_stay_hours: 60, sort: 'price' };
    } else {
      let offset = 1;
      while (new Date(`${chicagoDateAfter(offset)}T12:00:00Z`).getUTCDay() !== 5) offset++;
      next = { ...query, trip_type: 'round_trip', start_date: chicagoDateAfter(offset), end_date: chicagoDateAfter(offset),
        return_end_date: chicagoDateAfter(offset + 2), min_stay_hours: 30, max_stay_hours: 60, sort: 'price' };
    }
    applyQuery(next);
    void search(next);
  }
  const staleObservation = providerStatus.some(item => Date.parse(item.expires_at) <= clockNow);
  const partialObservation = providerUnavailable || providerStatus.length === 0 || providerStatus.some(item => !item.complete);
  const dataStatus = demoMode ? 'SYNTHETIC DEMO' : providerUnavailable ? 'PARTIAL · SOURCE UNAVAILABLE' :
    staleObservation ? 'STALE OBSERVATION' : partialObservation ? 'PARTIAL OBSERVATION' : 'FRESH OBSERVATION';
  return <><a href="#main" className="skip-link">Skip to content</a>
    <div className="demo-bar"><span className="status-dot" /> {demoMode ? 'A little wanderlust. A clearly labeled demo.' : `${dataStatus} · unofficial Frontier observations`} <span className="demo-extra">{demoMode ? 'All flights and prices are synthetic · Live search disabled' : 'Recheck with Frontier · never held or booked here'}</span></div>
    <header className="site-header"><Link className="brand" href="/" aria-label="FareWander home"><span className="brand-mark" aria-hidden="true">↗</span>fare<span>wander</span><span className="brand-dot">.</span></Link><nav aria-label="Main navigation"><Link href="/discover" aria-current={view === 'discover' ? 'page' : undefined}>Discover</Link><Link href="/wishes" aria-current={view === 'wishes' ? 'page' : undefined}>Dream trips</Link><Link href="/diagnostics" aria-current={view === 'diagnostics' ? 'page' : undefined}>Diagnostics</Link><Link href="/admin">Operations</Link></nav><button className="account-button" onClick={() => setAccountOpen(!accountOpen)}>{username || 'Sign in'} <span aria-hidden="true">↗</span></button></header>
    <main id="main">
      {accountOpen && <section className="account-panel" aria-label="Account"><div><span className="eyebrow">YOUR CORNER OF THE WORLD</span><h2>{username ? `Hello, ${username}.` : authMode === 'login' ? 'Welcome back.' : 'Start a little collection.'}</h2><p>Save private dream trips. No airline credentials needed.</p></div>{username ? <div><button onClick={signOut}>Sign out</button><p>Account and saved wishes can be deleted here.</p><button className="text-button" onClick={async () => { if (window.confirm('Permanently delete your FareWander account and wishes?')) { try { await api('/account', { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); setUsername(''); setCsrf(''); setWishes([]); setWishId(''); setAccountOpen(false); } catch (e) { setError((e as Error).message); } } }}>Delete account</button></div> : <form onSubmit={authenticate}><label>Username<input required minLength={3} maxLength={40} pattern="[a-zA-Z0-9_-]+" autoComplete="username" value={authName} onChange={e => setAuthName(e.target.value)} /></label><label>Password · at least 12 characters<input type="password" required minLength={12} maxLength={128} autoComplete={authMode === 'login' ? 'current-password' : 'new-password'} value={password} onChange={e => setPassword(e.target.value)} /></label><button type="submit">{authMode === 'login' ? 'Sign in' : 'Create account'}</button><button type="button" className="text-button" onClick={() => setAuthMode(authMode === 'login' ? 'register' : 'login')}>{authMode === 'login' ? 'Create an account instead' : 'I already have an account'}</button></form>}</section>}
      {error && <div className="message error" role="alert">{error} <button onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}{notice && <div className="message" role="status">{notice}<button onClick={() => setNotice('')} aria-label="Dismiss notice">×</button></div>}
      {view === 'discover' && <><section className="hero"><div className="hero-copy"><span className="eyebrow"><span className="tiny-plane" aria-hidden="true">↗</span> LESS PLANNING. MORE POSSIBILITY.</span><h1>Find your next<br /><em>somewhere.</em></h1><p>A spontaneous trip should still have a way home.<br className="desktop" /> Explore flexible escapes, with the whole journey in view.</p><div className="hero-footnote"><span aria-hidden="true">✧</span> Built for flexible travelers. Inspired by GoWild.</div></div><div className="hero-art" aria-hidden="true"><div className="route-line" /><div className="ticket"><span className="ticket-label">YOUR NEXT CHAPTER</span><div className="ticket-airports">DFW <span>↗</span> ANY</div><div className="ticket-rule" /><div className="ticket-bottom"><span>DEPARTURE<br /><b>A little spontaneous</b></span><span>RETURN<br /><b>Part of the plan</b></span></div><span className="ticket-stamp">{demoMode ? <>DEMO<br />EXPLORER</> : <>LIVE<br />SEARCH</>}</span></div><span className="floating-note">The best plans leave<br />room for a detour.</span><span className="art-star">✳</span></div></section>
      <section className="search-panel" aria-labelledby="search-title"><div className="search-heading"><h2 id="search-title">Where could you go?</h2><span className="subtle-tag">{demoMode ? 'FIXTURE EXPLORER' : 'FRONTIER OBSERVATIONS'}</span></div><form onSubmit={e => { e.preventDefault(); search(query); }}>
        <div className="search-grid"><label>Flying from<input aria-label="Flying from airport codes" value={originInput} onChange={e => { setOriginInput(e.target.value); setQuery(q => ({ ...q, origins: codes(e.target.value) })); }} placeholder="DFW, DEN" required={query.trip_type !== 'one_way'} /></label><label>Open to<input aria-label="Destination airport codes" value={destinationInput} onChange={e => { setDestinationInput(e.target.value); setQuery(q => ({ ...q, destinations: codes(e.target.value) })); }} placeholder="Select airports or explore routes" /></label><label>Earliest departure<input type="date" value={query.start_date} onChange={e => update('start_date', e.target.value)} required /></label><label>Latest departure<input type="date" value={query.end_date} onChange={e => update('end_date', e.target.value)} required /></label><label>Travelers<input type="number" min="1" max="9" value={query.party} onChange={e => update('party', +e.target.value)} required /></label><button className="search-button" type="submit" disabled={loading}>{loading ? 'Exploring…' : 'Find a little adventure'} <span aria-hidden="true">↗</span></button></div>
        <div className="filter-row"><label>Journey<select value={query.trip_type} onChange={e => {
          const kind = e.target.value;
          const next = { ...query, trip_type: kind, return_fare: 'any' as const, return_end_date: null };
          if (kind !== 'one_way' && !next.origins.length) {
            next.origins = next.destinations.length ? next.destinations : ['DFW'];
            next.destinations = [];
          }
          applyQuery(next);
        }}><option value="round_trip">Round trip</option><option value="same_day">Same day · home tonight</option><option value="one_way">One way</option></select></label><label>Fare type<select value={query.fare_mode} onChange={e => setQuery(q => ({ ...q, fare_mode: e.target.value, return_fare: 'any' }))}><option value="mixed">GoWild + paid options</option><option value="pass">GoWild only</option><option value="paid">Paid only</option>{!demoMode && <option value="award">Award only</option>}</select></label><label>Stay at least (hours)<input type="number" min="0" max="2160" value={query.min_stay_hours} onChange={e => update('min_stay_hours', +e.target.value)} /></label><label>Stay at most (hours)<input type="number" min="0" max="2160" placeholder="No upper limit" value={query.max_stay_hours ?? ''} onChange={e => update('max_stay_hours', e.target.value === '' ? null : +e.target.value)} /></label><label>Party budget (USD)<input type="number" min="0" step="0.01" placeholder="Anything goes" value={query.max_total_cents === null ? '' : query.max_total_cents / 100} onChange={e => update('max_total_cents', e.target.value === '' ? null : Math.round(+e.target.value * 100))} /></label></div>
        <div className="favorite-row" aria-label="Flexible routes">
          <button className="chip" type="button" disabled={!query.origins.length} onClick={() => update('destinations', [])}>Explore anywhere</button>
          <button className="chip" type="button" onClick={() => update('destinations', ['SRQ', 'TPA'])}>Sarasota / Tampa</button>
          <button className="chip" type="button" onClick={() => update('destinations', ['JFK', 'LGA', 'EWR'])}>New York area</button>
          <button className="chip" type="button" onClick={() => {
            const next: Search = { ...query, origins: [], destinations: query.origins.length ? query.origins : ['DFW'],
              trip_type: 'one_way', return_fare: 'any', return_end_date: null };
            applyQuery(next);
            void search(next);
          }}>Find flights arriving here</button>
        </div>
        <div className="favorite-row" aria-label="Quick trip ideas">
          <span>Quick ideas:</span>
          <button className="chip" type="button" onClick={() => quickTrip('same_day')}>Same-day return</button>
          <button className="chip" type="button" onClick={() => quickTrip('weekend')}>Next weekend</button>
          <button className="chip" type="button" onClick={() => quickTrip('one_two_nights')}>1–2 nights</button>
          <button className="chip" type="button" onClick={() => { const next = { ...query, sort: 'longest' }; applyQuery(next); void search(next); }}>Maximize destination time</button>
        </div>
        {query.trip_type !== 'one_way' && <div className="filter-row">
          {query.trip_type === 'round_trip' && <label>Latest return departure<input type="date" min={query.end_date} value={query.return_end_date ?? ''}
            onChange={e => update('return_end_date', e.target.value || null)} /></label>}
          <label>Return fare<select value={query.return_fare} onChange={e => update('return_fare', e.target.value)}>
            <option value="any">Any matching return</option>
            {query.fare_mode !== 'paid' && <option value="pass">Pass return</option>}
            {query.fare_mode !== 'pass' && <option value="paid">Paid return</option>}{!demoMode && query.fare_mode !== 'pass' && <option value="award">Award return</option>}
          </select></label>
        </div>}
        {query.trip_type === 'round_trip' && <label className="checkbox">
          <input type="checkbox" checked={query.alternate_returns}
            onChange={e => update('alternate_returns', e.target.checked)} /> Include nearby return airports
        </label>}
        <details className="advanced"><summary>Departure, arrival and connection preferences</summary><div className="filter-row"><label>Outbound after · local<input type="time" value={query.departure_after} onChange={e => update('departure_after', e.target.value)} /></label><label>Outbound before · local<input type="time" value={query.departure_before} onChange={e => update('departure_before', e.target.value)} /></label><label>Outbound arrival after · local<input type="time" value={query.arrival_after} onChange={e => update('arrival_after', e.target.value)} /></label><label>Outbound arrival before · local<input type="time" value={query.arrival_before} onChange={e => update('arrival_before', e.target.value)} /></label><label>Return after · local<input type="time" value={query.return_after} onChange={e => update('return_after', e.target.value)} /></label><label>Return before · local<input type="time" value={query.return_before} onChange={e => update('return_before', e.target.value)} /></label><label>Return arrival after · local<input type="time" value={query.return_arrival_after} onChange={e => update('return_arrival_after', e.target.value)} /></label><label>Return arrival before · local<input type="time" value={query.return_arrival_before} onChange={e => update('return_arrival_before', e.target.value)} /></label><label>Maximum stops<select value={query.max_stops} onChange={e => update('max_stops', +e.target.value)}><option value="0">Nonstop</option><option value="1">1 stop</option><option value="2">2 stops</option></select></label></div><div className="favorite-row"><span>Favorite origins:</span>{favorites.map(code => <button key={code} type="button" className="chip" onClick={() => update('origins', [code])}>{code}</button>)}<button type="button" className="text-button" onClick={favorite}>Save current origins</button></div></details>
      </form><p className="search-note">{demoMode ? 'Demo routes connect DFW and selected airports.' : 'Searches use an unofficial provider and may return partial observations.'} Leave destinations blank to explore recently observed routes from your selected origin. Route coverage is not exhaustive; an unscanned route is not labeled unavailable.</p></section>
      <FareCalendar days={calendar} party={calendarQuery.party} demo={demoMode} selected={selectedDay} onSelect={selectDay}
        onClear={() => { void search(calendarQuery); }} />
      <section className="results" aria-labelledby="results-title" aria-busy={loading}><div className="results-heading"><div><span className="eyebrow">A FEW PLACES TO START</span><h2 id="results-title" tabIndex={-1}>A change of scenery awaits<span>.</span></h2><p aria-live="polite">{loading ? 'Putting the whole journey together…' : (providerUnavailable ? 'Provider unavailable · inventory unknown' : `${totalMatches} ${demoMode ? 'demo' : 'observed'} trip combinations · ${submittedQuery.party} travelers`)} {truncated && !loading && <span> · Showing the top 200</span>} {retrieved && !loading && <span>· Retrieved {new Date(retrieved).toLocaleTimeString()}</span>}</p></div><label>Sort by<select value={query.sort} onChange={e => { const next = { ...query, sort: e.target.value }; setQuery(next); search(next); }}><option value="price">Lowest trip total</option><option value="stay">Shortest stay</option><option value="longest">Most time at destination</option><option value="travel">Shortest flight time</option></select></label></div>
      <div className="results-notice"><span aria-hidden="true">ⓘ</span><p><b>{dataStatus} · possibilities, not promises.</b> {demoMode ? 'Every result is synthetic demo data.' : 'Only returned Frontier provider observations are shown; incomplete coverage does not mean a route has no flights.'} Nothing is held or booked. Fare eligibility, peak or early charges, taxes and optional extras may need confirmation.</p></div>
      {loading ? <div className="loading-state" role="status">Looking for a little possibility<span>{demoMode ? 'Comparing clearly labeled example fares…' : 'Comparing observed outbound and return fares…'}</span></div> : trips.length ? <><div className="trip-grid">{trips.slice(0, visibleCount).map(t => <ResultCard key={t.id} trip={t} oneWay={submittedQuery.trip_type === 'one_way'}
        onSave={() => { void saveWish(routeSearch(t), `${t.outbound.segments[0].origin} to ${t.outbound.segments.at(-1)!.destination}`, ''); }}
        onPaidReturn={submittedQuery.trip_type !== 'one_way' && submittedQuery.return_fare !== 'paid' && t.inbound?.fare_mode !== 'paid'
          ? () => comparePaidReturns(t) : undefined} />)}</div>{visibleCount < trips.length && <button className="load-more" onClick={() => setVisibleCount(c => c + 6)}>{demoMode ? 'Explore more demo combinations ↓' : 'Explore more observations ↓'}</button>}</> : <div className="empty-state"><span aria-hidden="true">↗</span><h3>{providerUnavailable ? 'Provider unavailable; availability is unknown.' : demoMode ? 'No fixture matches this time.' : partialObservation ? 'No fare observed in the covered part of this search.' : 'No fare observed for this search.'}</h3><p>Try a larger budget, another airport, or a wider date range. An unavailable source is never treated as zero availability.</p><button onClick={() => { applyQuery(defaults); search(defaults); }}>{demoMode ? 'Reset to demo search' : 'Reset search'}</button></div>}
      </section><section className="save-panel"><div><span className="eyebrow">KEEP THE POSSIBILITY</span><h2>Some trips are worth wishing for.</h2><p>Save the route, party size and flexible dates. Scan and notification delivery are separate opt-ins.</p></div><div><label>Dream trip name<input value={wishName} maxLength={80} onChange={e => setWishName(e.target.value)} /></label><button onClick={() => { void saveWish(); }}>{wishId ? "Update dream trip" : "Save this search ♡"}</button></div></section></>}
      {view === 'wishes' && <section className="inner-page"><span className="eyebrow">YOUR PERSONAL SOMEWHERE LIST</span><h1>Keep a little<br /><em>possibility.</em></h1><p className="intro">Private saved constraints for flexible, spontaneous trips. Provider observations can be incomplete and are never reservations.</p>{!username ? <div className="empty-state"><h2>Your next chapter starts here.</h2><p>Sign in to save dream trips across devices.</p><button onClick={() => setAccountOpen(true)}>Sign in / create account</button></div>  : <><section className="preferences"><h2>Your flight-search defaults</h2><p>Choose your own home airport. DFW is only the owner's starter preference; every account begins unconfigured.</p><div className="filter-row"><label>Home origin<input value={homeOriginInput} maxLength={3} onChange={e => setHomeOriginInput(e.target.value.toUpperCase())} placeholder="Choose airport · e.g. DFW" /></label><label>Nearby departure airports · comma separated<input value={nearbyOriginsInput} onChange={e => setNearbyOriginsInput(e.target.value.toUpperCase())} placeholder="Add only airports you want searched" /></label><label>Preferred destinations · comma separated<input value={favoriteDestinationsInput} onChange={e => setFavoriteDestinationsInput(e.target.value.toUpperCase())} placeholder="Optional personal route priorities" /></label><label>Usual party size<input type="number" min="1" max="9" value={accountPreferences.party_size} onChange={e => setAccountPreferences(p => ({ ...p, party_size: +e.target.value }))} /></label></div><label className="checkbox"><input type="checkbox" checked={accountPreferences.gowild_pass} onChange={e => setAccountPreferences(p => ({ ...p, gowild_pass: e.target.checked }))} /> I have a GoWild pass · include pass fares by default</label><div className="wish-actions"><button onClick={() => { void saveAirportPreferences(); }}>Save my preferences</button></div><p>These private settings affect your own searches and wishes only.</p></section><section className="preferences"><h2>Import a fare observation</h2><p>Paste a quote you legitimately obtained. Imported records stay private to your account and are labeled user supplied; they do not confirm current inventory or enter shared search results.</p><form onSubmit={importFareObservation}><label>User-obtained fare quote JSON<textarea value={fareObservationJson} onChange={e => setFareObservationJson(e.target.value)} rows={8} placeholder="Paste a quote record you obtained" /></label><button type="button" className="text-button" onClick={() => setFareObservationJson('{"record_kind":"day_fare","provider":"Frontier","origin":"DFW","destination":"LAS","date":"YYYY-MM-DD","standard_fare":"amount from your quote"}')}>Insert field template</button><button type="submit" disabled={!fareObservationJson}>Save user-supplied quote</button></form>{fareObservations.length > 0 && <div className="wish-grid"><h3>Your private imported observations</h3>{fareObservations.map(item => <article className="wish-card" key={item.id}><span className="tag">USER SUPPLIED · UNVERIFIED</span><h4>{item.origin} → {item.destination} · {item.date}</h4><p>Claimed source: {item.claimed_provider}</p><p>{Object.entries(item.cash_fares).map(([tier, fare]) => `${tier}: ${money(fare.reported_cents)} per traveler`).join(' · ')}</p>{item.award && <p>{item.award.party_miles.toLocaleString()} award miles for party · party cash fees {money(item.award.party_cash_fees_cents)}</p>}<small>{item.observed_at ? `Observed ${new Date(item.observed_at).toLocaleString()}` : 'Observation time not supplied'}. Not provider verified, inventory or bookable.</small><button className="text-button" onClick={async () => { try { await api(`/account/fare-observations/${item.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); await loadFareObservations(); } catch (e) { setError((e as Error).message); } }}>Delete private observation</button></article>)}</div>}</section><section className="preferences"><h2>New wish & alert preferences</h2><p>Choose a short getaway, mixed GoWild and paid returns, or an open-ended destination search. Delivery stays opt-in.</p><label>Wish name<input value={wishName} maxLength={80} onChange={e => setWishName(e.target.value)} /></label><label className="checkbox"><input type="checkbox" checked={alerts.enabled} onChange={e => setAlerts({ ...alerts, enabled: e.target.checked })} /> Scan this wish for fare observations and history</label><label className="checkbox"><input type="checkbox" checked={alerts.discord || false} onChange={e => setAlerts({ ...alerts, discord: e.target.checked })} /> Discord notifications for this wish</label>{alerts.discord && <fieldset><legend>Send this wish to selected webhooks (leave blank for all enabled)</legend>{discordTargets.map(target => <label className="checkbox" key={target.id}><input type="checkbox" disabled={!target.enabled} checked={alerts.discord_webhook_ids?.includes(target.id) || false} onChange={e => setAlerts({ ...alerts, discord_webhook_ids: e.target.checked ? [...(alerts.discord_webhook_ids || []), target.id] : (alerts.discord_webhook_ids || []).filter(id => id !== target.id) })} />{target.name}{target.enabled ? '' : ' · disabled'}</label>)}{discordTargets.length === 0 && <p>Add a private webhook below first.</p>}</fieldset>}<label className="checkbox"><input type="checkbox" checked={alerts.email || false} onChange={e => setAlerts({ ...alerts, email: e.target.checked })} /> Email notifications for this wish</label><label className="checkbox"><input type="checkbox" checked={alerts.browser_push || false} onChange={e => setAlerts({ ...alerts, browser_push: e.target.checked })} /> Browser push for this wish</label><div className="filter-row"><label>IANA timezone<input value={alerts.timezone} onChange={e => setAlerts({ ...alerts, timezone: e.target.value })} /></label><label>Quiet from (hour)<input type="number" min="0" max="23" value={alerts.quiet_start} onChange={e => setAlerts({ ...alerts, quiet_start: +e.target.value })} /></label><label>Quiet until (hour)<input type="number" min="0" max="23" value={alerts.quiet_end} onChange={e => setAlerts({ ...alerts, quiet_end: +e.target.value })} /></label><label>Minimum price drop (USD)<input type="number" min="0" value={alerts.minimum_drop_cents / 100} onChange={e => setAlerts({ ...alerts, minimum_drop_cents: Math.round(+e.target.value * 100) })} /></label></div><button onClick={() => { void saveWish(); }}>Save wish</button></section><DiscordSettings api={api} csrf={csrf} onChange={setDiscordTargets} /><NotificationSettings api={api} csrf={csrf} /><div className="wish-grid">{wishes.map(w => <article className="wish-card" key={w.id}><span className="tag">DREAM TRIP</span><h2>{w.name}</h2><p>{w.search.origins.join(', ') || 'Any origin'} → {w.search.destinations.join(', ') || 'Anywhere'}</p><p>{w.search.start_date} – {w.search.end_date} · {w.search.party} travelers</p><small>Preview outbox {w.alerts.enabled ? 'opted in' : 'disabled'} · Discord {w.alerts.discord ? 'opted in' : 'off'} · email {w.alerts.email ? 'opted in' : 'off'} · browser push {w.alerts.browser_push ? 'opted in' : 'off'}</small><div className="wish-actions">
      <button className="text-button" onClick={() => { void toggleDelivery(w); }}>{w.alerts.discord ? 'Turn off Discord' : 'Opt into Discord'}</button>
      <button className="text-button" onClick={() => { void toggleWishChannel(w, 'email'); }}>{w.alerts.email ? 'Turn off email' : 'Opt into email'}</button>
      <button className="text-button" onClick={() => { void toggleWishChannel(w, 'browser_push'); }}>{w.alerts.browser_push ? 'Turn off browser push' : 'Opt into browser push'}</button>
      <button className="text-button" onClick={async () => {
        try { setHistory(await api(`/wishes/${w.id}/history`)); } catch (e) { setError((e as Error).message); }
      }}>Fare history</button><Link className="text-button" href={`/discover?wish=${w.id}`}>Open and edit search</Link><button onClick={async () => { try { setPreview(await api(`/wishes/${w.id}/preview`)); } catch (e) { setError((e as Error).message); } }}>Preview notification</button><button className="text-button" onClick={async () => { try { await api(`/wishes/${w.id}`, { method: 'DELETE', headers: { 'X-CSRF-Token': csrf } }); await loadWishes(); } catch (e) { setError((e as Error).message); } }}>Remove</button></div></article>)}</div>{wishes.length === 0 && <p className="empty-state">No wishes yet. Save a search from Discover.</p>}{history && <section className="preferences" aria-labelledby="history-title">
      <h2 id="history-title">Fare and availability history</h2>
      {history.observations.length ? <ul className="fare-history">
        {history.observations.map((item, index) => <li key={index}>
          <strong>{item.label}</strong> · {item.demo ? 'Demo' : item.source} · {item.fare_mode} · {item.party} travelers
          <span>{item.available ? money(item.current_cents) : 'Missing in latest complete scan'}</span>
          <small>First seen {new Date(item.first_seen).toLocaleString()} · last seen {new Date(item.last_seen).toLocaleString()}</small>
        </li>)}
      </ul> : <p>History appears after an opted-in wish completes a scan.</p>}
      {history.changes.length > 0 && <><h3>Recent changes</h3><ul className="fare-history">
        {history.changes.map((item, index) => <li key={index}>
          <strong>{item.label}</strong> · {item.demo ? 'Demo' : 'Observed'} · {new Date(item.changed_at).toLocaleString()}
          <span>{item.available ? `${money(item.old_cents)} → ${money(item.new_cents)}` : 'No longer in the complete scan'}</span>
        </li>)}
      </ul></>}
      <button className="text-button" onClick={() => setHistory(null)}>Close history</button>
    </section>}{preview !== null && <section className="preview"><h2>Notification preview · nothing sent</h2><pre>{JSON.stringify(preview, null, 2)}</pre><button onClick={() => setPreview(null)}>Close preview</button></section>}</>}</section>}
      {view === 'diagnostics' && <section className="inner-page"><span className="eyebrow">A CLEAR VIEW BEHIND THE SCENES</span><h1>Honest data.<br /><em>Better journeys.</em></h1><p className="intro">Provider observations are unofficial and never bookable here. Health, cache freshness and partial coverage are surfaced with search results. Operational diagnostics require an administrator token.</p><div className="diagnostic-summary"><div><span className="status-dot" /><h2>{demoMode ? 'Fixture provider' : 'Frontier HTTP provider'}</h2><p>{demoMode ? 'Synthetic schedules and prices; no upstream calls.' : 'Unofficial read-only fare observations; verify with Frontier.'}</p></div><div><span className="tag">{demoMode ? 'DEMO' : 'NOT BOOKABLE'}</span><h2>{demoMode ? 'Live search disabled' : 'Observation freshness varies'}</h2><p>{demoMode ? 'Example results are visibly marked synthetic.' : 'Partial and stale responses are not treated as empty inventory.'}</p></div></div><form className="admin-form" onSubmit={async e => { e.preventDefault(); setError(''); try { setDiagnostics(await api('/admin/diagnostics', { headers: { Authorization: `Bearer ${adminToken}` } })); setAdminToken(''); } catch (err) { setError((err as Error).message); } }}><label>Administrator token<input type="password" autoComplete="off" value={adminToken} onChange={e => setAdminToken(e.target.value)} required /></label><button type="submit">View protected diagnostics</button></form>{diagnostics !== null && <pre className="diagnostics-output">{JSON.stringify(diagnostics, null, 2)}</pre>}</section>}
    </main><footer><Link className="brand" href="/">fare<span>wander</span>.</Link><p>A little more open to the world.<br /><small>Independent and unaffiliated with Frontier Airlines. Observations are not bookings; no tickets sold.</small></p><a href="https://github.com/Frank-Lom/FareWander" target="_blank" rel="noreferrer">Made to be open ↗</a></footer>
  </>;
}
