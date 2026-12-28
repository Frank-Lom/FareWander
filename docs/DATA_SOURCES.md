# Data source decision record

Research date: 2026-12-27. Public documentation review only; no airline sessions,
fare endpoint probes, account credentials, API purchases or supplier contacts.
No authorized live GoWild feed has been verified. Only fixtures are enabled.

## Evidence and distinctions

[Frontier terms of use](https://www.flyfrontier.com/legal/terms-of-use/)
expressly prohibit automated collection from their sites and web applications.
Consequently web/mobile scraping is not an authorized provider for this project.
[GoWild terms, section 14](https://www.flyfrontier.com/frontiermiles/terms-and-conditions/)
describe restricted inventory, per-holder entitlement, taxes and additional charges,
and standard domestic/international booking windows. A schedule, ordinary fare,
seat map or aircraft capacity does not prove GoWild inventory. Two passengers
need their own valid passes and a quote verified for the whole party; a
one-person observation cannot be multiplied into a claim of two available seats.

[GoWild product page](https://www.flyfrontier.com/deals/gowild-pass/) describes
standard booking opening the day before domestic departure and ten days before
international departure, possible early booking and separate peak-day charges.
These are calendar rules, not a rolling 24-hour rule. Our timezone-aware helper
is illustrative only: no midnight cutoff, exception or entitlement is inferred
as live availability. [Optional services](https://www.flyfrontier.com/optional-services)
and [cost FAQ](https://faq.flyfrontier.com/help/what-does-the-gowild-pass-cost-and-what-will-i-pay-when-booking)
explain ancillary and early/peak charges. Unknown fees remain null. Observing
an eligible fare is not reserving or confirming a booking.

## Candidates

| Candidate | Evidence / scope | Authorization, limits, correctness | Round 1 decision |
|---|---|---|---|
| Frontier direct agreement | Official terms allow specified booking channels; no public GoWild API verified | Need written permission for automated discovery, redisplay, caching, alerting, party entitlement, quote fields, API authentication and contractual quota. Costs unknown. | Best GoWild path to investigate with Frontier; disabled pending agreement and payload validation. |
| [Duffel Frontier content](https://duffel.com/flights/airlines/frontier-airlines) | Advertises Frontier search through Travelport; ordinary published fares | No evidence of GoWild entitlement/inventory. [Agreement](https://duffel.com/services-agreement) requires onboarding and imposes search-to-order/fair-use conditions. [Rate-limit guidance](https://help.duffel.com/hc/en-gb/articles/10229200096786-What-is-the-API-rate-limit) currently says 10 searches/60 sec by default; contract/headers prevail. Requires approval for discovery-only searches, redirects, cache retention and redisplay. | Plausible authorized paid-return source after contract approval, not a verified GoWild provider. No integration or purchase. |
| [Amadeus Self-Service FAQ](https://admin.developers.amadeus.com/self-service/apis-docs/guides/developer-guides/faq/) | Published fares; excludes low-cost carriers and special rates in documented dataset | Does not establish Frontier or GoWild coverage. OAuth credentials, production terms, quotas and fees require review. | Unsuitable as initial GoWild dependency; possible other-carrier paid alternatives only after coverage validation. |
| [FlightAware AeroAPI](https://www.flightaware.com/commercial/data) | Flight tracking/schedules and scheduled aircraft seats | Capacity is not remaining sellable seats. No GoWild or airfare evidence. Commercial API keys and usage-based license; redistribution/cache rights need confirmation. | Optional schedule enrichment only; cannot supply fares. |
| Community GoWild search tools | Public repository descriptions may advertise access using private mobile clients or bot bypass | Open source code licensing cannot grant airline data rights; maintenance, tokens, auth and permission unresolved. | Rejected approaches involving bypass; no such code downloaded or executed. |
| FareWander deterministic fixtures | Original synthetic schedules and integer-cent prices | No airline access; zero upstream queries. Explicit demo provenance, fixed observation timestamp, party capacity is synthetic. MIT project license. | Enabled for development only. |

## Required evidence before activating live data

1. Owner obtains supplier's written rights covering automated use, caching,
   redistribution and notifications, plus costs, quota and retention limits.
2. Approved credentials delivered outside Git; never personal cookies/private tokens.
3. Redacted payloads demonstrate regular vs pass fare, entitlement, remaining party
   inventory, each segment's taxes/mandatory surcharges, ancillary unknowns,
   currency, quote expiration, booking-window and official booking URL.
4. Validate one- and two-passenger quotes (including one-seat-only inventory),
   domestic/international/DST boundaries, early/peak fees and missing returns.
5. Add contract tests, bounded retries honoring Retry-After, shared route/date/party/
   source cache, supplier-specific budget and failure isolation. Obtain review
   before making live availability claims. Do not infer availability from windows.

No legal opinion or claim of permission is made here. Documentation can change;
recheck source and contract at integration time. Commercial pricing was not
assumed or committed. Fixture observation time is distinct from retrieval time.

## Round 3 recheck · 2026-12-27

**GoWild priority: request authorized access directly from Frontier.** Its
[SEC filing](https://www.sec.gov/Archives/edgar/data/1670076/000167007626000020/fron-20251231.htm)
confirms commercial distribution via direct APIs and GDS. Its
[agency portal](https://www.flyfrontier.com/travel-agents/) names Travelport and
Amadeus and provides an agency contact path. Neither public source documents
a GoWild inventory API or grants search/display rights to FareWander. The
[GoWild FAQ](https://faq.flyfrontier.com/help/gowild-all-you-can-fly-pass-ff07350)
requires valid pass entitlement for each traveler when combining fare types
by direction. Ask distribution for a pass-specific two-adult shopping
interface, permitted unattended use, entitlement flow without sharing personal
credentials, availability completeness, price/mandatory charges, permitted
advertising and quotas. Commercial costs are unknown. No agreement was made.

**Paid-fare priority: Duffel/Travelport, subject to written terms.**
[Duffel documents Frontier via Travelport](https://duffel.com/flights/airlines/frontier-airlines).
Its [pricing](https://duffel.com/pricing) and [agreement](https://duffel.com/services-agreement)
describe booking economics and excess-search terms. A discovery/alert product
that never creates Duffel orders needs explicit approval for its request
mix, display, deeplinks, cache/history retention and cost ceiling before
activation. Ask for a redacted two-adult offer with per-party taxes, expiry,
fare conditions and verified seats. Travelport or direct NDC are alternative
commercial negotiations. No GoWild or award coverage is inferred. Amadeus
Enterprise/GDS participation does not change the documented low-cost
limitations of [Self-Service](https://admin.developers.amadeus.com/self-service/apis-docs/guides/developer-guides/faq/).
FlightAware is still a potential schedule-only enrichment source.

| Reference revisited | Current viability and cost/authorization |
|---|---|
| [gowild-search PR #1](https://github.com/nathan815/gowild-search/pull/1) | Browser-based proof of concept with stored GoWild snapshots and alerts. No licensed feed or published usage price found. Browser upkeep and upstream interface changes make this unsuitable even aside from missing permission. No code executed. |
| [flights](https://github.com/ericchansen/flights) | Cash and miles models remain useful contract examples. The MIT code license gives no rights to upstream data. The public README describes unofficial extraction, no licensed shopping agreement or production tariff. |
| [FrontierWildWatch](https://github.com/sallywhite-git/FrontierWildWatch) | Useful scoped scan and alert lifecycle. Its claimed private-client access is excluded. No documented sanctioned credentials or costs. |
| [GWsearch issues](https://github.com/fly-metothemoon/GWsearch/issues/9) | Reported 403s and interface breakage make the historical scanner unsuitable. No licensed access found. |
| [The 1491 Club](https://the1491club.com/r/wild) | Public product material separates schedule discovery and paid availability. Its published First Class offer showed $9.95/month after an introductory charge, subject to change and fair use. Personal subscription does not establish automation, resale or redistribution rights. Ask for a commercial agreement and written chain-of-rights if exploring licensing. |
| [How To GoWild](https://www.howtogowild.com/) | Public education, timeline, pricing and availability tools remain useful UX evidence. No public authorized quote feed, resale license or partner API cost found. Keep as a guide reference. |

A viable next business step is written confirmation from Frontier and a
paid-fare vendor in parallel. Verify real redacted payloads and obtain
separate scopes for search, display, alerts and retention before enabling
either. No authenticated provider calls, purchases, tests against private
endpoints, or supplier outreach were performed in this round.

## Round 6 repository review · 2026-12-28

`TBURK0/Fare-scraper` at `c948ce1` is MIT licensed and lightweight (stdlib
HTTP plus optional `fast-flights`/Playwright). Its Frontier adapter makes
anonymous GETs to `booking.flyfrontier.com/Flight/InternalSelect`, parses the
embedded `FlightData`, and documents one successful CVG–FLL run on Dec 9.
The source maps standard fare and GoWild fields, but its normalized rows do
not retain Discount Den, award miles, taxes/fees, seat count or complete
segments; requests are hard-coded for one adult. The repository's MIT license
covers its code, not permission to automate Frontier's site. Frontier's
current [Terms of Use](https://www.flyfrontier.com/legal/terms-of-use) prohibit
automated collection from its websites and web applications. The adapter is
therefore not an authorized FareWander provider and must not be run or
integrated without Frontier's written exception or a separately supported
feed. Its example payloads are not a substitute for that permission.

The newer `IbrahimKhan12/flights-cli` is also MIT licensed. Its `f9` source
uses the same Frontier booking-page data and proxy exits, so it does not solve
the access issue; do not reuse that path. Its Kiwi MCP source can return paid
itineraries but no GoWild, Discount Den or award entitlement. Kiwi documents
the MCP for assistant search and booking links, not as a FareWander supplier
agreement; obtain supplier approval before running it as a production
multi-user provider. Its PointsYeah award source requires a key/subscription.

The other reviewed Frontier watchers use the same website data. Several lack
a reuse license; some disclose automated scans, browser/TLS impersonation,
block recovery or multi-runner/IP spreading. Do not copy those implementations
or treat their published snapshots as licensed inventory. In particular,
`rohanthomas1202/gowild-ios-widget` says in its README that its scan workflow
automates Frontier scraping contrary to Frontier's terms; its Dec 27
`deals.json` is a third-party snapshot, not a supported live feed, and is not
used by FareWander. The existing account-scoped user-submitted observation
path remains available and explicitly unverified; no provider-verified
GoWild data source has been established.

**Activation gate:** the owner must obtain written Frontier authorization
covering the exact automated endpoint/method, party-level GoWild inventory,
redisplay, shared caching, history, notifications and 12-hour monitoring, or
provide an authorized feed/credential package. Until then, keep the production
provider on fixtures and scheduled live scanning disabled. This review made
no Frontier or Kiwi search requests and made no subscription purchases.
