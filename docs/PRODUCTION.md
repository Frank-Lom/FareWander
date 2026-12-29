# Production origin for farewander.net

Cloudflare proxies the apex and www records to this VPS. Cloudflare redirects
HTTP at the edge and connects to Nginx on TCP 443 with Full (strict). Nginx
redirects www to the apex with 308 and preserves the path and query. The
wildcard SAN covers future first-level hostnames. Nginx currently serves only
the apex and www.

```mermaid
flowchart LR
    Visitor -->|HTTPS| CF[Cloudflare]
    CF -->|TLS 443 · Full strict| NG[Host Nginx]
    NG -->|Private Docker bridge| Web[Next.js]
    Web -->|Internal Docker network| API[FastAPI]
    API --> DB[PostgreSQL volume]
    API --> Cache[Redis]
```

Production uses project `farewander-production` and
`compose.production.yaml` in addition to `compose.yaml`. All services have
zero published Docker ports. Host Nginx connects to `172.30.247.2:3180` on
`fw-prod-edge`. PostgreSQL, Redis, API, migration and worker use
`fw-prod-private`. The API and worker also join `fw-prod-egress` for the
configured read-only flight provider; web, database, cache and migration
containers do not. Adapter redirects stay on `booking.flyfrontier.com`. No
service publishes a container port. Check that `172.30.247.0/28` is free before deploying.
If it conflicts, update the subnet and frontend IP in Compose, Nginx and
`BRIDGE_ADDRESS` in the operations script together.

## Certificate and external settings

In Cloudflare SSL/TLS → Origin Server, create an Origin CA certificate with
SANs `farewander.net` and `*.farewander.net`. Save the PEM certificate and
private key separately. Transfer both over SSH to a root-only directory
outside the checkout, for example `/root/farewander-origin-incoming/`.
Set the directory to 0700 and the key to 0600 before running:

```sh
cd /srv/farewander
sudo infra/production/ops.py certificate \
  /root/farewander-origin-incoming/origin.pem \
  /root/farewander-origin-incoming/origin.key
```

Nginx reads **`/etc/farewander/tls/current/origin.pem`** and
**`/etc/farewander/tls/current/origin.key`**. The installer validates both SANs,
validity and signature against Cloudflare Origin CA roots, and the key match.
It installs a versioned pair with root-only permissions and switches the
active directory atomically. If Nginx is running, it tests the configuration
before reload and restores the previous pair on failure. Record the expiry
and renew before it expires. Keep any retained previous keys root-only.

In the Cloudflare dashboard:

1. Set proxied DNS records for the apex and www pointing to this origin. Add
   IPv6 origin records only when the origin IPv6 path has been verified.
2. Enable **Always Use HTTPS** at the edge and set SSL/TLS to **Full (strict)**.
   Verify any hostname rules also select Full (strict).
3. Add a Cache Rule to bypass caching for hostnames `farewander.net` and
   `www.farewander.net`. Place it so no matching cache override can win.
   Nginx also emits `private, no-store` and `Cloudflare-CDN-Cache-Control:
   no-store` across the site, including authenticated pages and all API
   responses. Revisit static caching separately if needed.
4. Enable WebSockets if disabled. For SSE, send periodic heartbeats within
   the edge and origin idle timeouts and test streaming through Cloudflare.

Cloudflare references: [Origin CA](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/),
[Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/),
[Always Use HTTPS](https://developers.cloudflare.com/ssl/edge-certificates/additional-options/always-use-https/).

## Host setup and activation

Run the audit again immediately before activation and keep the active SSH
session open. The VPS was audited with SSH on TCP 22, remote development
listeners on loopback, no web/container services and an empty nftables
ruleset. Existing firewall managers, routes or listeners require review
before deployment. Preserve provider-side SSH access and established sessions.

Install Nginx, nftables, OpenSSL, curl, Python 3, logrotate and a supported
Docker Engine with Compose v2.24.4 or later. On fresh Debian, mask the stock
`nginx.service` before installing the Nginx package so its default port 80
site cannot start. FareWander uses its own `farewander-nginx.service`. Enable
Docker at boot for container restart policies. Leave existing firewall
services as configured and avoid a global nftables reload that flushes
independent tables. Review the audit and Docker configuration before changing
any host rules or enabling forwarding. The production setup requires Linux
bridge networking and the normal Docker firewall backend.

```sh
cd /srv/farewander
sudo infra/production/ops.py audit
sudo infra/production/ops.py prepare
sudo infra/production/ops.py deploy /srv/farewander
```

`prepare` stages configuration and creates `/etc/farewander/production.env`
with independently generated secrets on first run. It leaves listeners and
firewall unchanged. Directory permissions are 0700 and secrets are 0600,
owned by root. Preserve that environment across redeploys and secret rotation.
Docker administrators can inspect container environments. Never paste
resolved Compose config or keys into logs, a chat, or Git.

`deploy` requires the installed certificate, audits existing listeners and
rules, validates zero published ports and HTTPS cookie/origin settings, then
runs `nginx -t`. It builds images, installs the independent firewall service
and range refresh timer, starts Compose with migrations and waits for health.
It probes the private frontend before opening the Nginx listener and verifies
origin HTTPS using the Origin CA roots. Nginx has automatic restart on
failure, dedicated log rotation and a configuration test before every reload.
The Compose service health checks, restart policies, bounded JSON logs and
persistent PostgreSQL volume apply in production. Redis is disposable. The
production override runs the worker using the already-built API image and
keeps it off public networks. Deployment builds and starts services serially
on the VPS. Check worker health by confirming that its container is running
and it logs a successful scan. External notifications remain disabled unless
separately configured.
Container health state is monitored separately from restart-on-process-exit.

After activation, verify the Cloudflare edge from a separate network:

```sh
curl -fsS https://farewander.net/api/ready
curl -sSI 'https://www.farewander.net/a?b=1'
curl -sSI http://farewander.net/
```

Expect readiness JSON, a 308 to the exact apex URL, and an edge HTTPS
redirect. Verify Full (strict) in the dashboard, check the API response
contains `private, no-store`, and test that direct non-Cloudflare TCP 443
times out for each configured origin IP. Confirm TCP 80 has no host listener
and SSH remains reachable. Secure cookies apply to the apex.

## Firewall and Cloudflare range updates

The dedicated `inet farewander` table filters new traffic to host TCP 443
for official Cloudflare IPv4 and IPv6 ranges. It blocks non-loopback TCP 80
and UDP 80/443, preserves established/related connections, and leaves SSH
and unrelated ports to existing policy. A forward hook priority of -10
drops new cross-interface traffic to FareWander bridges before Docker's
usual filter rules can accept it. Host Nginx can still reach the frontend.
Keep zero published ports in the production override to avoid either Docker
DNAT or a userland proxy creating a new ingress path.

Nginx restores visitor IP from `CF-Connecting-IP` only for the same official
ranges. It replaces forwarded client IP headers, omits queries from access
logs, limits requests and connections per restored IP, and sets body and idle
timeouts. HTTP/1.1 upgrade and unbuffered proxy responses support WebSocket
and SSE. Compression is limited to static content types. The API's existing
process-level rate limit remains a shared conservative cap behind the proxy.

`farewander-ranges.timer` runs daily with jitter. The updater downloads the
official API and separate published lists over HTTPS and requires agreement
for both families. It rejects malformed, duplicate, overlapping, unusually
broad or unexpectedly sized lists. It checks the rendered nftables batch and
replaces only the owned table in one transaction. Nginx validation precedes
reload and failure restores the previous trust and firewall rules. Fetch or
validation failure before apply leaves current rules active. Use
`journalctl -u farewander-ranges.service` to investigate failures. Start the
refresh manually with `systemctl start farewander-ranges.service`.

References: [Cloudflare IP ranges](https://www.cloudflare.com/ips/),
[Docker port publishing](https://docs.docker.com/engine/network/port-publishing/),
[Nginx real IP module](https://nginx.org/en/docs/http/ngx_http_realip_module.html).

## Authenticated Origin Pulls

AOP is staged through `/etc/farewander/aop.conf`. Configure zone or
hostname AOP on Cloudflare for both names first. Install the dedicated
client CA or trust material at `/etc/farewander/tls/aop-client-ca.pem`.
Use a CA restricted to this zone, or pin the intended client certificate
per Cloudflare guidance. The shared global AOP certificate authenticates
the Cloudflare network and is shared across zones. Copy the supplied
`aop.example.conf` to `aop.conf` after saving the prior configuration.
Run `nginx -t -c /etc/farewander/nginx.conf` before
`systemctl reload farewander-nginx.service`. Verify through Cloudflare and
confirm a direct TLS client without a client certificate is rejected.
Restore the previous include and validate/reload if the edge check fails.
[Cloudflare AOP documentation](https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/).

## Rollback and backups

Use Git commits/tags for code rollback and retain at most a bounded last-known-good
release/image when needed. **Do not make pre-release repository archives or full
database backups for every change.** Before real user data exists, disposable
fixture/test volumes do not require historical backups. Once real user data is
collected, maintain tested encrypted off-host backups of persistent data with a
modest retention policy; take an additional verified snapshot only before
irreversible/destructive data migrations. See [RESOURCE_POLICY.md](RESOURCE_POLICY.md).
Roll back a compatible application schema with
`sudo infra/production/ops.py rollback /path/to/previous/release`. This
runs the deployment checks using the same project and external secrets.
Restore database data separately if the previous schema is incompatible.
Roll back any changed origin configuration by restoring the saved files
under `/etc/farewander`, testing Nginx, then reloading. Previous certificate
pairs can be reinstalled with the certificate command. For a fail-closed
shutdown, run `sudo infra/production/ops.py stop-origin /srv/farewander`.
The firewall and persistent volumes stay in place.

For the backup commands in [Deployment](DEPLOYMENT.md), use this Compose
prefix from the release directory and keep backups outside Git:

```sh
sudo docker compose --project-name farewander-production \
  --env-file /etc/farewander/production.env \
  -f compose.yaml -f compose.production.yaml
```

For an enabled live provider, set `FARE_PROVIDER=frontier_http` in
`/etc/farewander/production.env`. The default budget is 12 request units per
minute, at most six route/date operations per search, a 30-minute cache, and a
12-hour scheduled scan interval. Redis enforces the shared budget and provider
request lock across API and worker processes. Access refusals stop the
provider. Results are unofficial Frontier website observations, not an
endorsement or a booking. The paired one- and two-adult searches indicate the
reported Standard, Discount Den and GoWild amounts are per person. Missing
fees remain unknown. GoWild offers may have undisclosed remaining-seat counts
and are labeled accordingly. Award fares appear only when actual mileage and
fee fields are returned.

### Booking-window-aware discovery

The optional worker discovery queue targets GoWild's published standard
windows in the origin airport's local calendar: tomorrow for domestic routes
and ten days out for routes with an international endpoint. Frontier also says
some eligible early-booking offers may appear sooner for an additional charge;
those are a separate low-frequency tier and are never assumed to exist. See
Frontier's [booking window guidance](https://faq.flyfrontier.com/help/can-i-book-flights-in-advance)
and [GoWild international terms](https://faq.flyfrontier.com/help/can-i-book-international-flights-using-the-gowild-pass).

The `/admin` schedule keeps saved-wish work first, then rotates home-origin
routes, routes returning to a preferred airport, recently provider-observed
routes and general historical candidates. GoWild outbound observations enqueue
the configured 1/2-night reverse-route checks. Return searches use the normal
mixed-fare provider path, so returned GoWild, Discount Den and Standard results
remain separately classified. A mixed GoWild/paid trip is a pair of separately
priced legs; Frontier says those fare types cannot be combined on one
reservation.

Budget controls are separate: checks per run, provider request units per day,
scanner request units per minute and request units reserved for interactive
searches. Each Frontier itinerary lookup reserves two request units. The
worker uses the same Redis minute bucket as the API and stops when either its
smaller scanner ceiling or the operator's shared provider ceiling is reached.
The 12-hour worker cadence and single-request concurrency are unchanged. The
defaults are six checks/run, 12 provider request units per scan, 12 units
per day, two scanner units per minute and six units/minute reserved for
interactive calls. Scheduled wish searches share the daily and per-scan unit
limits and are attempted before discovery checks; rotating the first selected
wish across cycles avoids one broad query starving other wishes. Administrators
can tune each value without rebuilding containers.

The admin scanner panel reports today's checks, successful observations,
GoWild fare observations, failed/partial checks, daily request-unit use,
30-day active route coverage, cache-hit ratio and the most recent priority-route
check. The worker's next scan time remains visible. These figures describe
observations and checks, not a guarantee that unscanned routes lack flights.

BTS candidate priority uses the most recently reported T-100 month and
provider-observed route frequency. The stored BTS catalog currently retains a
route's latest reporting month, not its full month-by-month departures series;
therefore it can down-rank older evidence but cannot reliably identify seasonal
patterns from BTS frequency yet. No seasonal route is marked unavailable.

## Administration and external integrations

The administrator console is at `https://farewander.net/admin` and accepts a
protected administrator session or the root-managed `ADMIN_TOKEN` from the
external production environment. The token stays in browser memory. Production Compose grants no
Docker socket, host access or published ports. Provider egress is limited to
API and worker containers on the private bridge network; database and Redis
remain private from inbound traffic.
The dashboard supports user roles/status, disabled provider configuration,
scan settings and history, worker health, notification switches/history,
storage, runtime flags and audit review. Provider activation is controlled by
the root-managed production environment, independently of notification
configuration.

Public registration always creates a regular user account. It does not grant
administrator access to the first registrant. Provision the owner token through
the root-managed production environment and use it only at `/admin`; keep it
outside Git and rotate it through the documented secret-management procedure.
The initial account is created once through `/api/admin/bootstrap`, which
requires that owner token and refuses if an administrator or username `admin`
already exists. It stores the requested initial credential only as a password hash and sets
`must_change_password`. Public login rejects that account until its password
is changed; deployments never recreate or reset it.
The protected one-time change is at `https://farewander.net/admin/setup` and
requires the root-managed token plus a new password of at least 12 characters.
Retrieve only the token over SSH with:

```sh
sudo awk -F= '$1 == "ADMIN_TOKEN" { print substr($0, index($0, "=") + 1) }' \
  /etc/farewander/production.env
```

The initial password cannot be used for public login. After changing it on the
protected setup page, sign in at
`https://farewander.net/wishes` with username `admin` and the new password,
then open `https://farewander.net/admin`. Admin account sessions use CSRF
protection; the root-managed token remains available as an operator recovery
credential. Runtime registration and search limits are persistent and audited.
Administrators can search, disable, promote and reset account passwords; resets
revoke all active sessions. Review other accounts before granting roles.

### Anywhere route candidates and background discovery

Anywhere search uses separately labeled `candidate` and `provider_observed`
routes. Candidate rows are never evidence of current service, a schedule, fare
or seat availability. The production candidate source is the public [BTS
TranStats T-100 Segment table](https://www.transtats.bts.gov/DL_SelectFields.aspx?QO_fu146_anzr=Nv4+Pn44vr45&gnoyr_VQ=FMG),
filtered to Frontier's F9 scheduled-service records with performed departures.
The importer reads the previous and current reporting years, keeps the latest
reported period per route, and adds the reverse direction as a separate
inferred candidate so return searches can be attempted. T-100 reports completed
monthly segments and is delayed; it does not contain dates/times for future
flights. International records are included when the BTS table has a U.S.
endpoint. Foreign-to-foreign flights are outside that source's coverage.

Frontier timestamp normalization also requires an IANA timezone for every
airport code. The compact checked-in catalog in
`apps/api/farewander/airport_catalog.py` covers current BTS candidate endpoints
using `airportsdata` (MIT, pinned snapshot commit
`2ebe87f9f98f76f6edb084ea51283b85f1b5fe0f`). It supplies airport display names
and daylight-saving-aware zones, not route or schedule evidence. If a future
BTS refresh introduces an airport absent from this snapshot, the provider
reports a schema failure rather than guessing a timezone.

The API/worker use a bounded standard-library downloader (20 MiB archive cap,
80 MiB expanded CSV cap, schema checks and request timeouts). Automatic catalog
refresh is operator-controlled in `/admin`, defaults to 30 days when enabled,
and retries a failed refresh no more than once per 24 hours. Failures preserve
the last successful catalog and expose only a sanitized error type. Manual
operator-supplied `AAA-BBB` candidate imports remain available and are kept
separate from BTS candidates and provider observations.

The scanner persists its priority tiers, route cursor, daily budget use, scan
tasks and observations in PostgreSQL. Coverage estimates use the active
request-unit budget and are planning estimates. Anywhere searches remain
on-demand; never interpret an unscanned route as unavailable. Outcomes remain
`cached`, `observed`, complete `empty`, `partial`, or `provider unavailable`;
access denial and provider errors are not empty inventory.

### Discord setup

Discord delivery remains disabled until the owner has provisioned the
root-managed key and optional egress overlay described below. Each signed-in account can add up to ten named, encrypted Discord webhooks,
choose destinations per wish, set a cooldown, and explicitly queue a test.
Secrets are never returned by the API. The owner controls global availability
and the worker-only egress overlay. Keep `/etc/farewander/production.env`
and `/etc/farewander/integration-secrets` root-managed; never put the webhook,
Fernet key, or secret file contents in Git, shell history, a ticket, or logs.
Prepare a dedicated key file outside the checkout at
`/etc/farewander/integration-secrets/data.key`, with directory owner `root:10001`
and mode `0750`, and file owner `root:10001` and mode `0440`. Set
`DISCORD_KEY_FILE=/etc/farewander/integration-secrets/data.key` in the root-only
`/etc/farewander/production.env` (mode `0600`). Generate a Fernet key directly
into that protected file; never print it in a terminal transcript. Validate
the `compose.discord.yaml` overlay and read-only key mount before activation.
Only then create `/etc/farewander/discord.enabled` and redeploy. The marker
adds worker-only Discord egress. Enable the global Discord switch in `/admin`
after deployment; each user must separately opt in for each wish. A Discord
test sends one real, labeled test message to the selected user-owned webhook;
do not run it without the channel owner's intent. Remove the marker and
redeploy to turn external Discord delivery back off.

### HTTP 403 investigation

The retained acceptance failure was a scripted `POST /api/search` and did not
include a browser `Origin` header. FareWander permits a missing `Origin`; when
present, it requires an exact match to `PUBLIC_ORIGIN`. Production configuration
was verified to equal `https://farewander.net`. `/api/search` is public and is
not behind the signed-in CSRF check. Nginx access logs and application logs
contained no matching 403 for the failed probe; no Frontier request is shown.
The response therefore did not originate from FareWander or Frontier, but
available evidence does not distinguish Cloudflare from another upstream edge
rule because the response's Cloudflare Ray ID and security event were not
retained. No Cloudflare control was changed and no retry was sent. To resolve
the remaining source, the owner should use the ordinary website workflow and,
if it still fails, inspect Cloudflare Security Events for the request timestamp
and Ray ID, then adjust only the specific matching rule if warranted. A
same-origin application test confirms that `Origin: https://farewander.net`
passes FareWander's origin check; it does not validate the external Cloudflare
browser path.

### 2026-12-29 Round 8 deployment check

Commit `65546c2c7acf367a80b77e683b62bbcb074801d3` deployed successfully with
the guarded production script. Migration `0008` is active. API, web and worker
are healthy; Redis and PostgreSQL stayed running. Origin TLS verification and
public readiness returned 200 over IPv4 and IPv6. The origin listens on 443
only, TCP 80 has no listener and remains dropped, and new origin TCP 443 is
restricted to the Cloudflare IPv4/IPv6 sets. `www` and HTTP redirects retained
the tested path and query. The authenticated owner dashboard returned
`Cache-Control: no-store`.

The 2026-12-29 route-catalog refresh imported 1,138 directional historical
candidates through 2026-09, covering 119 airport codes including international
markets with a U.S. endpoint. The catalog retains two provider-observed routes
separately. The active schedule is 12 hours, with six route/date checks per run,
a 14-day horizon and party size two; priority origins are DFW, LAS, DTW, SRQ,
MCO, JFK, LGA and EWR. Dashboard estimates are 247 days for the current
priority-origin batch and 1,328 days for the full catalog under the nominal
budget. Rotation advances route and date cursors independently, so coverage
does not remain on the first routes.

The first production scan before the airport metadata correction received
HTTP 200 for DFW-SEA on 2026-12-30, but the parser reported
`response_schema_failure` because SEA was absent from the previous small
timezone list. After the pinned airport catalog passed CI and was deployed, the
restarted worker completed five queued real checks and stored 114 fare
observations: two route tasks were `observed` (DFW-LAS, DFW-DTW) and three were
`checked_partial` (DFW-SLC, DFW-JAX, DFW-TUS). The previous DFW-SEA task was not
automatically retried, so live DFW-SEA normalization remains unverified.

A bounded live DFW-to-Anywhere search for two adults returned HTTP 200, 27
provider-observed matches, one calendar day, three GoWild, 12 Discount Den and
12 Standard matches. It was explicitly marked partial and no award fares were
returned. A bounded DFW-LAS round-trip search returned HTTP 200 with 1,032
matches (the API returned its 200-trip cap), all displayed combinations in
that response were paid outbound plus paid return. The search included
observed return itineraries, but provider return-status metadata remained
`unknown`; this does not prove GoWild-outbound plus paid-return combinations.
No direct booking or availability is confirmed by these observations.

A separate flexible-return request encountered a 22,656-byte HTTP 200 HTML
response without `FlightData`, recorded as `response_schema_failure`. The
provider is in its configured five-minute failure cooldown; it did not return
HTTP 401, 403 or 429. No further upstream retries were made. The admin
diagnostics show this precise parser stage/status and the dashboard shows the
affected scan task, rather than labeling it empty inventory.

The production scan worker restarted with the deployment and completed a
scheduled pass without a worker crash after migration 0011. The migration
stores provider failure codes and sanitized diagnostics; the earlier internal
varchar(16) failure is no longer reproducible. Discord delivery is system
enabled, the encryption key remains root-managed outside Git, and there are no
user webhooks or pending deliveries; no channel messages were sent. Owner
password credentials were not changed.

After the final deployment, available memory was 564 MiB and root disk free
space was 12 GiB. Container memory was web 77 MiB, worker 73 MiB, API 98 MiB,
Redis 8 MiB and PostgreSQL 44 MiB. No temporary build or research artifact is
retained in the repository.

### 2026-12-30 booking-window scanner deployment

Commit `677d97fd950c975745e50c24e2aedba0f130d865` passed CI run
`52586878971` (API, web/Playwright and Compose) and deployed with the existing
`infra/production/ops.py deploy` command. Alembic is at `0012`. API, web,
PostgreSQL and Redis Docker health checks passed; persisted worker status was
`healthy`. Origin and Cloudflare-edge `/api/ready` both returned HTTP 200.
Nginx's config test passed before reload. The host still listens on 443 and
SSH only; port 80 has no listener. The existing Cloudflare IPv4/IPv6 ingress
allowlist and private application-container networking remain in place.

The persisted schedule retains its 12-hour interval and six discovery-check
per-run maximum. New settings default to 12 upstream request units per run and
per UTC day, two scanner units/minute with six provider units reserved for
interactive searches, a party size of two, 1/2-night return probes, and a
30-day early target every fourth run. Frontier's search requests two units per
route/date query. The first post-deploy scheduled pass spent two units and
recorded one provider-observed route task (`DTW-DFW`); a queued return task was
left queued when the daily request budget was reached. It did not report those
queued checks as empty inventory. No additional manual provider search or
Discord test message was sent.

Resource snapshot before deployment: 652 MiB available RAM, 14 GiB free disk;
web 54 MiB, worker 69 MiB, API 107 MiB, Redis 9 MiB and PostgreSQL 38 MiB.
After deployment: 671 MiB available RAM, 14 GiB free disk; web 40 MiB, worker
72 MiB, API 87 MiB, Redis 10 MiB and PostgreSQL 44 MiB. No temporary local
build or research artifacts remain. The candidate catalog still retains only
its latest BTS month, so seasonal frequency scoring remains a data limitation.

Discord system-wide delivery is enabled, but each user's webhook and watch
remain opt-in; no real channel was contacted during acceptance. Email and
browser push remain disabled. Protected integration files belong under
`/etc/farewander/integration-secrets` with directory mode `0750` and
root:10001 ownership, and file mode `0440` with the same ownership. The
directory is mounted read-only only when the operator chooses
`compose.integrations.yaml`; that overlay gives outbound networking to the
worker only. Store SMTP host/from/username, Web Push public key/subject and
`FAREWANDER_SECRET_DIR` in `/etc/farewander/production.env`. Put the shared
encryption key, SMTP password and Web Push private key in protected files in
the directory. Keep all values outside Git. Validate before applying:

```sh
docker compose --project-name farewander-production \
  --env-file /etc/farewander/production.env \
  -f compose.yaml -f compose.production.yaml -f compose.integrations.yaml config --quiet
```

This overlay is not part of the normal deployment command. Do not enable it or
switch on a channel without owner approval. After approval, enable only the
needed channel from `/admin`; users must still opt in individually. Discord
test messages are real outbound messages marked as demo content. Delivery
queues use cooldown, quiet-hour and duplicate suppression and do not retry an
ambiguous send. The standard service footprint and TLS, DNS, firewall and
Nginx settings remain unchanged by the dashboard or this optional overlay.

The application now requires additive database migration `0003`. Deployment
must wait for CI to validate that migration and the web build. Refer to
[`DEVELOPMENT.md`](DEVELOPMENT.md) and
[`PROVIDER_ONBOARDING.md`](PROVIDER_ONBOARDING.md) for protected setup and
provider approval boundaries.

## Production verification and resource baseline

Recorded on 2026-12-27 at 04:31 UTC on the active fixture deployment. These
are light-traffic snapshots. The probes did not rebuild or restart services.

| Check | Verified result |
|---|---|
| Apex DNS and HTTPS readiness | Cloudflare A and AAAA answers. `curl -4` and `curl -6` both returned HTTP 200 with `{"status":"ready","mode":"demo"}`. |
| Apex HTTP redirect | Cloudflare returned 301 to the HTTPS apex and preserved the path and encoded query. |
| Public www DNS (initial check) | Both assigned Cloudflare authoritative servers, `hunts.ns.cloudflare.com` and `wanda.ns.cloudflare.com`, returned authoritative NXDOMAIN for www A, AAAA and CNAME. Cloudflare and Google recursive lookups also returned NXDOMAIN. |
| www redirects with an explicit Cloudflare edge IP | On both address families, HTTP www returned 301 to HTTPS www, then HTTPS www returned 301 to the HTTPS apex. The full chain ended at readiness HTTP 200 with the path and encoded query intact. These probes overrode DNS locally and do not imply that public www resolves. |
| www redirect directly at Nginx | Local TLS verified against Cloudflare Origin CA. Nginx returned 308 to the HTTPS apex with the original path and query. Cloudflare currently issues its own redirect at the edge. |
| Origin ingress | No TCP or UDP 80 listener. Nginx listens on TCP 443 for IPv4 and IPv6. The active firewall allows Cloudflare source ranges only for new non-loopback TCP 443 traffic. Direct tests from a temporary network namespace confirmed that non-Cloudflare IPv4 and IPv6 sources could reach SSH and were blocked on ports 80 and 443. No production container publishes host ports. |
| Production health | Nginx, Docker and the firewall are active. Web, API, PostgreSQL and Redis reported healthy. Migration exited successfully. The worker was running with a successful fixture scan and zero external sends. The Cloudflare range timer was active. |

**DNS issue closed.** The owner confirmed that both assigned Cloudflare
authoritative nameservers now resolve the proxied www record. Public HTTP
redirects to HTTPS, HTTPS www redirects to the apex with the path and query
preserved, and the final response is HTTP 200. The initial probes above
document the earlier state. Full (strict) remains a dashboard setting.

| Host metric | Baseline |
|---|---:|
| CPU | 2 vCPUs, load averages 0.13 / 0.22 / 0.12 (1 / 5 / 15 min) |
| CPU sampling | 63–92% idle across three one-second samples during checks |
| RAM | 1,973 MiB total, 1,480 MiB used, 493 MiB available |
| Swap | 0 MiB |
| Root disk | 24.56 GiB total, 7.43 GiB used, 15.87 GiB available, 32% used |

| Container | CPU | Memory / limit |
|---|---:|---:|
| Web | 0.01% | 44.40 / 256 MiB |
| API | 0.22% | 80.68 / 256 MiB |
| PostgreSQL | 0.00% | 45.02 / 192 MiB |
| Redis | 0.48% | 10.58 / 80 MiB |
| Worker | 0.01% | 51.23 / 256 MiB |

Commands used for this baseline include `uptime`, `vmstat 1 4`, `free -m`,
`df -B1 /`, production `docker compose ps -a`, and `docker stats --no-stream`.
Container figures total roughly 232 MiB in Docker's memory accounting.

Round 3 keeps all fare feeds in demo mode. Discord remains disabled unless
the operator explicitly installs its key and enables the separate worker
egress override. See [development and notification setup](DEVELOPMENT.md).

## Round 4 application release

Verified 2026-12-27 21:48 UTC on commit
`956e64056deda09e50767bab2f2d391948bf3cbb`. GitHub Actions run
[52176077850](https://github.com/Frank-Lom/FareWander/actions/runs/52176077850)
passed API, PostgreSQL/Redis, web, Playwright, dependency-audit and Compose
jobs. Migration `0003` is applied. `/api/ready` returned HTTP 200 locally
through the installed Origin CA and through Cloudflare on both IPv4 and IPv6;
the apex and `/admin` returned HTTP 200. The search API returned fixture
provenance, `demo: true`, `bookable: false`, and its conspicuous synthetic-data
notice. HTTP www redirects to HTTPS, and HTTPS www redirects to the apex with
path and query intact. API responses send `private, no-store`.

PostgreSQL, Redis, web and API are healthy. The worker heartbeat is healthy,
the scan queue is empty, and the migration container exited successfully.
Discord, email and browser push are not configured or enabled. Docker has zero
published ports; host TCP 80 has no listener and Nginx listens on TCP 443 for
IPv4 and IPv6. The Nginx, TLS and Cloudflare real-IP/firewall configuration
files had identical hashes before and after this app-only rollout; Nginx and
the firewall remained active. No DNS, certificate, firewall or ingress
configuration was changed.

| Measurement | Before rollout | After rollout |
|---|---:|---:|
| CPU | 2 vCPU; load 0.28 / 0.32 / 0.24 | 2 vCPU; load 0.39 / 0.38 / 0.36 |
| RAM | 1,973 MiB total; 662 MiB available | 1,973 MiB total; 639 MiB available |
| Swap | 0 MiB | 0 MiB |
| Root disk available | 16,719,839,232 bytes (15.57 GiB) | 16,279,957,504 bytes (15.16 GiB) |
| FareWander container memory | About 232 MiB | About 232 MiB |

The after container snapshot was taken during light request activity. Container
memory after deploy was web 39 MiB, API 78 MiB, worker 62 MiB, Redis 10 MiB and
PostgreSQL 43 MiB. Three unreferenced older FareWander images and five local
pytest/Python cache directories were removed. The previous API and web images
remain for bounded rollback; the old migration image was stale and failed to
recognize revision `0002`, so it was discarded after the new migration image
succeeded. Docker reports 1.134 GiB of images and 1.17 GiB of shared BuildKit
cache, recently reused for this deployment. The cache was retained because
disk has more than 15 GiB free and removing it would force repeated dependency
builds. Net root-disk use rose about 419 MiB for the release images and build
cache. No production data or secret files were removed.

### Round 7 provider audit (2026-12-29)

The currently configured production provider is `frontier_http`, not the fixture
provider described in the dated Round 3/4 snapshots above. A bounded public
search for DFW–LAS on 2026-12-30 for two travelers returned 22 observed trip
rows with `demo: false`, `bookable: false`, source `frontier_http_unofficial`,
a provider observation timestamp and `complete: false`. The UI identifies the
results as unofficial and partial, and provides Frontier recheck links. This
confirms live results in that response only; it does not establish full route
coverage or confirm later inventory. Fixture data remains available only in
explicit fixture mode. No account preferences were written during this audit;
production had no owner account or saved wishes at that time.

### Round 7 application rollout

Commit `16b60530bd46d334186119af1ec659f2d28a62d1` passed GitHub Actions run
[52429678374](https://github.com/Frank-Lom/FareWander/actions/runs/52429678374).
The `0005` account-preferences migration was applied. API, web and worker were
recreated with targeted Compose commands; PostgreSQL and Redis remained running.
No Nginx, certificate, firewall, DNS or ingress settings changed. API/web report
healthy; worker is running. A bounded post-rollout two-adult DFW–LAS search for
2026-12-30 returned 22 unofficial, partial provider observations, `demo: false`,
`bookable: false`, and a Frontier recheck URL. Cloudflare readiness returned
HTTP 200 over IPv4 and IPv6, and www preserved the encoded path/query while
redirecting to apex. API health responses remain `private, no-store`. TCP 80
has no listener; TCP 443 remains at Nginx. Available RAM was 667 MiB before
transient cleanup and 692 MiB after; disk had 13 GiB free. Container memory:
web 38 MiB, API 81 MiB, worker 70 MiB, Redis 10 MiB and PostgreSQL 41 MiB.

### Round 9 administrator and application rollout · 2026-12-29

Commit `6224575209716699449bee82c26751b1fc80d092` passed GitHub Actions run
[52449363110](https://github.com/Frank-Lom/FareWander/actions/runs/52449363110).
Migrations `0009` (first-admin password gate) and `0010` (per-user Discord
webhooks) are applied. The bootstrap endpoint created one `admin` account
because production had zero users and no administrator. The initial password change was required at setup. The owner subsequently
confirmed that the administrator password had been changed and that password
login worked. Deployments never recreate or reset the administrator. The known
default credential is no longer valid; no credential value is recorded here.

The dashboard now supports account search, status and role changes, password
resets that revoke sessions, audited application/search limits, runtime
provider enablement, provider request budget, cache expiry, failure cooldown,
retention, a single-request concurrency limit, scan scheduling, queue and route
management, notification switches, resource metrics and audit history. Discord
supports up to ten encrypted, named webhooks per account, per-wish destination
selection, cooldowns, enable/disable and explicit user-requested test jobs. The
root-managed Fernet key is installed at
`/etc/farewander/integration-secrets/data.key` (mode `0440`, root and container
GID 10001). The Discord Compose overlay gives only the worker the additional
Discord egress network. The global Discord switch remains off; no test message
was sent.

A bounded normal same-origin browser-style POST to `/api/search` returned HTTP
200 through Cloudflare for two adults, DFW–LAS, 2026-12-30. It returned 22 trip
rows and one calendar date from `frontier_http_unofficial`; the provider marked
the response partial (`complete: false`). The public response included the
unofficial-source notice and remains non-bookable. Nginx recorded the request
as HTTP 200. This verifies the public search path for this request and did not
reproduce the earlier 403; it does not imply complete inventory coverage. The
provider's global runtime control remains enabled and the 12-hour schedule
remains configured.

Production API, web, PostgreSQL and Redis are healthy; the worker is running.
The `0010` migration and readiness checks completed. Public `/api/ready` returns
200 over IPv4 and IPv6. `/admin/setup` is served over HTTPS. `www` redirects to
the apex with path and query preserved; HTTP redirects to HTTPS. Origin TCP 80
has no listener and is dropped by nftables; TCP 443 is limited to the current
Cloudflare IPv4/IPv6 sets. Docker publishes no application or data ports.

| Measurement after rollout | Value |
|---|---:|
| Host memory available | 618 MiB of 1.9 GiB; no swap |
| Root disk available | 13 GiB of 25 GiB |
| Web container memory | 42.9 MiB / 256 MiB |
| API container memory | 93.6 MiB / 256 MiB |
| Worker container memory | 68.3 MiB / 256 MiB |
| Redis container memory | 11.1 MiB / 80 MiB |
| PostgreSQL container memory | 46.6 MiB / 192 MiB |

After this Round 9 snapshot, the owner confirmed successful password change
and administrator login. External Discord delivery still requires each user
to add their own webhook and opt in to a watch; the administrator controls
only system-wide availability. No real-channel test should be sent without
explicit user action.
