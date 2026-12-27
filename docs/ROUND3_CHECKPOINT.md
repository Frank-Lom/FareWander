# Round 3 resume checkpoint

Last updated: 2026-12-28 — Round 3 is deployed and verified.

- Repository: `/srv/farewander`, branch `main`; deployed code commit `ac000901e862a2800fda05fdc65d924e305e54d4`.
- CI run `52167590705`: API, web and Compose passed (41 API tests; 10 Playwright tests; build, audits, migration and Compose smoke checks passed).
- Production API/web/worker deployed. Migration is `0002`; API, web, PostgreSQL and Redis are healthy; worker logged a successful demo-only scan. Public readiness and demo search passed. Port 80 remains closed; no ingress/TLS/DNS changes were made.
- Production resource samples and cleanup are recorded in `docs/ROUND3_REPORT.md`. The disposable pip log and temporary migration DB are removed. Shared Docker build cache was retained because ownership could not be narrowed safely.
- Live provider, GoWild access and production Discord configuration remain blocked on provider authorization/operator setup. Search results and worker observations remain explicitly synthetic.
- Resume by reading `docs/ROUND3_REPORT.md`; no implementation or deployment step is pending for this round.
