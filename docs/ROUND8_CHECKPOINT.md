# Round 8 checkpoint

Updated 2026-12-29. GitHub remains the code source of truth.

## Implemented in the current working tree

- Added an incomplete route catalog populated only by Frontier provider observations; it drives origin-to-anywhere search and can be hidden from search by an administrator.
- Added bounded, deduplicated route/date/party scan-task records around the existing provider planner and cache. Provider failures and partial coverage remain distinct from complete empty inventory.
- Scheduled wish scans keep the existing 12-hour default and now order upcoming departure dates ahead of past dates within the existing rotation and request limits.
- Added persisted next scheduled scan time to worker health/admin data.
- Account preferences now begin without a global home airport and include party size and pass ownership. DFW is presented as an owner-selected preference.
- Added same-day, weekend, and 1–2 night search presets; arrival-time bounds; and longest-stay sorting.
- Updated owner dashboard provider state, observed route coverage, and selected route/date task visibility.

## Validation so far

- API: 74 passed, 1 skipped.
- Ruff: passed.
- Alembic upgrade and schema check against disposable SQLite: passed.
- Web typecheck was unavailable locally because `node_modules` is absent; GitHub CI must validate it.

## Remaining

- Run full GitHub CI; fix any frontend/Compose failures.
- Commit and push, then wait for CI before deployment.
- Apply migrations 0006–0007, deploy API/web/worker only, and verify health and actual provider-observed route catalog behavior. Preserve current TLS, ingress, firewall, Redis/PostgreSQL data and provider budgets.
- Record before/after resource use and remove any temporary project build artifacts created by validation.
- Production Discord remains disabled until protected owner configuration is supplied; do not send a test message to a real channel.
