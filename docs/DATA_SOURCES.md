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
