# Round 1 handoff — 2026-12-27

## Outcome

Functional fixture-only application implemented in /srv/farewander. No live
GoWild provider, booking action or public deployment is enabled. The temporary
native servers, Compose stack and isolated Docker daemon were stopped after
validation. Existing SSH/fail2ban/OS services and firewall rules were preserved.

## Audit and architecture

See VPS_AUDIT.md for baseline and tooling changes. Debian 13.6, 2 vCPU, 1.9 GiB
RAM, no swap, initially 20 GiB disk free. Remote development consumes most RAM;
serial, one-worker builds passed without adding swap or changing workloads.
Docker runtime packages were extracted locally, with a dedicated socket/data
root and firewall/forwarding changes disabled; no Docker system service was
installed. Chromium libraries and iptables (for container-namespace DNS) were
added. nftables host rules remained empty. No reverse proxy, DNS or SSH settings
changed. Build caches/images and disposable database volumes remain under the
project's ignored local runtime directory; they contain only test data.

Next.js 16.5.3 / React 19.3.1 / TypeScript website proxies same-origin requests to
FastAPI / Pydantic. SQLAlchemy and Alembic support native SQLite and Compose
PostgreSQL 17. Redis provides a shared expiring cache, with bounded memory
fallback. Backend services use an internal network; web additionally uses an
edge bridge publishing only 127.0.0.1:3180. Application containers run non-root,
read-only, with memory limits, dropped capabilities and health checks. The
application database role is not a superuser and cannot create databases/roles.

## Data findings

Frontier explicitly prohibits scraping in its published terms of use. No
authorized live GoWild API was verified. Direct written permission/partner
access is the GoWild path to pursue. Duffel advertises ordinary Frontier fares
through Travelport, a potential paid-return source after contract and coverage
review, not verified GoWild inventory. Amadeus Self-Service documents low-cost/
special-rate limitations. FlightAware schedules/capacity cannot establish fares
or pass inventory. No protected booking endpoint, account/session, bot bypass,
paid subscription or third-party private-client code was used. Evidence, dates,
links and exact verification steps are in DATA_SOURCES.md.

## Implemented behavior

- Responsive discovery/home, search, expandable trip details, dream trips,
  account interface and protected diagnostics; loading/empty/error states,
  keyboard navigation, saved departure favorites, arbitrary IATA input.
- One-way, same-day and round-trip matching; min/max or unlimited stays,
  local time bounds, stops/layover constraints, party size, whole-party budget,
  pass/paid/mixed fares, sorting by price/stay/travel duration.
- Deterministic original fixtures, multi-segment per-traveler/party pricing,
  source and observation/retrieval times, synthetic capacity, explicit return
  statuses, unknown fees/missing returns without fabricated complete totals.
- Accounts with scrypt hashes, hashed opaque expiring sessions, HttpOnly/
  SameSite cookies, Origin/CSRF checks, private wish CRUD and account deletion.
  Authenticated diagnostics; request limits, body limits and structured logs.
- Opt-in demo notification rules, IANA timezone quiet hours, minimum drops,
  durable deduplicated preview outbox and bounded fixture worker with jitter/
  backoff/retention. No webhook secrets collected and no external messages sent.
- Docker Compose, migrations, exact dependency locks, MIT license, GitHub CI,
  native/Compose development and operations/backup/restore/rollback guides.

## Verification actually run on this VPS

| Check | Result |
|---|---|
| Full Python suite including real PostgreSQL/Redis integration | 30 passed, 0 skipped (3.70 seconds) |
| Native unit/API suite without service integration configured | 29 passed, 1 deliberately skipped |
| Chromium desktop + 390px mobile suite | 6 passed (15 seconds) |
| Automated WCAG A/AA checks on discovery/details | No reported violations in tested states |
| Production Next build and TypeScript | Passed; native and Docker builds |
| Ruff and Git whitespace checks | Passed |
| Alembic initial migration and schema drift | Passed on SQLite and PostgreSQL |
| Full Compose startup, health, API smoke | Passed |
| Shared Redis cache and PostgreSQL account/wish persistence | Passed |
| Deployment bindings, runtime UID, read-only FS, DB role privileges | Passed |
| PostgreSQL dump/restore into separate disposable database | Passed; sentinel user and migration 0001 restored |
| Fixture worker one-shot | Passed; external sent count 0 |
| npm audit / Python runtime pip-audit | No known vulnerabilities reported |
| CI/Compose YAML parse and Compose config validation | Passed |
| Host firewall check | No nftables rules added |

One upstream Starlette TestClient/httpx deprecation warning remains; functional
HTTP behavior passes both native and container integration. Browser screenshot
and failure-trace artifacts are under ignored apps/web/test-results. Current
GitHub Actions results are reported separately in the handoff; local test success
is not represented as a completed remote CI run.

Validation caught and corrected insufficient text contrast, a comma-list editing
bug, malformed tmpfs YAML, and the need for a web edge bridge to publish the
loopback port. Extracted Docker test tooling also needed container DNS tools
and a static init binary compatible with both base distributions; these were
test-host corrections, not changes to existing services. The first remote CI
run exposed GitHub runner tokenization of single-quoted service health commands;
health commands use double quotes and CI service ports bind loopback explicitly.

## Deployment and remaining work

Not publicly deployed. Native development and temporary containers are stopped.
To review locally, follow DEVELOPMENT.md and use an SSH tunnel. Deployment needs
a domain, explicit owner authorization, secure environment values, approved
HTTPS proxy configuration and Docker Engine 28+ before any public activation.
Existing provider/firewall configurations must be audited again at that point.

Owner action is required for legitimate live supplier access: secure written
permissions and redacted payloads verifying GoWild entitlement/inventory for
one and two travelers, taxes/fees, caching/redisplay/alerts and rate limits.
No live integration can be honestly enabled until that evidence exists.

External Discord/email/push delivery, encrypted webhook secret storage, password
recovery/OAuth/MFA, distributed production rate controls, scheduled encrypted
off-host backups, richer persistent operational metrics, award fares and savings
accounting remain future implementation. They do not block the local demo.
Fixture route coverage is DFW to example destinations; unsupported airport codes
return honest empty results. All fixture legs, including returns, are bounded
by the selected search-through date. Prices and observations never imply live
bookability or reservation. No deployment, booking or notification occurs on
Git push.

Incremental commits were made locally, then published with the connected GitHub
account because the VPS has no command-line Git push credential. Published
Git tree SHAs are checked against the tested local trees. The final published
commit SHA is supplied in the handoff rather than embedded in its own content.
