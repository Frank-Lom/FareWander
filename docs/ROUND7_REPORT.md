# Round 7 — production usability

## Findings and changes

- Production was audited against the configured `frontier_http` provider. Its live search responses carry `demo: false`, source provenance, observation times, expiry/coverage, and `bookable: false`. The result path does not fall back to fixtures. A partial provider response remains labeled partial; a provider failure is not shown as zero inventory.
- DFW is now the default home origin for every account. Users can privately save nearby origins and preferred destinations; the starter owner destinations are offered only as an explicit account action. Existing database users and wishes are not rewritten.
- Search defaults now cover tomorrow through three days out, two travelers, mixed fare modes, and a 0–48 hour stay to support spontaneous and short trips. Round-trip return alternatives continue to use the existing matcher and cached provider observations.
- The result cards distinguish GoWild, Standard, Discount Den and award tiers, per-person and party prices, unknown GoWild seat counts, provider freshness/partial coverage, and Frontier recheck links. These are observations; the app does not claim final eligibility or booking.
- The Discord UI exposes webhook setup, a test notification, per-wish opt-in and cooldown. Threshold, quiet-hours, deduplication and delivery state remain in the existing worker. External delivery remains off unless the operator configures it; production configuration was not changed to enable delivery.
- Removed the unused pinned `ericchansen/flights` SDK and its duplicate adapter/tests/configuration. The HTTP provider remains the single live Frontier implementation.
- Added an account-preferences migration and corrected stale provider onboarding and README text.

## Validation and deployment

- API: 72 passed, 1 skipped. Ruff: clean. `git diff --check`: clean.
- GitHub Actions run 46 passed API, PostgreSQL/Redis migration, web, Playwright/accessibility, dependency audit and Compose jobs. The browser suite checked desktop/mobile overflow and interaction.
- After CI passed, deployed the app images and migration `0005` with targeted Compose commands. Only API, web and worker were recreated; PostgreSQL and Redis remained up. No TLS, DNS, firewall, Nginx or ingress change was made.
- Post-deploy bounded DFW–LAS search (two travelers, 2026-12-30) returned 22 observations: `demo: false`, `bookable: false`, partial provider coverage, and a Frontier recheck URL. IPv4 and IPv6 readiness returned HTTP 200; www redirected to apex preserving encoded path/query; API cache policy remained `private, no-store`; port 80 had no listener and origin 443 listeners remained in place.
- Post-deploy resources: 2 vCPU; 667 MiB RAM available at the first snapshot and 692 MiB after transient cleanup; 13 GiB disk free. Containers: web 38 MiB, API 81 MiB, worker 70 MiB, Redis 10 MiB, PostgreSQL 41 MiB.
- Removed temporary curl response files and project test/Python cache directories. Kept Docker build cache (1.35 GiB) for reuse; no production data or secrets were deleted.
- No production account exists yet, so no owner preferences or destination wishes were written. New accounts start with DFW and can explicitly save nearby airports and starter destinations. The owner must create an account, save their nearby airports/wishes, and configure Discord separately if desired; external notification delivery remains disabled until configured.
