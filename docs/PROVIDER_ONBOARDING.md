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

## Implemented onboarding workflow

The admin console accepts candidate metadata and a credential into an encrypted field; the API never returns credential contents. The provider type constrains capability declarations. Saved records are disabled, and `enabled=true` is rejected because the corresponding live adapters and supplier approvals are absent. Configuration validation is local and does not call a supplier. OAG schedule capability is deliberately separate from paid/pass fare capabilities.

Official references reviewed: [OAG Developer Portal](https://developers.oag.com/), [OAG schedules endpoint](https://developers.oag.com/apis/schedules), [FlightAware AeroAPI](https://www.flightaware.com/commercial/aeroapi/), [Duffel Frontier content](https://duffel.com/flights/airlines/frontier-airlines), [Amadeus Self-Service FAQ](https://admin.developers.amadeus.com/self-service/apis-docs/guides/developer-guides/faq/), and [Round 3 data-source decision record](DATA_SOURCES.md).
