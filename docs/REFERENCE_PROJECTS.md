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
- Configurable approximately 30-minute eligible scans (only if provider permits); departures and returns cross-matched, including paid return fallback, mixed pricing, one-way and same-day adventures, open-ended stays and an unlimited maximum duration option.
- Multiple departure/arrival airports, favorites, dream trips/wishlists with stay durations/budgets and proactive deduplicated Discord/email/web alerts.
- Support two-passenger availability with separate entitlement and whole-party charges. Return options are important: a cheap outbound ticket alone isn't a viable trip.
- Useful practical filters: departures/arrivals, connections, trip duration, budget, pass vs paid vs award fares, blackout/peak days, early fees and baggage assumptions.
- Reverse searches, booking-window-local timing, historical trend data, freshness timestamps, alternative airport suggestions, and return-risk explanation based on evidence rather than fabricated probabilities.
- A transparent savings dashboard and per-user configuration eventually. Public open-source, multi-user, carefully limited data gathering with no automatic reservation or purchase.

**Most important constraint:** The existence of public unofficial implementations does not override Frontier's terms or grant us permission. The app must continue to work honestly in fixture mode and with authorized regular-fare providers while GoWild access is unresolved.
