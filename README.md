# FareWander

**Discover flexible, affordable trips — without guessing how you'll get home.**

FareWander is an open-source, self-hostable flight discovery and trip-matching platform. The initial focus is Frontier Airlines GoWild Pass travel, with a provider-agnostic architecture designed to accommodate other fare sources later.

> **Status:** Production uses bounded, unofficial read-only Frontier HTTP observations through the existing provider interface. Availability and terms are not guaranteed by Frontier; results remain unbookable and are clearly separated from development fixtures.

## Product direction

- Discover one-way, round-trip, same-day, and multi-day journeys.
- Compare GoWild fares with regular paid return alternatives and, when supported, award options.
- Respect passenger counts, airport preferences, dates, destination stay duration, total budgets, and allowable connections.
- Allow flexible trips with no upper stay limit, plus user-configurable min/max durations.
- Support favorites, additional airports, saved dream trips, and alerts when eligible trips appear.
- Surface **price per traveler and trip total**, source, retrieval timestamp, fare conditions, and return-booking status.
- Provide a responsive web app, user accounts, notification preferences, and admin/diagnostic tools.
- Track scan history and costs to evaluate pass savings, avoiding misleading guarantees about GoWild inventory.

## Data-source policy

GoWild availability is different from ordinary available seats. **Do not assume a published flight or a regular fare implies GoWild bookability.**

Investigate official/authorized partner options first. For permitted third-party integrations, evaluate terms, licensing, rate limits, authentication, data correctness, and maintenance burden. Do not bypass CAPTCHAs, bot detection, paywalls, or account restrictions. Do not commit credentials, cookies, or session tokens. Implement a deterministic fixture provider so development can proceed even without live fare access. Clearly label fixture/mock prices as **demo**, and disable live booking claims until a legitimate provider has been verified.

All booking actions should redirect to the airline/provider's official booking flow; FareWander is not a ticket seller or an automated reservation bot.

## Architecture target

- **Web:** Next.js / TypeScript, responsive and accessible, polished visual design.
- **API:** Python FastAPI, Pydantic validation, documented endpoints.
- **Database:** PostgreSQL with versioned migrations.
- **Jobs/cache:** Redis, scheduled bounded polling with deduplication, jitter, and rate limits.
- **Deployment:** Docker Compose on one Linux VPS, reverse proxy with HTTPS, health checks, persistent storage, database backup instructions.
- **Testing:** Provider contract tests, trip-matching tests, frontend smoke tests, security/deployment checks.
- **Observability:** Structured logs, scan/error metrics, provider health, retention/cleanup policies.

Keep a modular provider interface and avoid unnecessary microservices. A simpler stack is acceptable if justified by evidence in an architecture decision record.

## Initial milestone

1. Audit the VPS runtime before making changes; preserve existing applications and ports.
2. Validate the availability and permitted use of a real GoWild fare source **before** building a dependency on it.
3. Scaffold the monorepo, containerized development stack, CI, fixture provider, and basic API.
4. Build an interactive flight/trip discovery UI using explicitly labeled demo data.
5. Implement outbound/return matching, saved wishes, and notification interfaces; test edge cases.
6. Add live providers only after actual payloads, terms, and price/seat correctness are verified.
7. Document deployment, secrets, backups, monitoring, rollback, limitations, and known gaps.

## Getting started

See [AGENTS.md](AGENTS.md) for Codex implementation instructions and [docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md) for product scope and acceptance criteria.

## Community

We welcome issues, bug reports, and contributions. Avoid adding anything that impersonates or suggests affiliation with Frontier Airlines. FareWander is independent and unaffiliated.

## Current implementation

Production searches use the configured `frontier_http` provider. Returned fares
are observations, not confirmed inventory or reservations. Fixture data is
available only when the operator explicitly selects fixture mode; it is marked
synthetic and cannot appear in production provider searches. Signed-in users
can set private home and nearby airports, save wishes, and opt into notifications.
The application links back to Frontier search for rechecking and does not book.

- [Local setup and checks](docs/DEVELOPMENT.md)
- [Architecture and scope decisions](docs/ARCHITECTURE.md)
- [Data-source evidence and activation gates](docs/DATA_SOURCES.md)
- [Deployment, backups and rollback](docs/DEPLOYMENT.md)
- [VPS audit](docs/VPS_AUDIT.md)

Use Python 3.12+, Node 22.12+, and Docker Compose v2 for the full stack.
The default website binds only to `127.0.0.1:3180`; no public deployment is
configured. See the development guide for native SQLite mode or the PostgreSQL/
Redis Compose stack. MIT licensed; independent of Frontier Airlines.

Production uses a Cloudflare-only HTTPS origin on `farewander.net` with Nginx
and private container networking. See the [production origin runbook](docs/PRODUCTION.md).

## Community references and operational budget

See [community project research](docs/REFERENCE_PROJECTS.md) for named GoWild scanner references and [resource-conscious operations](docs/RESOURCE_POLICY.md) for performance, build cleanup, retention and realistic rollback rules on the 2-vCPU/2-GiB VPS. These references do not authorize scraping or prove live fare access.
