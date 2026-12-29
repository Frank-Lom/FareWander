# Round 8 checkpoint

Updated 2026-12-29. GitHub remains the code source of truth. Production rollout is on `f2338bc24e66df3b467b888ce8e4e303af1c7f65`.

## Implemented in the current working tree

- Added an incomplete route catalog populated only by Frontier provider observations; it drives origin-to-anywhere search and can be hidden from search by an administrator.
- Added bounded, deduplicated route/date/party scan-task records around the existing provider planner and cache. Provider failures and partial coverage remain distinct from complete empty inventory.
- Scheduled wish scans keep the existing 12-hour default and now order upcoming departure dates ahead of past dates within the existing rotation and request limits.
- Added persisted next scheduled scan time to worker health/admin data.
- Account preferences now begin without a global home airport and include party size and pass ownership. DFW is presented as an owner-selected preference.
- Added same-day, weekend, and 1–2 night search presets; arrival-time bounds; and longest-stay sorting.
- Updated owner dashboard provider state, observed route coverage, and selected route/date task visibility.

## Validation and deployment

- API: 75 passed, 1 skipped; Ruff passed.
- Alembic upgrade/schema check passed on disposable SQLite; production revision is `0007`.
- GitHub Actions runs 52434418764 and 52435362268 passed API, web build/typecheck/audit, Playwright and Compose checks.
- Production API/web/worker are healthy. PostgreSQL and Redis were not restarted. Local Origin CA TLS and public IPv4/IPv6 readiness passed. Port 80 remains unbound; port 443 remains restricted by the existing Cloudflare IPv4/IPv6 sets.
- Worker health persists a next check 12 hours after its last successful scan. It currently has no active wishes.
- At the final snapshot, available RAM was 683 MiB and disk free space was 13 GiB. Containers: web 53 MiB, API 84 MiB, worker 69 MiB, Redis 8 MiB, PostgreSQL 35 MiB.
- Removed an exited project migration container and unreferenced FareWander images. Targeted image and older-than-one-week builder cache cleanup reclaimed 0 bytes because layers remained shared/referenced. Disposable migration test database was removed.

## Remaining blocker and next action

- One bounded anonymous scripted `POST /api/search` for two adults, DFW–LAS, 2026-12-30 returned HTTP 403 from `farewander.net`. The response did not identify whether Cloudflare or the application rejected it; no second request was made. The provider was not proven to have run by this attempt.
- The provider-observed route catalog is currently empty (`GET /api/routes?origin=DFW` returned `complete:false`, no routes). A successful ordinary browser search for an explicit route will seed routes from actual provider observations; unscanned routes remain unknown.
- Owner action: try a normal search in the website. If it also gets 403, inspect the Cloudflare security event or application response for the exact policy and adjust only that rule if appropriate. No access controls were changed.
- Production Discord remains disabled until protected owner configuration is supplied. No real-channel test notification was sent.
