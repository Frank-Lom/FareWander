# FareWander — Product and implementation specification

## Vision
A practical tool for spontaneous, affordable travel, built initially for people using Frontier GoWild Passes. A complete trip (including the way home) is the primary discovery unit, not an isolated discounted one-way flight. Open source, multi-user, modular and self-hostable.

## Personas
- Two adults planning spontaneous trips from a Dallas–Fort Worth area airport, usually packing personal items only.
- Flexible travelers willing to choose destinations based on available fares.
- Travelers needing short getaways, longer visits, or paid-return alternatives.
- Admin/developer validating feed health and cost of operation.

## Required capabilities
### Flight discovery
One-way, direct and connecting flights, outbound and return legs, regular-vs-pass fare, travel dates and departure-time bounds, baggage inclusion/charges if available, layover length and airport changes. Include per-leg and overall total, currency, retrieval timestamp, provider and explicit data confidence. Do not guess totals if fees are unknown.

### Trip matching
Generate practical round trips with adjustable minimum destination stay and a maximum or unlimited stay. Support same-day/overnight return options, travel party size (default 2), max total budget, max stops, arrival/departure preferences and sorting by total cost, stay duration and travel time. Allow missing pass-return inventory to surface paid-return candidates, labeled as mixed fare. Never misrepresent the expected availability of future return flights.

### Personalization
Multiple departure airports with favorites; favorites destinations; reusable wishlists with destination sets, preferred dates or flexible windows, duration and budget. Users can set several dream trips independently and receive alerts with links to official booking pages.

### Scanning
Default scheduled scans once every 12 hours (up to 24 hours is acceptable), configurable and constrained by provider permissions/rate limits. Prioritize opted-in dream trips and user-selected routes; never crawl the airline network. Cache identical requests across users. Maintain observations of published availability and price, not fabricated odds.

### Notifications
Start with Discord webhooks (user-provided secrets stored encrypted or otherwise secured), then email and web push. Opt-in only, with quiet hours, minimum change threshold and per-trip deduplication. Alerts must include origin/destination, travel dates, passenger count, outbound and return status, indicative total, fees known/unknown, observation time and source.

### Administration
Securely authenticated admin area with source/provider configuration, job health, last success/failure, scan budgets, user management, data retention and diagnostic logs.

## Data model suggestions
Airport, route/schedule, provider, flight leg, flight segment, fare quote, scan observation, trip candidate, user, saved search, wishlist, notification channel, alert event and admin audit log. Prefer normalized core entities and clear source/provenance fields.

## Data source reality
No official public GoWild availability API has been verified. Develop a fixture provider until approved access exists. Research integrations separately; do not treat regular available seats as pass availability. Provider adapter errors should not cascade to all search features.

## Initial MVP acceptance criteria
- Reproducible setup on a development workstation and Linux VPS.
- Web home, discovery/search, trip result, wishlists, and diagnostics views; mobile responsive.
- Demo data visually identified everywhere and impossible to confuse with bookable quotes.
- Working API with schema and health endpoints, fixture flights and price breakdowns.
- Same-day, multi-day and mixed-fare trip matching verified by tests.
- Party size and total-budget calculations are correct.
- No real passwords/tokens in source; secure .env handling and deployment docs.
- Automated checks run before merging.
- Existing VPS services and reverse proxy preserved.

## Out of scope for initial implementation
- Automatic reservations, payment collection, fare guarantee, or claims of legal permission to scrape.
- Probability ratings presented as facts.
- Mobile native apps, complicated distributed deployment or paid airline-data contracts before validation.

## Licensing and branding
Choose an OSI-approved permissive license (MIT or Apache-2.0) with the owner's preference if not already present. FareWander should have its own identity; reference Frontier or GoWild only descriptively and make non-affiliation clear.

## Full-scope research and pragmatic operations

Do not reduce FareWander to a generic flight fixture UI: user expects reverse-return discovery, same-day adventures, domestic/international window-aware searching, alternative airports, paid/award return fallback where authorized, flexible unlimited stays, two-passenger pricing, reusable dreams and deduplicated alerts, history and real-world trip risk explanations. See [REFERENCE_PROJECTS.md](REFERENCE_PROJECTS.md) for community design references and [RESOURCE_POLICY.md](RESOURCE_POLICY.md) for measured VPS budgets, bounded cleanup and backup distinctions. Implement incrementally without inventing current availability.
