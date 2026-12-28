# Resource-conscious development, deployment and cleanup policy

## Hardware baseline
As documented in the Round 1 audit, the VPS currently has Debian 13.6, **2 vCPUs, about 1.9 GiB RAM**, and around **14 GiB free disk** after development tooling. Re-measure with `free -h`, `df -h`, `du`, `ps`, `ss`, Docker metrics, and cgroup stats at the beginning of each substantial round. Do not assume this VPS has resources for many parallel builds, browsers or services.

## Mandatory development practice
- **Optimize for measured performance and predictable memory/disk usage, not maximum complexity.** Prefer existing dependencies and lean services. Reconsider Postgres + Redis + web + API + workers if baseline idle consumption leaves little headroom; justify each running process by value.
- Use one worker initially unless load tests prove more are beneficial. Serial/low-concurrency builds; bound Node heap, Python workers and browser contexts according to observed RAM. Avoid running Chromium and multiple production builds at the same time on this 2 GiB host.
- Offload resource-intensive checks to GitHub Actions where possible. Prefer multi-stage slim images, deterministic locked dependencies, .dockerignore, production-only packages and reused build caches that are actually beneficial.
- Keep database connections/pools bounded, Redis with explicit maxmemory/eviction appropriate to disposable cache, short timeouts and bounded queue size. Do not add complex caching or indexing speculatively: profile hot queries and verify query plans.
- Share route/date/party/provider results across users; apply a global allowed-provider search budget, TTL and deduplication. Avoid combinatorial route explosion; only scan scheduled routes and useful windows.
- Retain only necessary scanner history and audit records with configurable TTL and aggregation, especially high-cardinality raw fare observations. Use database indexes and vacuum/analyze based on measurement.
- Bound app logs, Docker JSON logs, journal growth, npm/pnpm caches, temporary browser artifacts and CI output. Record actual before/after disk and RSS usage for meaningful optimization changes.
- Review health, startup time, p95 API latency and idle/peak memory. Prefer tests/benchmarks over vague claims that something is optimized.

## Clean workspace / no junk accumulation
- Git is the canonical source of truth. Commit meaningful working changes and push; do not create a new local copy or archival tarball of the repository for every edit.
- Keep one primary checkout under `/srv/farewander`; use a short-lived controlled build workspace only when necessary. Do not leave dozens of release checkouts, extracted container runtimes, unused images, old test browsers, screenshot artifacts or local package caches behind.
- After a build/test round: inspect disk pressure; clean project-owned temp files, stale stopped test containers, disposable test database volumes, test screenshots, orphaned build layers and old project images **only after verifying ownership and that they aren't needed for the running deployment or rollback**.
- Preferred cleanup is targeted (project-specific Compose project, known temp directories, builder cache with safe filters), not broad host-level removal. **Never execute indiscriminate `docker system prune -a --volumes`, `docker volume prune`, `rm -rf /srv`, global package deletion or blind deletion of database volumes.**
- Never delete active data, TLS keys, `/etc/farewander/production.env`, user-uploaded files, mail/alerts, live database volumes or other applications' assets.
- If unknown items appear under `/srv`, Docker volumes, or host home directories, inspect ownership and usage before removing anything.
- Record a concise cleanup report including before/after free disk and what categories were removed; don't commit logs or screenshots from every run.

## Backups and rollbacks — dev and production are different
- **Before first public production use:** Fixture database, disposable build data and initial test volumes do **not** need accumulating historical backups. A Git commit/tag and reproducible migrations/build scripts are enough for **code** rollback. Keep minimal safe operational state. No backup-before-every-commit policy.
- **After real user data appears:** Git does **not** back up production databases, user accounts, wishlists, notification settings, or persistent secrets. Maintain modest, tested, encrypted **off-host** backups of *live persistent data* and necessary key recovery with a documented retention policy. Avoid backups of caches, build artifacts, and raw transient scan results.
- Pre-deployment database snapshots are only justified for **destructive or irreversible schema/data migrations**, not every ordinary code release. When such a backup is needed, use a single controlled snapshot with short retention, verify restore, and do not fill the VPS with historical dumps.
- Favor safe forward/backward-compatible migrations and rolling code reversions where feasible. Keep a last-known-good deployment reference or image only when needed, with a bounded retention count. Never claim `git revert` will undo destructive schema changes or recover lost production data.
- Avoid storing production backups on the same disk as the only copy. Retention and restoration become mandatory before collecting real user data.

## SSH/network and TLS
Preserve docs/PRODUCTION.md ingress architecture: only Cloudflare ranges reach origin TCP 443, no port 80 listener, all Docker app ports private. SSH remains reachable for current management until an alternative tested secure management path exists; do not lock out the Codex session. Keep Cloudflare Origin CA keys outside repository and outside logged output.

## Round completion
Every implementation round should state: commit SHA, exact tests, current public deployment state, provider verification status, CPU/RAM/disk snapshot, cleanup performed, retained data, and genuine remaining blockers. Do not claim optimization solely from a successful build.
