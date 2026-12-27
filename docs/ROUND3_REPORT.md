# Round 3 report

Updated: 2026-12-28

## Live data feasibility

There is still no verified, authorized public GoWild inventory API. Frontier's public agent/terms material and community projects do not establish permission for automated availability discovery. GoWild access also depends on each traveler meeting Frontier's pass and booking conditions; a paid seat or published schedule does not prove pass inventory. Frontier's commercial and GDS distribution avenues need a specific agreement for FareWander's discovery, alerting, display, caching and retention use.

Duffel documents regular Frontier fare search through Travelport. It is a possible route for ordinary paid fares only after written confirmation that the intended search and alert product is permitted and the required account/market access is granted. This does not cover GoWild inventory or award fares. No provider credentials, commercial accounts, outreach, payments, or protected endpoints were used. Source-by-source notes, costs and authorization limits are in [DATA_SOURCES.md](DATA_SOURCES.md) and [REFERENCE_PROJECTS.md](REFERENCE_PROJECTS.md).

## Implemented

- An independent provider pool models fare capabilities, demo/verified provenance, completeness, TTL, freshness, source health, per-source backoff and a shared Redis request budget. Identical inventory scopes can share cached results across searches. Provider failures degrade independently. Only the fixture adapter is currently registered; a live result cannot be returned by the public search path.
- Search returns an interactive date calendar based on the complete matched set, with per-date match counts and pass/paid/mixed price comparisons. Selecting a day keeps the configured return horizon. The responsive discovery page clearly labels all current results and alerts as demo; API quotes explicitly say `demo: true` and `bookable: false`.
- Saved opted-in demo wishes share bounded scans. Fare states are deduplicated by provider and normalized scope; complete scans alone can establish disappearance. First/last seen, price and availability changes are recorded with 1–90 day configurable retention and row caps. History is owner-authenticated.
- Trip matching includes flexible return windows, paid-return alternatives, nearby return airports where supported by fixtures, party totals, budgets, stay duration and explicit unknown/missing return states. Alternate-airport flight subtotals exclude ground transfer cost. No future-inventory probability is presented.
- Discord settings and test notifications are functional behind operator configuration and per-wish opt-in. Webhook URLs are restricted to Discord, encrypted at rest, and excluded from status responses. Queue claims, cooldown, quiet hours and duplicate suppression are implemented. Tests use a fake transport; no real message was sent in CI or production.
- Production migration `0002` was applied additively. Production still has only fixture provider access and does not include the optional Discord egress override.

## Remaining limitations and planned work

- A live Frontier paid-fare or GoWild provider cannot be enabled until Frontier or a distributor gives written product-specific authorization and credentials. The fixture adapter is not actual inventory and must not be used for booking decisions.
- No award inventory/pricing provider is authorized or configured. Award comparisons, real return-risk estimates, live fees/taxes/baggage totals, booking links based on verified quotes, and inventory confidence remain unavailable.
- Discord delivery requires an operator-installed encryption key and explicitly granted outbound network access, plus a user's webhook and wish opt-in. That production configuration is not present. Email and web-push channels are not implemented.
- Provider and user administration remains diagnostics-oriented; a full authenticated provider configuration, user management, and operational dashboard are not complete. External provider onboarding and production acceptance tests remain future work.

## Verification

- GitHub Actions run `52167590705` on `ac000901e862a2800fda05fdc65d924e305e54d4`: API, web and Compose all passed. API: 41 passed; Ruff passed; disposable PostgreSQL backup/restore passed; pip audit passed. Web: production build, TypeScript, npm audit and 10 Playwright tests passed. Compose: production network/port assertions, stack smoke checks and one-shot worker scan passed.
- VPS API tests: 40 passed, 1 skipped because the optional external database integration is not enabled in that local invocation. Ruff and Alembic metadata check passed.
- Production deployment used a serial API/web build and the existing production Compose project. Migration head is `0002`. Public `/api/ready` returned HTTP 200. A public search returned fixture source, demo true, bookable false, trips and a populated calendar. Authenticated/private API cache policy remains `private, no-store`. Apex page returned HTTP 200; HTTP www redirected to HTTPS www, then apex while preserving `/api/ready?from=round3`, ending HTTP 200.
- PostgreSQL, Redis, API and web are healthy. Worker is running and logged a successful fixture scan with zero opted-in wishes, zero queued notifications and zero sends. TCP 80 has no listener; SSH and origin 443 listeners remain. No firewall, Nginx, TLS, DNS or port configuration was changed.

## VPS resources and cleanup

Light-load samples on the 2-vCPU, 1,973 MiB VPS:

| Metric | Before deploy | After deploy |
|---|---:|---:|
| RAM available | 666 MiB | 716 MiB |
| Swap | 0 MiB | 0 MiB |
| Root disk | 7.5 GiB used, 16 GiB available (33%) | 7.7 GiB used, 16 GiB available (34%) |
| Host CPU busy, three 1-second samples | not sampled | 9.5%, 0.5%, 7.5% |
| Load average (1/5/15 min) | — | 0.57 / 0.52 / 0.32 |

Post-deploy container memory: web 58 MiB / 256 MiB; worker 58 MiB / 256 MiB; API 82 MiB / 256 MiB; Redis 11 MiB / 80 MiB; PostgreSQL 49 MiB / 192 MiB. These are point-in-time samples, not peak measurements.

Removed one disposable 885-byte pip log and the temporary SQLite migration-check database. No project test container or local browser cache was left behind. Docker reports 865 MB reclaimable build cache; it was retained because the host builder is shared and the cache's ownership could not be safely narrowed. The previous application images remain as one bounded rollback generation. The production PostgreSQL volume and secrets were preserved.

## Commits and deployment

Implementation and fixes: `15a670b` (Round 3), `79c7238` (history type fix), `a4068c1` (worker retention setting), and `ac00090` (preserve inherited worker environment; deployed commit). CI passed before deployment. The site is live on the new fixture-only release; TLS, ingress and Cloudflare configuration are unchanged.
