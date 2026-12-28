# Round 5 report

Updated: 2026-12-28

## Reference implementation review

The four repositories were cloned to a temporary directory and their source,
dependency manifests, recent commits, licenses, issue lists and pull requests
were reviewed. The requested public websites were reviewed for visible UX.
No airline endpoint was called and none of the reference applications was run
against Frontier. Project-specific findings and file paths are in
[REFERENCE_PROJECTS.md](REFERENCE_PROJECTS.md).

Key conclusions:

- `gowild-search` uses Playwright to read a Frontier booking page's embedded
  flight payload; its open PR #1 is largely deployment follow-up. No license
  was found. The method is excluded.
- `flights` is MIT licensed and has useful normalized airport, cash, mileage,
  flight and route models. Its Frontier client fetches a public-facing APIM
  key, mints an anonymous token, and calls undocumented Frontier endpoints.
  That client is not reused.
- `FrontierWildWatch` is MIT licensed, but documents mobile signing to bypass
  anti-bot controls. That path is excluded. Its typed query outcomes distinguish
  blocked access, network, parse and schema errors.
- `GWsearch` uses booking-page requests and optional browser cookies, has no
  identified license, and has open reports of 403s and page changes. Its code
  is not reused.
- The 1491 Club page did not expose readable content to the review tool. How To
  GoWild's visible UX includes airport personalization, booking-window context,
  route/departure views and award tools. These are UX references, not data
  permission. Its schedules and estimated map positions do not prove inventory.

No working, authorized GoWild provider can be integrated from these projects.
No reference provides a verified authorized paid-fare or award feed either.
Paid provider usage remains disabled. A supplier-approved documented API,
written authorization where required, credentials, and owner approval before
any usage that can incur cost are the remaining prerequisites for real fares.

## Implementation

FareWander's existing provider pool now supports a fixed set of failure
categories: access blocked, authentication, rate limited, network error,
timeout, parse error, schema change, and upstream error. Provider health stores
the safe category and timestamp without retaining exception text, upstream
payloads, headers, or credentials. A later success clears the last failure.
This adds operationally useful diagnostics without enabling any source or
changing the existing fixture/live separation.

The fixture remains conspicuously demo-only and unbookable. No synthetic
functionality was added, and no provider credentials were supplied or used.

## Validation and production

- API: `ruff check .` passed; `pytest -q`: **45 passed, 1 skipped**. One
  existing Starlette/httpx deprecation warning remains.
- CI run [52178048891](https://github.com/Frank-Lom/FareWander/actions/runs/52178048891):
  API, web and Compose jobs passed, including web browser checks and Compose
  smoke tests.
- Deployed commit: `d0f407604826e3249193cb55e82990ba9ae1a11a`.
- Only the API image was rebuilt and only the API container was recreated. No
  migrations, web build, worker restart, TLS, DNS, firewall or ingress change
  was needed.
- Origin TLS readiness and Cloudflare edge `https://farewander.net/api/ready`
  both returned `{"status":"ready","mode":"demo"}`. The public home page
  returned HTTP 200.
- API, web, PostgreSQL and Redis report healthy. Worker is running with
  restart policy `unless-stopped`; its database heartbeat is current. Port 80
  has no listener. Nginx remains on 443; SSH remains on 22. Container services
  have no published ports.

## Resource and cleanup snapshot

The host has 2 vCPUs and 1,973 MiB RAM. The 5.8 MiB temporary research clone
tree and project pytest/Python caches were removed. No production data, Docker
volumes, secrets or unrelated files were touched.

| Snapshot | Available RAM | Available disk | Container memory |
|---|---:|---:|---:|
| Before temporary cleanup | 639,045,632 bytes (~610 MiB) | 16,277,430,272 bytes (~15.16 GiB) | API 78 MiB; web 41 MiB; worker 62 MiB; Redis 7 MiB; PostgreSQL 49 MiB |
| After cleanup, before deploy | 639,868,928 bytes (~610 MiB) | 16,277,901,312 bytes (~15.16 GiB) | unchanged |
| After API deploy | 636,583,936 bytes (~607 MiB) | 16,275,759,104 bytes (~15.16 GiB) | API 99 MiB; web 73 MiB; worker 62 MiB; Redis 8 MiB; PostgreSQL 34 MiB |

The disk free-space increase directly after cleanup was about 0.45 MiB despite
5.8 MiB of logical clone content; container/build storage allocation and
filesystem accounting make the observed available-space delta the measured
recovery. The API build consumed about 2 MiB net disk afterward. CPU values
from `docker stats` were instantaneous and below 1% per container at the
snapshot; no sustained load benchmark was run.

## Remaining owner action

To obtain real flight data, provide a supplier-supported and authorized API
path, its contractual/data-use restrictions and credentials through the
documented secret workflow. Approve any spend before activating a paid API.
Until then the public application remains a safe fixture demo.
