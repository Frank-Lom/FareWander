# Codex engineering instructions — FareWander

You are implementing a production-minded, open-source flight discovery service in **Frank-Lom/FareWander**. Read README.md and docs/PROJECT_SPEC.md before modifying code.

## Execution model
- User has a Linux VPS with Codex in a Remote SSH environment. Before installing packages or binding ports, audit OS, available RAM/CPU/disk, installed services, active listeners, containers, Nginx configuration, firewall, DNS, and existing project paths. Don't disrupt unrelated workloads.
- Work autonomously on non-destructive implementation, tests, and documentation. Ask for specific approval before destructive operations, public exposure of an unreviewed service, paid API commitments, credential use, modifying unrelated services, or irreversible changes.
- Keep work in the repository, create sensible commits, run tests, and push changes where authenticated. Report commands, test results, commit SHAs, and remaining blockers.
- No fake claims of live bookability. Demo/mock values must be explicitly labeled throughout the UI, API, and notifications.

## Source validation (critical path)
1. Research current official Frontier GoWild booking terms and automated-access permissions and inspect candidate integrations. Capture sources, evidence, dates, uncertainties, and permitted usage in docs/DATA_SOURCES.md.
2. Distinguish regular airfare, seat inventory, GoWild entitlement, GoWild inventory, fees/surcharges, and total checkout cost. Confirm 2-passenger behavior.
3. Define a typed provider adapter, source health diagnostics, caching, and rate limits.
4. Never bypass CAPTCHAs, bot protection, account authentication, or use extracted personal session credentials for unattended scraping. Do not publish proprietary API secrets or reverse-engineered private tokens.
5. If authorized live access is not feasible, ship a functional demo/fixture mode, leave providers disabled, and identify exact next steps.

## Core product
- Departure airport favorites and arbitrary additional airports; destinations include LAS, DTW, SRQ and NYC regional airports as optional example presets, never hardcoded limitations.
- Date/time flexibility, round trips, one-way, same-day, min/max destination stay, optional unlimited maximum, max layovers, fare modes (pass-only, paid-only, mixed), party size, cost ceiling, and sorting by total price then practical departure/return times.
- Explicit return status: confirmed eligible fare observed, eligible but not booked, not yet in booking window, not found, unknown. A search result is NOT a reservation.
- Wishlists/dream trips with saved constraints and opt-in alert rules; deduplicate alerts and implement quiet hours/time zones.
- Transparent price breakdown per passenger, per segment, baggage if known, peak/early fees if known, and unknown values rather than fabricated zeros.
- Admin diagnostics: provider freshness, error rate, scanning budgets and logs.
- Responsive interface with thoughtful loading, empty, error and disabled-live states; keyboard accessible.

## Engineering expectations
- No secrets in Git. Provide .env.example with non-secret placeholders. Avoid unauthenticated admin access. Use migrations, least privilege, input validation, CSRF protections where relevant, rate limiting and secure password storage or supported OAuth.
- Use UTC internally; honor departure-airport local time for calendar and booking-window calculations, including DST.
- Shared scan cache keyed by route/date/party/source. Respect allowed provider rate limits and backoff; do not assume unlimited query throughput.
- Unit/integration tests cover timezone boundaries, day-trip overnight arrivals, mixed fares, multi-segment pricing, unavailable return, cached stale results, cost sorting, and notifications.
- Build containers as non-root, document restore and rollback; separate public and private services.
- No analytics/tracking without consent; minimize and expire user data. Keep open-source licensing in mind when evaluating external projects.
- Preserve user choice and flight confirmation: **never auto-book** or hold flights.

## Output of first implementation round
A functional locally testable application with fixture provider; initial responsive design; documented architecture and source limitations; Docker Compose and deployment guide; clean tests and a concise report. Do not equate demo data with live Frontier inventory.

## Production ingress
- Preserve the topology and operational constraints in [docs/PRODUCTION.md](docs/PRODUCTION.md).
- Keep farewander.net behind Cloudflare Full (strict) with an Origin CA certificate.
  Nginx serves only TCP 443. Cloudflare handles HTTP redirects. Preserve the
  official Cloudflare ingress allowlist and real-IP trust for IPv4 and IPv6.
- Keep production Compose free of published ports. Preserve SSH and established
  traffic during firewall updates, validate Nginx before reload, and keep origin
  keys and production secrets under root-only paths outside Git.

## Explicit project references and full scope
- **Required reading:** [docs/REFERENCE_PROJECTS.md](docs/REFERENCE_PROJECTS.md). Evaluate the five named community projects as *design/research references* and record concrete feature and schema comparisons. Do not assume any provides lawful programmatic access; Frontier terms and access controls still govern.
- **Required owner preferences:** [docs/RESOURCE_POLICY.md](docs/RESOURCE_POLICY.md). On this approximately 2 vCPU / 2 GiB VPS, optimize measured memory, CPU, disk, cache, scan budgets and build parallelism. Clean up project-owned disposable artifacts after verification; avoid junk archives or unbounded backup/release retention.
- Round 1 is already implemented. **Continue and improve existing code; do not re-scaffold, duplicate modules or overwrite working implementation.** Codex should read the latest Round 1 report and production runbook before its next changes.
- Distinguish current production activation blockers (Cloudflare Origin CA keys and Cloudflare dashboard configuration) from future live-fare provider authorization. Provide a usable fixture-only site without suggesting fixtures are real fares.
