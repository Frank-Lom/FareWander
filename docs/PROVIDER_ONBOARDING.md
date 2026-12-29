# Provider onboarding checklist

Updated 2026-12-28. No subscriptions, provider contacts or paid calls were made.

## Before any credential is entered

1. Record the supplier, product, API owner, account/legal entity and named FareWander data owner.
2. Obtain written approval for unattended search, consumer redisplay, caching, historical retention, notifications, official links, passenger counts and any onward sharing. A code license or personal account is not data permission.
3. Record a contract/approval reference, commercial price, free-tier quota, rate limit, overage behavior, currencies, environments and an owner-approved monthly spend ceiling.
4. Classify the product separately as published schedules, operational status, ordinary paid offers, award inventory, or GoWild/pass-specific availability. Do not promote one capability into another.
5. Obtain a redacted, authorized two-person response sample. Confirm actual per-party inventory, taxes and mandatory charges, optional unknowns, currency, expiration, itinerary/segment IDs, fare conditions and official booking URL. Verify one seat versus two seats.
6. Map the response through the typed provider contract and contract tests. Fail closed on malformed provenance, unrecognized currency/fare type, stale expiry or incomplete quotes.
7. Keep the config disabled until owner approval is recorded, test/staging checks pass and an operator explicitly enables the adapter and egress.
8. Put API keys and private keys in root-managed files outside Git, readable only by the container's dedicated application group. Store provider credentials encrypted with the mounted FareWander data key. Never accept personal airline sessions or bypass access controls.
9. Set shared per-source budgets, concurrency, timeout, retry-after behavior, cache TTL and retention from the contract. Document a disable and credential-rotation procedure.

## Current candidate distinctions

| Candidate | Capability boundary | Access/cost signal | Approval and next step |
|---|---|---|---|
| Frontier direct distribution | Best candidate to ask about Frontier paid and GoWild-specific shopping; no public GoWild inventory API verified | Commercial costs and quotas not public | Written API/product agreement must explicitly cover GoWild entitlement, automated discovery, two-traveler availability, redisplay, caching, alerts and retention. No credentials supplied. |
| Duffel / Travelport | Ordinary Frontier paid offers; no GoWild or award evidence | Onboarding and contracted commercial/search economics; Round 3 documents rate and terms | Get written permission for search-only discovery, deeplinks, cache/history and price ceiling. Validate passenger pricing. |
| OAG Schedules API | Materially different: global published schedules/connections and optional aircraft/cabin capacity reference. **Not fare inventory or GoWild eligibility.** | Official developer portal advertises free access without a credit card; API-specific quotas vary. Production commercial terms/pricing require supplier confirmation. API key required in `Subscription-Key`. | Could power route/date exploration and schedule context only. Confirm trial/production quotas, redisplay, caching and attribution rights before adding even a free key. Never show as availability. |
| FlightAware AeroAPI | Flight identity/status and tracking, not ticket fares or remaining sellable inventory | Usage-based; public materials advertise pricing from $0.002/query for some products/endpoints; exact endpoint billing varies | Optional operational status only. Obtain product-specific license and call estimate. No fare/GoWild capability. |
| Amadeus Self-Service | Paid fares for supported markets/carriers; documented dataset limitations include low-cost carrier/special-fare gaps | Registration and API quotas; production access/fees are plan-specific | Not a dependable Frontier GoWild or paid-return source without proving exact coverage. |
| Award vendors | No materially different, permission-clear source for Frontier GoWild was identified in existing research | No price/contract claim made | Keep award capability unavailable until a licensed source documents program, passenger inventory, points/cash/fees, access rights and redisplay terms. |

## Implemented integration and access gate

Production currently selects the lightweight `frontier_http` adapter (`FARE_PROVIDER=frontier_http`). It makes bounded GET requests with the standard-library HTTP client and maps returned GoWild, Standard, Discount Den and miles fare fields into the existing quote model. The former pinned `ericchansen/flights` SDK integration was removed as redundant: the live provider architecture and response normalization use this adapter, and keeping both would add a second transport and dependency surface. The provider is unofficial and not endorsed by Frontier. The adapter does not use a Frontier account, session cookies or supplied credentials. It does not attempt a fallback or evasion after an access denial. A returned GoWild fare is marked observed for the requested party; remaining seats are shown as unknown when the source omits a count. Cash prices are preserved per person, and any tier, miles or fees not present in the response remain absent. Award fields appear only when actually returned.

Observed quotes feed the existing trip matcher, calendar, history and opted-in wish notification pipeline. Search scopes share cached results, have Redis request-budget coordination, and cap provider operations per search. The worker's default interval remains 12 hours and only scans opted-in saved wishes; active requests and wish scans reuse the shared cache. Blank-destination route discovery remains bounded and rotating. Failures and partial scans are not evidence of empty inventory, and no result is bookable.


The provider is optional and selected explicitly with `FARE_PROVIDER=fixture` or `FARE_PROVIDER=frontier_http`. Provider controls include `FRONTIER_HTTP_MAX_OPERATIONS_PER_SEARCH` (default 6, maximum 30), `FRONTIER_HTTP_REQUESTS_PER_MINUTE` (default 12) and `FRONTIER_HTTP_CACHE_TTL_SECONDS` (default 1800). The adapter performs no automatic retries. HTTP 401, 403/406, 429, 5xx, network and parse failures are surfaced as provider failures; explicit access denial is terminal for that search. Live observations have been retrieved in prior acceptance checks; offline tests use sanitized response shapes and mocked transport for regression coverage. Production scheduled scanning is bounded and does not imply official supplier approval.

The authenticated `/api/account/fare-observations` endpoint and Dream Trips page accept SDK-shaped `DayFare`/`Flight` quote JSON obtained by the user. Records preserve fare tier, prices, mileage/fees, party basis, flight identity, observation time and claimed source; they are private, deduplicated, tagged `user_submitted`, and always `provider_verified=false`, `inventory_confirmed=false`, `bookable=false`. These records are not merged into provider inventory or shared search results.

Official references reviewed: [OAG Developer Portal](https://developers.oag.com/), [OAG schedules endpoint](https://developers.oag.com/apis/schedules), [FlightAware AeroAPI](https://www.flightaware.com/commercial/aeroapi/), [Duffel Frontier content](https://duffel.com/flights/airlines/frontier-airlines), [Amadeus Self-Service FAQ](https://admin.developers.amadeus.com/self-service/apis-docs/guides/developer-guides/faq/), and [Round 3 data-source decision record](DATA_SOURCES.md).
