# FareWander Round 4 report

Verified 2026-12-27 21:48 UTC. Production is deployed from
`956e64056deda09e50767bab2f2d391948bf3cbb`.

## Implemented

- Added the responsive owner console at `/admin`, protected by the external
  `ADMIN_TOKEN` and held in page memory. It manages account roles/status,
  validated provider configuration, scan interval and batch limits, manual
  scans, retention, feature flags and maintenance mode. It reports worker and
  queue state, provider request/error/cache/latency metrics, delivery status,
  database size, process/container resources and audit history.
- Provider credentials are encrypted at rest and omitted from responses.
  Configuration is capability-typed and bounded. Providers remain disabled
  because no authorized live runtime adapters are installed. The fixture
  source remains the only active data provider.
- Added SMTP email and Web Push opt-in paths. The worker applies per-user and
  per-wish opt-in, local quiet hours, cooldown, duplicate suppression and
  delivery history. Push endpoints are host-allowlisted and subscriptions are
  encrypted. External delivery is disabled in production; the optional
  `compose.integrations.yaml` mounts root-managed keys read-only and grants
  outbound networking only to the worker.
- Added responsive dashboard and notification settings, user-facing delivery
  history, a GoWild standard booking-window guide, official GoWild rules and
  Frontier booking-search links. Result copy continues to label fixture
  prices and availability as synthetic and not bookable.
- Added migration `0003`, bounded worker queue/history processing, configurable
  fare and audit retention, provider onboarding validation and
  [`PROVIDER_ONBOARDING.md`](PROVIDER_ONBOARDING.md). The optional OAG
  schedules candidate is strictly schedule-only, not fare or seat availability.

## Deliberate limitations and owner actions

- No live Frontier GoWild availability or Frontier paid fares are connected.
  No subscription, paid usage, supplier credential or airline account was
  purchased or enabled. GoWild/pass-specific and ordinary paid fares have
  separate capability types, but both runtime sources still require written
  access authorization and a tested adapter.
- No award-fare source is enabled. OAG schedule data has not been configured
  and must never be labeled as confirmed availability.
- The official Frontier link is a manual handoff, not a route-specific
  booking deeplink. FareWander cannot reserve or book trips.
- Discord, SMTP and Web Push configuration is absent and all global channel
  switches are off. To enable a channel, the owner must first approve external
  delivery, install protected settings and keys as described in
  [`DEVELOPMENT.md`](DEVELOPMENT.md), explicitly apply the integrations
  overlay, then enable the channel in the console. Users must opt in
  separately. No real outbound delivery was attempted during this round.
- Admin authentication remains a single externally managed bearer token;
  user account roles are managed data and do not grant access to the owner
  console. Provider records cannot be activated until an authorized adapter
  exists.

No owner action is required to use the deployed demo. Live data and outbound
notifications remain owner-controlled follow-up work.

## Tests and CI

- Local: Ruff passed; `pytest -q` reported 45 passed and 1 skipped. SQLite
  migration upgrade and Alembic schema check passed. Production and optional
  integrations Compose configuration validation passed.
- GitHub Actions [run 52176077850](https://github.com/Frank-Lom/FareWander/actions/runs/52176077850)
  passed on the deployed commit. API integration tests with PostgreSQL and
  Redis reported 46 passed; the only warning is the existing Starlette/httpx
  TestClient deprecation. Web production build, TypeScript, npm audit,
  Playwright, Python dependency audit, Compose build/smoke and one-shot worker
  checks passed.
- Production migration head is `0003`. A first rollout attempt used an old,
  stale migration image and failed before applying schema changes. The image
  was rebuilt from the green release; migration `0003` then applied and all
  services became healthy. The stale image was removed.

## Deployment and ingress

- Cloudflare `/api/ready` returned HTTP 200 over IPv4 and IPv6. Direct local
  origin TLS validation against the installed Origin CA also returned ready.
  The apex and `/admin` returned HTTP 200. The public search response reported
  `demo: true`, `bookable: false`, source `fixture` and the synthetic-fare
  notice.
- www resolved and redirected to the apex with its path and query preserved.
  API responses returned `Cache-Control: private, no-store`.
- Nginx and the Cloudflare firewall stayed active. Nginx, TLS, firewall and
  real-IP configuration hashes were identical before and after deployment.
  Port 80 has no listener; Nginx listens on TCP 443 for both families. Docker
  reports zero published container ports. No DNS, certificate, Nginx,
  firewall or ingress configuration was changed.
- API, web, PostgreSQL and Redis are healthy. The worker heartbeat reports
  healthy, and its scan queue is empty. Discord, email and browser push are
  disabled and unconfigured. The database is about 8.5 MB; production currently
  has zero users and zero saved wishes.

## Resource measurements and cleanup

| Metric | Before rollout | After rollout |
|---|---:|---:|
| CPU | 2 vCPU; load 0.28 / 0.32 / 0.24 | 2 vCPU; load 0.39 / 0.38 / 0.36 |
| RAM | 1,973 MiB total; 662 MiB available | 1,973 MiB total; 639 MiB available |
| Swap | 0 MiB | 0 MiB |
| Root disk available | 16,719,839,232 bytes (15.57 GiB) | 16,279,957,504 bytes (15.16 GiB) |
| Container memory | About 232 MiB | About 232 MiB |

The final host sample showed a modest 0.39 / 0.38 / 0.36 load average.
Container memory after rollout: web 39 MiB, API 78 MiB, worker 62 MiB, Redis
10 MiB, PostgreSQL 43 MiB. The host still has over 15 GiB free disk and
roughly 639 MiB available RAM.

Removed three unreferenced old FareWander images and five local pytest/Python
cache directories. Kept the previous API and web images for a bounded rollback.
Retained 1.17 GiB of shared BuildKit cache because it was reused by the serial
release build and removing it would increase future build work. No database
volume, user data, TLS key or production secret was deleted or changed.

## Commits

- `5eab0ffa63830acd149b5f01cbf170faf3754dae` — admin and notification
  implementation, migration and provider onboarding.
- `6caac66f795cda4dfda24f16185de8ff060e85e6` — preserve calendar cache across
  feature-flag changes.
- `757204be1864d2c4e1a53a8e658042bd3e783c33` — correct PostgreSQL migration
  head expectation.
- `5d397637e8fe039b073628f1be0e667f8193dfc1` — configurable audit retention.
- `bc1641e97cfd4f1cba858b1dbadf6768f3f861ac` — show operational queue counts.
- `956e64056deda09e50767bab2f2d391948bf3cbb` — add official Frontier search
  handoff; deployed Round 4 release.
