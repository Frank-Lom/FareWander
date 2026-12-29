# Scanner optimization checkpoint

Updated 2026-12-30. GitHub is the code source of truth. This checkpoint records the scanner optimization work continuing the existing Round 8 implementation.

## Implemented in this working tree

- Replaced broad rolling-date discovery with origin-local booking-window targets: domestic tomorrow and international ten days out. Early-booking checks are a separate configurable low-frequency tier.
- Persisted `ScanTask.priority_tier`: wish, home-origin, home-return, recently provider-observed, general candidate and early booking. Saved wish tasks remain first; discovery rotates within tiers and candidate routes.
- GoWild observations enqueue configured 1/2-night reverse-route checks. Return searches use the existing mixed-fare provider path and preserve party size and fare classification.
- Added independent admin settings for per-run checks, daily provider request units, scanner request units per minute, interactive reserved capacity, early-booking cadence and return stays.
- Daily usage is stored in PostgreSQL. Worker scanner rate limits share the existing Redis provider budget and access denial/cooldown state.
- Added admin scanner metrics for today's checks, successful observations, GoWild fare observations, 30-day route coverage, cache efficiency, priority freshness, failed/partial results and daily units.
- BTS latest-reporting month and provider-observed route frequency contribute to route order. Current catalog does not retain BTS month-by-month frequency, so seasonal patterns cannot be reliably scored yet.
- Added a user-facing reminder that a GoWild leg and paid Frontier return are separate reservations under Frontier's current terms.

## Validation still required

- Run focused timezone/booking-window, per-day budget, task-rotation, mixed-fare matcher, Discord outbox, provider normalization and full API tests.
- Run Ruff, web typecheck/build/Playwright, Compose validation and GitHub Actions.
- Review production settings and worker health without changing TLS, firewall, DNS or container topology. Apply the additive migration, deploy only after CI passes, and verify no budget or restart regression.
- Record production resource usage before and after deployment and remove only disposable artifacts.

## Operational safeguards

- Standard GoWild windows follow Frontier's [official booking-window guidance](https://faq.flyfrontier.com/help/can-i-book-flights-in-advance). Candidate schedules are not current flight confirmation; provider errors and partial searches are not empty inventory.
- Default settings remain a 12-hour worker cadence, six discovery checks/run, 12 scheduled request units/scan and per day, two scanner units/minute, six units/minute reserved for interactive use, single request concurrency, one- and two-night stay probes and early-booking probes every fourth run.
- The Frontier itinerary lookup reserves two units. These defaults cap background work around six uncached checks/day. Cache hits do not spend upstream units.
- Do not bypass rate limits or access denials. Do not enable a live test or deliver real Discord messages without an explicit user action.
