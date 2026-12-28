# Development

Use Python 3.12+ (tested 3.13), Node 22.12+ (Node 20 can build the app but
current axe tooling requires 22), Git, Docker Engine 28+ with Compose v2 for full-stack
integration. Read AGENTS.md before changes. This repository contains no live
provider. MIT covers original application code, not third-party airline data.

## Native local setup

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/pip install -r apps/api/requirements-dev.lock
.venv/bin/pip install --no-deps -e apps/api
cd apps/api
../../.venv/bin/alembic upgrade head
../../.venv/bin/uvicorn farewander.main:app --host 127.0.0.1 --port 8180 --no-access-log --no-proxy-headers
```

In a second terminal:

```sh
cd apps/web
npm ci --ignore-scripts
NEXT_TELEMETRY_DISABLED=1 npm run dev
```

Visit http://127.0.0.1:3180. The API docs are at /api/docs via the web proxy;
OpenAPI is /api/openapi.json. SQLite lives in apps/api/farewander.db and is
ignored. Native mode needs neither Redis nor Docker. To enable protected
admin diagnostics, export a randomly generated ADMIN_TOKEN in the API shell.
Use PUBLIC_ORIGIN matching the exact browser origin; default is
http://127.0.0.1:3180. Using localhost instead requires changing that value.
Never place tokens in NEXT_PUBLIC variables. Next proxy destination is baked
at build time from API_INTERNAL_URL (native default 127.0.0.1:8180).

For production-style local web validation run npm run build then npm run start.
Docker uses the generated standalone server instead. Native commands bind only
loopback. For VPS preview use `ssh -L 3180:127.0.0.1:3180 user@vps` and browse
the same loopback URL. No firewall opening is needed.

## Full stack

```sh
cp .env.example .env
# Edit .env with random, unique alphanumeric database/admin secrets.
docker compose config --quiet
docker compose build
docker compose up -d
docker compose ps
```

Compose publishes only 127.0.0.1:3180. PostgreSQL, Redis and API have no host
ports, and the backend network is internal; only the web also joins an edge bridge for
loopback publishing (no external notification delivery exists). An init
job runs versioned migrations before the API starts. Database storage is
persistent; Redis is disposable. Optional fixture worker:

```sh
docker compose --profile worker up -d worker
# Or a bounded single run:
docker compose run --rm worker python -m farewander.worker --once
```

Worker scans at most 30 wishes/run, up to 3 complete known-price previews/wish,
rotates through wishes, deduplicates prices per trip, respects opt-in, quiet
hours and minimum price-drop thresholds. It logs counts and never sends an
external message. Polling is 1800 seconds plus 0–60 seconds jitter; failures
back off up to 7200 seconds. It expires sessions and outbox entries. API search
responses cache for 120 seconds across users when Redis is available; memory
fallback is bounded to 128 entries and 8 MiB of serialized results. Fixture observations have a fixed synthetic
2026-12-01 timestamp. Cache hits retain the original retrieval time.

## Checks

```sh
.venv/bin/ruff check apps/api
cd apps/api
../../.venv/bin/pytest -q
../../.venv/bin/alembic upgrade head
../../.venv/bin/alembic check
cd ../web
npm run build
npm run typecheck
npx playwright install --with-deps chromium
npm test
npm audit --audit-level=high
```

The API must run on loopback 8180 for Playwright; its harness starts the web
on loopback 3180. Tests cover desktop and 390px mobile, account/wish flows,
server errors, responsive overflow, demo labeling, budget empties, details
and automated WCAG checks. Screenshots/traces are ignored under test-results.
SQLite unit tests create isolated temporary stores; PostgreSQL integration
is exercised by scripts/compose-smoke.py against a running Compose stack.

```sh
.venv/bin/python scripts/compose-smoke.py
.venv/bin/pip-audit -r apps/api/requirements.lock
```

Lockfiles record exact tested versions; update intentionally and rerun all
checks. Runtime and development Python lockfiles are separate. TestClient
currently emits an upstream httpx deprecation warning; interoperability is
covered by integration tests. No airline endpoint is called by any test.

### Round 3 fare history and Discord

Opt a dream trip into demo scanning and run the worker once to populate
first seen, last seen and changes. The worker shares identical quote scopes
through Redis and processes at most 30 opted-in wishes per run. The default
scheduled interval is 12 hours (maximum 24 hours). At most 20,000
observation states and 40,000 changes are retained. Set `FARE_HISTORY_DAYS`
to 1–90 days (default 30) in the worker environment. A failed or partial
provider result never marks a missing fare as unavailable. History is
visible from the wish that owns the search. It contains synthetic
observations while fixture mode is enabled.

Discord is disabled in base Compose. For local integration tests, use a
disposable key and fake transport. To enable real Discord, provision a
Fernet key file outside the checkout with group read for container GID
10001. Protect its parent directory and keep the file at mode 0440,
root-owned, group 10001 on this Linux host. Set `DISCORD_KEY_FILE` to the
absolute host path in the external Compose environment. Apply
`compose.discord.yaml` in addition to the base and production overrides.
It mounts the key read-only to the API and worker, and adds egress only to
the worker. For the production deployment script, create the root-owned
`/etc/farewander/discord.enabled` marker after setting the key path. Remove
the marker and redeploy to disable delivery.

A signed-in user supplies their own webhook through Discord settings.
The URL is encrypted at rest, omitted from responses and logs, and
accepted only for HTTPS `discord.com/api/webhooks/…`. Requests do not
follow redirects or use environment proxies. The worker checks for queued
tests approximately every 20 seconds when enabled, with one test per minute
per account. Wish notifications require a separate opt-in and honor local
quiet hours, price drops, deduplication and channel cooldown. Delivery is
at-most-once per queued event. A timeout can be ambiguous and is reported
as failed without automatic retries. A webhook test sends a real labeled
demo message when enabled, so use a channel you control. Keep the encryption
key with your existing recovery plan. Replacing it without reencryption
requires users to re-save webhooks.

The calendar compares known party flight subtotals within the bounded
date window. Alternate returns are opt-in for known airport groups and
require three hours of additional transfer time. Ground costs are unknown,
so those itineraries are excluded from budget-constrained searches and
automated price alerts.

## Round 4 private operations and notification integrations

The owner console is available at `/admin`. It accepts the out-of-band
`ADMIN_TOKEN` as a bearer token and retains it only in page memory. The API
does not expose saved provider credentials, and no application container gets
the Docker socket or host access. User role changes, provider configuration,
schedule changes, scan requests, channel switches and feature flags are
audited. Provider records are validated and disabled; activation returns a
conflict until an authorized runtime adapter exists. See
[`PROVIDER_ONBOARDING.md`](PROVIDER_ONBOARDING.md) before requesting any
provider access. Schedules are not availability.

Email and browser push are opt-in per account and per dream trip. Quiet hours,
cooldown, deduplication and bounded at-most-once queues apply. Delivery is off
by default and needs both the explicit Compose integration overlay and an
owner channel switch. In production, create `/etc/farewander/integration-secrets`
outside the repository with owner `root:10001`, directory mode `0750`, and
files owned by `root:10001` with mode `0440`. Place `data.key`,
`smtp-password`, and `webpush-private.pem` there. Generate `data.key` once
with the installed Python cryptography package and keep it in the normal
secret recovery plan. Supply non-secret SMTP and Web Push settings through
`/etc/farewander/production.env`; never put them in Git. Set
`FAREWANDER_SECRET_DIR=/etc/farewander/integration-secrets` in that external
environment file. Then validate the fully resolved configuration without
printing it:

```sh
docker compose --project-name farewander-production \
  --env-file /etc/farewander/production.env \
  -f compose.yaml -f compose.production.yaml -f compose.integrations.yaml config --quiet
```

Only after separate owner approval, the operator may deploy with that same
file list. `compose.integrations.yaml` adds outbound networking only to the
private worker. It is intentionally absent from the standard deploy command.
The operator then enables a channel in `/admin`; each user separately opts in
and verifies their address/subscription. Discord uses the same protected data
key for webhook encryption. Its test sends a real, clearly labeled demo
message, so use only a controlled destination. Do not enable paid provider
usage or outbound notifications as part of routine deployment.

Workers read the database schedule and retain fare history for its configured
1–90 day window and administrative audit rows for 1–365 days (default 90).
Scan and delivery history is trimmed to 30 days; audit rows also have a hard
10,000-row cap. Dashboard storage figures are estimates from
PostgreSQL and the API container; check host and Docker metrics for the
production baseline. Round 4 adds the additive Alembic migration `0003`.
