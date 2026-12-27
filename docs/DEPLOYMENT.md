# Operations and deployment

Round 1 is for local review. No public service is authorized. Preserve existing
SSH, fail2ban, firewall, ports, reverse proxy and workloads. Check listeners,
RAM/disk and existing containers before each deploy. Compose app memory caps
total about 800 MiB (plus 256 MiB for optional worker); builds and Chromium
need extra memory. On this 2 GB VPS run builds/tests sequentially and keep the
worker off unless needed. There is no always-on service after validation.

## Secrets and trust boundaries

Copy .env.example to .env, chmod 600 .env, and use random alphanumeric secrets
(e.g. `openssl rand -hex 32`). The database URL interpolates the password;
URL-encode reserved characters if choosing another secret format. .env,
SQLite stores, local runtime files and backups are ignored by Git/Docker.
Do not paste `docker compose config` output into tickets: it resolves secrets.
Use `docker compose config --quiet` for validation. Redis has no host port,
no external network and no durable user records. Database credentials are
runtime environment values; host root and Docker administrators can read them.
A secret manager and database role separation are recommended before launch.

Application containers run non-root, drop capabilities, use read-only filesystems,
health checks, bounded logs and private backend services. Only the web joins a separate edge bridge
for loopback publishing. PostgreSQL's official image
uses its standard privilege-dropping initialization. The application role is explicitly NOSUPERUSER/NOCREATEDB/NOCREATEROLE, owns
only FareWander's dedicated database and is separate from the bootstrap postgres
role. Set a unique POSTGRES_ADMIN_PASSWORD as well as POSTGRES_PASSWORD; never
reuse an unrelated database role. All three secret environment variables are required by Compose.
Readiness checks both connectivity and schema. No sensitive query bodies,
auth headers, cookies, database URLs or passwords are logged by the application.

Accounts use scrypt hashes; session IDs are stored hashed, valid for seven days,
HttpOnly/SameSite=Strict, protected by CSRF headers and exact Origin checks.
Set COOKIE_SECURE=true behind HTTPS. No email/password reset, MFA, external
OAuth or username verification exists yet; use throwaway local review accounts.
GET /api/admin/diagnostics requires an ADMIN_TOKEN of at least 32 characters;
missing/short token disables access. A token is held in browser component
memory only, never localStorage. Origin defaults to http://127.0.0.1:3180.

No external webhook credentials are accepted. Discord/email/push are interfaces
and preview-only outbox work, pending an encrypted secret store, transport,
explicit opt-in and permission to send. Flight results cannot be booked and
include no booking URL. Airline information links are informational only.

## Future public HTTPS activation (requires owner authorization)

Obtain a domain and explicit authorization first. Require Docker Engine 28+
for its localhost port-isolation fixes; the isolated validation daemon on this
VPS has IP forwarding disabled and is not a public deployment. Review OS security updates,
supplier rights, backups, memory headroom and abuse testing. Use an approved
reverse proxy to terminate TLS and proxy to 127.0.0.1:3180; set PUBLIC_ORIGIN
to the exact HTTPS origin and COOKIE_SECURE=true. Retain the loopback bind;
never publish PostgreSQL, Redis or the API. Add HSTS only after valid HTTPS
works and the domain policy is confirmed. Next's CSP currently allows inline
scripts/styles for generated pages; nonce hardening is a future improvement.
Implement trusted-proxy IP extraction and shared distributed rate limits
before public multi-user use. Current limits are per worker and ignore
untrusted forwarded headers, so a web proxy shares a single conservative IP
budget. API is a single worker. No tracking/analytics is installed.

## Backup and restore

Backups contain private account/wish data. Store encrypted off-host with
restricted access. Never commit backups or include secrets in shell history.
Example after sourcing secrets securely in the normal Compose environment:

```sh
mkdir -p backups
chmod 700 backups
umask 077
docker compose exec -T postgres pg_dump -U farewander -d farewander -Fc > backups/farewander.dump
# Verify archive inventory before moving an encrypted copy off-host:
docker compose exec -T postgres pg_restore --list < backups/farewander.dump
```

Test restore into a separate database; do not overwrite a working database:

```sh
docker compose exec -T postgres createdb -U postgres -O farewander farewander_restore_test
docker compose exec -T postgres pg_restore -U farewander -d farewander_restore_test --no-owner < backups/farewander.dump
```

Verify schema version, record counts and login in an isolated stack. Deleting
the temporary restore database or overwriting production requires explicit
approval. Retain daily encrypted backups for 7 days and weekly for 4 weeks as
an initial proposal; configure and verify a real backup schedule before launch.
Redis needs no backup. Local SQLite can be backed up with Python sqlite3.backup
while the API is stopped. A complete backup/restore integration check is
provided in CI using disposable PostgreSQL service databases.

## Deploy and rollback

Record `git rev-parse HEAD` and database migration revision; take a verified
backup. Build images, run tests and `docker compose up -d`; inspect health,
search and protected diagnostics. Do not run `docker compose down -v` on real
data. `docker compose down` stops this project and retains its database volume.
To roll back code, check out the previous release in a separate directory and
rebuild/restart against a compatible schema. Never run Alembic downgrade
against real data without backup and approval; the initial downgrade drops
account data. Forward-compatible migrations are preferred. An incompatible
schema needs a separately verified restore and controlled cutover.

## Monitoring, cleanup and known gaps

Inspect `docker compose ps`, `/api/health` (liveness), `/api/ready` (database +
schema) and authenticated diagnostics. Track memory, disk, error count,
provider failures, cache degradation, last successful search, upstream query
budget and scan logs. Docker log rotation is configured. Alert delivery is
always zero. Metrics are process-local, reset on restart and not Prometheus;
worker scan health appears in structured worker logs, outbox count in diagnostics.
Fixture source freshness says synthetic, never live. Redis failure degrades to
bounded memory; provider failure returns 503 without breaking health/accounts.

Expired sessions are cleaned on login/worker runs. Outbox retention is 30 days,
cleaned by worker; if worker is off, run it periodically with --once to clean.
Wishes persist until owner deletion; account deletion removes sessions, wishes
and outbox records. No scheduled OS tasks were installed. Enforce backup
retention outside Git; establish a measured production capacity budget before
launch. Award searches and savings accounting remain later milestones.
