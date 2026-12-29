# Round 7 — production usability

## Findings and changes

- Production was audited against the configured `frontier_http` provider. Its live search responses carry `demo: false`, source provenance, observation times, expiry/coverage, and `bookable: false`. The result path does not fall back to fixtures. A partial provider response remains labeled partial; a provider failure is not shown as zero inventory.
- DFW is now the default home origin for every account. Users can privately save nearby origins and preferred destinations; the starter owner destinations are offered only as an explicit account action. Existing database users and wishes are not rewritten.
- Search defaults now cover tomorrow through three days out, two travelers, mixed fare modes, and a 0–48 hour stay to support spontaneous and short trips. Round-trip return alternatives continue to use the existing matcher and cached provider observations.
- The result cards distinguish GoWild, Standard, Discount Den and award tiers, per-person and party prices, unknown GoWild seat counts, provider freshness/partial coverage, and Frontier recheck links. These are observations; the app does not claim final eligibility or booking.
- The Discord UI exposes webhook setup, a test notification, per-wish opt-in and cooldown. Threshold, quiet-hours, deduplication and delivery state remain in the existing worker. External delivery remains off unless the operator configures it; production configuration was not changed to enable delivery.
- Removed the unused pinned `ericchansen/flights` SDK and its duplicate adapter/tests/configuration. The HTTP provider remains the single live Frontier implementation.
- Added an account-preferences migration and corrected stale provider onboarding and README text.

## Validation and deployment

- API: 72 passed, 1 skipped. Ruff: clean. `git diff --check`: clean.
- Frontend and Compose CI are still required before production rollout. No live provider request was repeated for this round.
- Production currently remains on its existing deployed configuration until CI passes. The account-preferences migration must run with the next API rollout; TLS, DNS, firewall and ingress do not need changes.
- No production account exists yet, so no owner preferences or destination wishes were written. New accounts start with DFW and can explicitly save nearby airports and starter destinations.
