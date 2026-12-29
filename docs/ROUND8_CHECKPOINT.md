# Round 8 checkpoint

Updated 2026-12-29. GitHub remains the code source of truth. Production rollout is on `65546c2c7acf367a80b77e683b62bbcb074801d3`.

## Implemented in the current working tree

- Added an incomplete route catalog populated only by Frontier provider observations; it drives origin-to-anywhere search and can be hidden from search by an administrator.
- Added bounded, deduplicated route/date/party scan-task records around the existing provider planner and cache. Provider failures and partial coverage remain distinct from complete empty inventory.
- Scheduled wish scans keep the existing 12-hour default and now order upcoming departure dates ahead of past dates within the existing rotation and request limits.
- Added persisted next scheduled scan time to worker health/admin data.
- Account preferences now begin without a global home airport and include party size and pass ownership. DFW is presented as an owner-selected preference.
- Added same-day, weekend, and 1–2 night search presets; arrival-time bounds; and longest-stay sorting.
- Updated owner dashboard provider state, observed route coverage, and selected route/date task visibility.

## Round 8 acceptance follow-up in progress

- Added migration `0008` to keep operator-supplied candidate routes distinct from provider-observed routes. Candidate records are never labeled fresh provider data; imports are admin-token protected and capped at 3,000 airport pairs per batch.
- Added an optional background candidate scanner. It is off by default, has a zero default per-run budget (maximum six), accepts selected priority origins, rotates route and upcoming date cursors, honors the provider pool's shared cache/request budget and persistent access-denial state, and saves task/history state in PostgreSQL. A focused mocked test covers operation with no users or wishes and rotation beyond the first batch.
- The dashboard now exposes separate candidate/provider-observed counts, candidate import, discovery enablement, per-run budget and priority origins. Public registration remains user-only; first registration does not receive an administrator role.
- Added a same-origin API test confirming the configured apex `Origin` is accepted. This is an application-level check only, not a successful external browser/Cloudflare search.
- Updated CI's restored database migration assertion to `0008`.

## 403 finding and remaining acceptance limits

- The retained failed request was an anonymous scripted POST without an `Origin` header. FareWander allows a missing origin; a present origin must exactly match production `PUBLIC_ORIGIN`, confirmed as `https://farewander.net`. `/api/search` is not protected by login CSRF.
- Nginx access logs and application logs contain no matching 403; no Frontier call was recorded. The rejection occurred upstream of the origin, but exact attribution between Cloudflare and another edge rule is unknown because the failed response/Ray ID was not retained. No access-control setting was changed and no retry was made.
- No permitted route-candidate dataset is installed in production yet. Candidate nationwide coverage requires operator-supplied schedule data or route pairs. Scanning remains disabled and budget zero until the owner imports data and explicitly enables it.
- End-to-end acceptance for DFW-to-Anywhere, DFW–LAS round trip, mixed GoWild/paid return, notifications, and two-adult production pricing remains blocked until the normal website search path is confirmed and a permitted nationwide candidate list is supplied. Existing pipeline behavior has offline tests only; no new production flight request was issued.
- Discord configuration remains disabled. The secure setup and an explicit warning that test sends a real message are documented in `PRODUCTION.md`.

## Validation and deployment

- API: 78 passed, 1 skipped; Ruff passed. A subsequent focused run passed 11 tests, 1 skipped.
- Alembic upgrade/schema check passed in GitHub Actions; production revision is `0008`.
- GitHub Actions runs 52434418764 and 52435362268 passed API, web build/typecheck/audit, Playwright and Compose checks.
- Production API/web/worker are healthy. PostgreSQL and Redis were not restarted. Local Origin CA TLS and public IPv4/IPv6 readiness passed. Port 80 remains unbound; port 443 remains restricted by the existing Cloudflare IPv4/IPv6 sets.
- Worker health persists a next check 12 hours after its last successful scan. It currently has no active wishes.
- At the final snapshot, available RAM was 683 MiB and disk free space was 13 GiB. Containers: web 53 MiB, API 84 MiB, worker 69 MiB, Redis 8 MiB, PostgreSQL 35 MiB.
- Removed an exited project migration container and unreferenced FareWander images. Targeted image and older-than-one-week builder cache cleanup reclaimed 0 bytes because layers remained shared/referenced. Disposable migration test database was removed.
- Latest deployment: available memory was 649 MiB before and 648 MiB after; disk free stayed at 13 GiB. Container memory after rollout: web 54 MiB, API 90 MiB, worker 68 MiB, Redis 10 MiB, PostgreSQL 48 MiB. GitHub Actions run `52442572660` passed all API, web/Playwright and Compose jobs. Provider made zero requests; no production fare search or notification was sent.

## Remaining blocker and next action

- Owner action: perform one ordinary website search. If it returns 403, inspect Cloudflare Security Events using its timestamp and Ray ID, and adjust only the matching rule if warranted. Also supply/import a permitted route candidate list before enabling discovery. No access controls were changed.
- Production discovery and Discord remain disabled; no real-channel test notification was sent.
