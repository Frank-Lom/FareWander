# Round 3 resume checkpoint

Last updated: 2026-12-28

- Repository: `/srv/farewander`, branch `main`, base `15a670b406a1db80491e2b3fbf3523c9b582f9de`.
- Prior CI run `52058445579`: API passed; web and Compose failed on the same TypeScript issue (`History.observations[].party` was used but omitted from the client type). Fixed in the working tree. Also passed `FARE_HISTORY_DAYS` through to the worker.
- Round 3 implementation already present on base: provider pool with fixture/live separation and cache/budget/backoff, full-match calendar, observation history, encrypted opt-in Discord queue; see `docs/DATA_SOURCES.md`, `docs/DEVELOPMENT.md` and `docs/PRODUCTION.md`.
- API test rerun: 40 passed, 1 skipped. Web dependencies are absent locally; GitHub CI is the authoritative web/Compose build check.
- Next: commit and push the fix; wait for all CI jobs. Then inspect production status/resources, build/deploy only if CI passes, verify health, clean this checkpoint after writing `docs/ROUND3_REPORT.md`.
- No live fare provider is approved/configured. Do not enable Discord egress or send actual notifications. Production fixture data must stay conspicuously labeled.
