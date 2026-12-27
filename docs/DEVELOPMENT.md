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
