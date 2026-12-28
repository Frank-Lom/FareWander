# Round 2 · Discovery, profiling and VPS cleanup

Completed on 2026-12-27 on the existing Debian 13.6 VPS with 2 vCPUs and
1,973 MiB RAM. GitHub is the canonical source for code. No new services,
packages, releases, or database backups were created.

| Host snapshot | Before | After |
|---|---:|---:|
| Root filesystem available | 14,368,837,632 B (13.38 GiB) | 19,183,161,344 B (17.87 GiB) |
| Root filesystem utilization | 43% | 24% |
| RAM used | 1,235 MiB | 1,186 MiB |
| RAM available | 738 MiB | 786 MiB |
| Swap | 0 MiB | 0 MiB |

Recovered **4.48 GiB** of available disk. RAM values are host snapshots with
active remote development sessions. The session cgroup had no configured
memory cap and was around 1.34 GiB during post-cleanup sampling. No host
service was using Docker. The prior test daemon was stopped, and inspection
showed no containers or mounts in its dedicated data root. Prior deployment
records identified both test-named PostgreSQL volumes, including the
production-shaped smoke-test volume, as disposable fixture data.

Removed the project-only Docker images, test volumes and build cache,
extracted test runtimes, a test restore dump, the old Next build, screenshots
and traces, project-owned Playwright downloads, Node dependencies and stale
test logs. The only Playwright cache registry entry referenced this checkout.
The local SQLite development database, Python environment, staged origin
configuration and /etc/farewander credentials were retained. The production
Compose, Nginx and firewall configuration in Git was preserved.

## Search measurements

Fixed benchmark: DFW to eight destinations, 32 calendar days, two passengers,
round trip, default price ranking. Twenty sequential in-process FastAPI
requests for each cold and warm measurement, with an empty cache per cold
request. Browser, Docker and external network overhead are excluded. Peak
allocations use a separate traced cold sample. See
`PYTHONPATH=apps/api .venv/bin/python scripts/profile-search.py`.

| Measurement | Before | After |
|---|---:|---:|
| Cold p50 | 337.0 ms | 87.0 ms |
| Cold p95 | 408.4 ms | 121.9 ms |
| Warm p50 | 17.5 ms | 22.9 ms |
| Warm p95 | 21.1 ms | 25.7 ms |
| Peak traced Python allocations | 25.93 MiB | 3.65 MiB |
| Process peak RSS for benchmark | 137.55 MiB | 95.95 MiB |
| Total matches | 15,841 | 15,841 |
| Response body | 273,104 B | 273,104 B |

The original matcher compared every outbound with every quote, recomputed
costs and local times, and built a validated Trip for each match before
discarding all but 200. The new matcher indexes eligible reverse routes,
precomputes quote facts and uses a bounded heap for the response and alert
previews. Exact counts and ranking are preserved in the measured workload.
Warm requests still decode the cached response and run schema serialization.
The single warm sample series was slightly slower, so no warm improvement is
claimed. The byte cap on the fallback cache bounds memory under varied query
loads, and the worker reuses identical wish searches within a single run.

## Discovery and verification

Fixture search now covers inbound one-way discovery, anywhere exploration,
NYC and Sarasota/Tampa presets, a separate latest return date, and filtering
or comparing paid returns on the same route. Cards distinguish one-way and
incomplete round trips, show leg totals and connection times, and retain demo
and missing-price labels. Saved wishes reopen in discovery with their prior
constraints and can be updated. Saving from a trip card scopes the wish to
its origin and destination. The API still accepts previously saved payloads
through default values for the new fields.

Local verification ran Ruff, TypeScript and 35 Python tests. The
PostgreSQL/Redis integration requires disposable services and is exercised by
GitHub Actions alongside production build, container checks and Chromium
desktop/mobile checks. The reference review, including access limits and
remaining feature gaps, is in [REFERENCE_PROJECTS.md](REFERENCE_PROJECTS.md).

The site remains inactive. The Origin CA certificate/key and Cloudflare
dashboard settings remain activation prerequisites. No live fare provider
was verified or enabled.
