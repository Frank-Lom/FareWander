# Architecture / ADR 001 — Round 1

Use Next.js/TypeScript and FastAPI/Pydantic in one monorepo. A same-origin
Next rewrite proxies /api to the private API. No airline requests exist.
Typed provider quotes feed a pure trip matcher; all money uses integer cents.
Local dates use airport IANA zones, comparisons use UTC, stay is elapsed time.
Each direction consists of priced segments. Unknown mandatory fees produce
unknown totals, excluded from budget-constrained searches. Optional unknown
baggage is always disclosed, not silently added as zero. Results with missing
returns are incomplete and never receive a complete trip price.

SQLAlchemy with Alembic supports PostgreSQL in Compose and SQLite for small,
local development/tests. PostgreSQL stores users, sessions and saved wishes.
Redis supplies a shared expiring search cache; bounded in-memory fallback is
explicitly reported when Redis is unavailable. Expired cache is not served as
fresh. Fixtures have a fixed synthetic observation time and no live freshness.
Only fixture provider selection is accepted; unknown/live configuration fails.

Use salted scrypt passwords, hashed opaque session IDs, HTTP-only SameSite=Strict
cookies, session expiry, and per-session CSRF headers for mutations. Browser
credentials are separate from airline credentials. Admin diagnostics require an
environment bearer token; no token means disabled. No anonymous admin endpoint.
API request and login rate limits are bounded process-local safeguards for this
single-worker milestone; distributed abuse controls are a public-launch gate.
No logs include passwords, cookies, authorization or search bodies.

Notification interfaces generate demo-only previews. A bounded fixture worker
can scan opted-in wishes and create a deduplicated outbox; it sends nothing.
Quiet hours use user IANA zones and minimum change thresholds. There is no webhook
credential collection or external delivery in Round 1. This avoids storing
unneeded secrets until encrypted delivery and explicit consent are implemented.

Account/wish persistence is real; flight inventory is synthetic. Redis is
optional locally. No extra microservices, public reverse proxy, third-party
analytics or automated booking. Production TLS, external notification delivery,
provider contracts and operational load testing remain explicit launch gates.
