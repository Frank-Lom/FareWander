# Community project reference survey — research only

These public implementations are **reference material for scope, data modeling, UX, engineering approaches, and failure modes**. They are not dependency recommendations, authorization to access Frontier systems, or proof that an integration currently works. Do not copy code until license compatibility is reviewed. Verify commit dates, current state, and claims before documenting findings. The owner wants these evaluated explicitly, not dismissed without inspection.

## Projects to study

1. **nathan815/gowild-search** — https://github.com/nathan815/gowild-search (especially https://github.com/nathan815/gowild-search/pull/1). A Next.js/Playwright GoWild flight search proof of concept with watchlist scans, stored results and alerts. Review trip/card layout, schema (GoWild-specific availability and charges), cache/reused-browser tradeoffs, route/date query model, and watchlist deduplication. **Reported browser automation that satisfies PerimeterX is not an approved collection method for FareWander. Do not implement evasion or use private booking endpoints without written authorization.**
2. **ericchansen/flights** — https://github.com/ericchansen/flights. Python SDK and export/map-oriented workflow for ordinary Frontier cash and miles pricing. Review provider adapter shapes, route discovery, fare observations, calendar representation, award/paid return matching, and cost modeling. Its own extraction/access method is unofficial; do not reuse that method without permission.
3. **sallywhite-git/FrontierWildWatch** — https://github.com/sallywhite-git/FrontierWildWatch. Multi-route scanning, configuration, state handling and alerting design. The project claims a signed mobile-client approach to evade protections; **do not reproduce, test, deploy, or operationalize signing, anti-bot circumvention, private tokens or impersonation.** Inspect only permitted high-level architecture and feature concepts.
4. **fly-metothemoon/GWsearch** — https://github.com/fly-metothemoon/GWsearch. Historical community scanner; read issues https://github.com/fly-metothemoon/GWsearch/issues/8 and https://github.com/fly-metothemoon/GWsearch/issues/9. Learn how brittle undocumented URLs become, how access failures appear, and how to provide honest provider-health errors and graceful degradation.
5. **The 1491 Club** — https://www.the1491club.com/ and **How To GoWild** — https://www.howtogowild.com/. Public services/UX references, not documented public APIs or authorization to copy services. Look at how they convey availability, dates, airports, alerts and subscription tradeoffs. Do not claim their exact capabilities without verification.

## Required comparison output
Before implementing the next scanning round, maintain a concise comparison table here or in DATA_SOURCES.md: project, last verified date, feature inspiration, GoWild vs regular coverage claimed, upstream data method, known failure/breakage, license status, rights/permission status, useful schemas/ideas, and FareWander design decision. Cite source URLs and clearly distinguish README claims from experimentally verified outcomes. Never silently reuse someone else's branding or code.

## Original FareWander scope from planning conversation
The user purchased GoWild passes for two people and wants to find actual *usable trips* from DFW and optionally other nearby/alternate airports. LAS, DTW, SRQ/TPA and NYC are priority wishlist examples; user choices are not limited to those. Desired features include:
- Configurable eligible scans (default 12 hours, at most daily unless the owner changes it and provider terms allow); prioritize active dreams and user-selected routes. Departures and returns are cross-matched, including paid return fallback, mixed pricing, one-way and same-day adventures, open-ended stays and an unlimited maximum duration option.
- Multiple departure/arrival airports, favorites, dream trips/wishlists with stay durations/budgets and proactive deduplicated Discord/email/web alerts.
- Support two-passenger availability with separate entitlement and whole-party charges. Return options are important: a cheap outbound ticket alone isn't a viable trip.
- Useful practical filters: departures/arrivals, connections, trip duration, budget, pass vs paid vs award fares, blackout/peak days, early fees and baggage assumptions.
- Reverse searches, booking-window-local timing, historical trend data, freshness timestamps, alternative airport suggestions, and return-risk explanation based on evidence rather than fabricated probabilities.
- A transparent savings dashboard and per-user configuration eventually. Public open-source, multi-user, carefully limited data gathering with no automatic reservation or purchase.

**Most important constraint:** The existence of public unofficial implementations does not override Frontier's terms or grant us permission. The app must continue to work honestly in fixture mode and with authorized regular-fare providers while GoWild access is unresolved.

## Verified reference comparison · 2026-12-27

Dates below are the latest default-branch commit dates returned by GitHub at review time.
Feature claims come from public documentation or visible product screens. We
did not execute the projects, query Frontier through them or verify inventory.
An open source license covers code, and no reviewed reference establishes data access rights for FareWander.

| Reference and evidence | Features and data model | Reported method or limitation | FareWander decision |
|---|---|---|---|
| [nathan815/gowild-search PR #1](https://github.com/nathan815/gowild-search/pull/1), [design and SQLite schema](https://github.com/nathan815/gowild-search/blob/93c5dff2/docs/design.md). 2026-06-21, `93c5dff2`. No repository license identified. | GoWild search by route and day, cards with stops and segment times, watchlist price ceilings, stored flight matches and scan records, new-match email. Tables separate watchlists, match data (including taxes/fees), and scan logs. Itinerary identity includes all legs. | Documents browser-based access, reused browser state and a dedicated Playwright image. The PR records a payload parsing defect and first-leg dedup collision. No authorized integration verified. | Keep whole-itinerary identifiers and explicit fare components, store alert outcomes independently. Build reusable search constraints and keep headless browsers out of production. |
| [ericchansen/flights](https://github.com/ericchansen/flights), [normalized model definitions](https://github.com/ericchansen/flights/blob/090f4247/src/flights/core/models.py). 2026-07-08, `090f4247`, MIT. | Ordinary cash and miles discovery, maps, calendar and CSV/SQLite. Provider-scoped Airport, DayFare and Flight models. Low-fare rows record currency, miles cash fees and observation times; route validity, nonstop coverage and crawl progress are separate records. | Unofficial HTTP extraction. A market sampled as having nonstop service does not prove a particular cheap calendar fare is nonstop. Some market validity and nonstop fields may remain unknown. No authorized access verified. | Keep schedule/market facts separate from exact quotes. For future authorized award returns, preserve points and cash fees as separate units. Prefer scoped queries over network-wide scans. |
| [FrontierWildWatch](https://github.com/sallywhite-git/FrontierWildWatch), [engine data models](https://github.com/sallywhite-git/FrontierWildWatch/blob/9da35ac9/src/engine/models.py). 2026-03-14, `9da35ac9`, MIT. | Multi-route GoWild scanning, configurable query plans, saved state and alerts. QuerySpec, Flight, status, diagnostics, per-query outcome and run summary separate results from execution. | README claims access via a signed private mobile client. Operational claims and current availability are unverified. That access method is excluded. | Model failed, skipped and empty scans distinctly. Reuse identical fixture searches within each worker run and bound work by active wishes. |
| [GWsearch](https://github.com/fly-metothemoon/GWsearch), [issue #8](https://github.com/fly-metothemoon/GWsearch/issues/8), [issue #9](https://github.com/fly-metothemoon/GWsearch/issues/9). 2023-10-30, `db80edae`. No repository license identified. | Historical GoWild destination exploration with a next-day return marker. Route/date and explicit return presence are useful planning concepts. | Undocumented booking interfaces. Issue #8 reports an interface change requiring rework. Issue #9 shows HTTP 403 followed by a zero-destinations summary. No permitted access verified. | Preserve the distinction between feed failure and genuine empty results. Show whether the trip has a fixture return under the current constraints. |
| [The 1491 Club](https://the1491club.com/), [public search UI](https://www.the1491club.com/search). Commercial service, no public code license, data model or integration rights verified. | Public UI lists inbound/outbound, anywhere, airport selection, calendar, grid, history and tracking. The site markets day trips and distinguishes free schedule search from paid availability and pricing. | Internal collection method and inventory correctness are unverified; personal-use and fair-use limits appear on the public site. Marketing uptime and access claims were not tested. | Add bounded inbound and anywhere discovery and regional airport sets. A future calendar must distinguish schedules from quotes and show observation dates. |
| [How To GoWild](https://www.howtogowild.com/). Independent public guide, no public code license or integration rights verified. | Booking timeline, calendar, availability/pricing guides, award calculator, disruption guidance and scheduled departures. The interface separates beginner education from tools. No public normalized fare schema found. | Public descriptions distinguish schedules and estimated boarding timing. Data access, subscription limits and live inventory coverage were not independently verified. | Explain window timing, optional charges, missing returns and fallback choices in context. Do not infer availability from a calendar or schedule. |

Round 2 delivers reverse inbound discovery, regional airport presets (Sarasota/Tampa
and New York), separate outbound and return date bounds, explicit paid-return
comparison and editable, reusable wishes. An unlimited stay setting removes
the duration filter while searching only the user-selected bounded horizon.
Next gaps include repeated-observation history, destination/calendar summaries,
showing alternative return airports with ground-transfer requirements, authorized
award and regular fares, booking-window and disruption context, and external
notification delivery. The evidence needed for real fares remains in
[DATA_SOURCES.md](DATA_SOURCES.md).

## Source-code review · 2026-12-28

The requested repositories were cloned temporarily and inspected at their
default-branch commits, including source, dependency manifests, recent history,
licenses, open issues and pull requests. `gowild-search` PR #1 was fetched as
`origin/pr-1`. No project was run against Frontier and no airline endpoint was
queried. GitHub source links below identify the reviewed code areas.

| Project | What the implementation actually does | Reuse and FareWander decision |
|---|---|---|
| [gowild-search](https://github.com/nathan815/gowild-search) | `lib/frontier-api.ts` launches Chromium with Playwright, loads a Frontier booking page, reads embedded `window.FlightData`, then classifies a GoWild fare when the payload has the fare enabled flag, positive fare and fare key. `app/api/search/route.ts` accepts one origin, destination and date. The package also includes SQLite, cron, email and push dependencies. PR #1 only changes Fly deployment files and lockfile, not search behavior. | No license was found in the checked tree, so code reuse is not permitted by default. Its scrape path is explicitly outside FareWander's allowed methods. Keep the full-leg identity / match-storage concepts already reflected in FareWander; do not add browser automation. |
| [flights](https://github.com/ericchansen/flights) | `src/flights/providers/frontier/client.py` obtains a public-facing APIM key from Frontier's environment endpoint, mints an anonymous session token through a GraphQL operation, and queries an undocumented low-fare endpoint. Its MIT-licensed core normalizes Airport, DayFare and Flight with cash tiers, miles, fees, stops and provider-specific extras. The SQLite crawler resumes route/date windows and caches invalid markets; the map is an offline snapshot. | The data-access client is unofficial and is not reused. The normalized distinctions (fare vs mileage cash, exact flight vs market-level nonstop, observation timestamp) already exist or are separated in FareWander; no duplicate model or crawler is needed. |
| [FrontierWildWatch](https://github.com/sallywhite-git/FrontierWildWatch) | `src/frontier_client.py` implements its documented signed mobile path. The scanner's `QueryOutcome` and `QueryDiagnostics` distinguish blocked, network, parse and schema-change outcomes; the state store bounds run history and tracks cooldowns/seen keys. Its notifier is Telegram. | MIT license does not authorize the documented anti-bot evasion. Do not import its client/signing logic. Its bounded, typed failure reporting is useful: FareWander now records a safe last failure code in provider health without returning upstream details. |
| [GWsearch](https://github.com/fly-metothemoon/GWsearch) | `gowild_scraper.py` loops through a hardcoded destination list, requests the schedule and booking pages, optionally reads browser cookies, and marks next-day return presence. The README's examples expose how a failed request could be rendered as zero destinations. | No license was found in the checked tree. Do not reuse its code or cookie access. FareWander already keeps provider failure separate from empty quote results and supports return matching. |

Review of [GWsearch issue #8](https://github.com/fly-metothemoon/GWsearch/issues/8)
and [issue #9](https://github.com/fly-metothemoon/GWsearch/issues/9) confirms
reported page changes and HTTP 403 errors in 2024. The reports are historical,
not a current live test. They reinforce that an access block must never be
shown as a zero-result search. `gowild-search` had its single open PR (#1),
which contains the deployment follow-up; no standalone issues were listed.
`flights` had no standalone issues; its closed PRs include the multi-provider
SDK, map and trip-planner work, plus open dependency-update PRs. `FrontierWildWatch`
had no listed issues or PRs. `GWsearch` also has open reports #6, #8 and #9
alongside the 403 report #2 and missing-airport report #1; open PR #7 proposes
packaging metadata. These are repository state observations from this review,
not a claim that the upstream projects are actively maintained or operational.

The public [1491 Club](https://www.the1491club.com/) site did not expose
machine-readable content to this review tool; no claims about its live backend
or data access were verified. The accessible [How To GoWild](https://www.howtogowild.com/)
page presents airport personalization, a booking-window calendar, route and
departure views, return/award calculators and explanatory fare-window context.
Its own explanatory text says schedules and estimated positions do not establish
GoWild inventory, and its booking window is tied to departure-local calendar
dates. We use these as UX ideas only. Its statements about Frontier's current
terms are not independently verified here.

### Integration boundary

No compatible, licensed and authorized GoWild inventory client was found among
these references. The Frontier integrations depend on undocumented interfaces,
browser state or a mobile signing path; FareWander must not operationalize
them. No ordinary-fare or award source in these repositories offers a verified
authorized method that can be imported into production without supplier
approval and credentials. The operator-configured provider records therefore
remain disabled and cannot be represented as connected. The actionable next
step for real fares is an owner-approved supplier agreement/API credential and
its supported documented API, followed by a dedicated adapter and contract
tests. Paid API calls have not been enabled.
