# Round 4 checkpoint

Updated: 2026-12-27 21:50 UTC

- Round 4 implementation and deployment are complete. Final deployed application
  commit: `956e64056deda09e50767bab2f2d391948bf3cbb`.
- Final CI run `52176077850` passed API/PostgreSQL/Redis, web build/typecheck,
  Playwright, Python/npm dependency audits and Compose build/smoke. API test
  result: 46 passed, one existing Starlette/httpx deprecation warning.
- Migration head is `0003`. API, web, PostgreSQL and Redis are healthy; worker
  heartbeat reports healthy. Public apex and admin are HTTP 200. Cloudflare
  IPv4 and IPv6 readiness succeeded. www redirect preserves path/query.
- Demo search remains fixture-only, `demo: true`, `bookable: false`. All global
  notification channels are off and unconfigured. No live provider or outbound
  notification approval has been used.
- Nginx, TLS, firewall and real-IP config hashes were unchanged. TCP 80 has no
  listener; Nginx is active on TCP 443 v4/v6; Compose has zero published ports.
- Round 4 baseline: before 662 MiB RAM / 15.57 GiB disk available; after 639 MiB
  RAM / 15.16 GiB disk available. Container memory totals about 232 MiB. Three
  stale FareWander images and five local pytest/Python cache directories were
  removed; previous API/web images and useful BuildKit cache remain.
- New details and owner actions: `docs/ROUND4_REPORT.md`. Production snapshot:
  `docs/PRODUCTION.md`. Provider checklist: `docs/PROVIDER_ONBOARDING.md`.
- No immediate owner action is needed to use the demo. To enable real fares,
  obtain written supplier permissions and a validated runtime adapter. To
  enable notifications, install protected integration settings, approve the
  worker egress overlay, and enable channels explicitly in `/admin`.

If work resumes, do not repeat Round 3 research or Round 4 implementation. First
read this checkpoint and `docs/ROUND4_REPORT.md`; then continue only with an
owner-approved data provider or notification integration, or the next requested
product scope. Preserve the current Cloudflare-only ingress and disabled live
integrations.
