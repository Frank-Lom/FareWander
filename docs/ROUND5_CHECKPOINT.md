# Round 5 checkpoint

Updated: 2026-12-28

- Starting from pushed main `4d9d9ec9e47a679f3fdfc48200f80c46b98bad5f`; no checkout changes before this round.
- Cloned the requested four public repositories (including `gowild-search` PR #1) into `/tmp/farewander-refstudy.gEW4XZ`; source inspection only. These clones are temporary and will be deleted after review.
- Source finding: the Frontier integrations use browser extraction, undocumented website endpoints, or a signed private mobile flow. No provider is being operationalized; no airline endpoints were contacted. Neither airline access permission nor owner-approved provider credentials were supplied.
- `flights` (MIT) has useful normalized paid/miles/airport/route models, but its Frontier client uses unofficial endpoint/token retrieval. Existing FareWander types already separate source, fare mode, fees, and observation time; no copy is needed. `gowild-search` and GWsearch have no identified license; FrontierWildWatch is MIT but documents anti-bot evasion and is excluded.
- Implemented: provider adapters can raise one of a bounded set of failure codes (`access_blocked`, authentication, rate limit, network, timeout, parse, schema, upstream). Admin/provider health records only the code and timestamp, never exception text, response bodies or credentials. Successful calls clear the previous failure code. This adds no network access and leaves fixtures/live separation intact.
- Tests: full API `ruff check .` passed; full `pytest -q` passed: 45 passed, 1 skipped (Starlette/httpx deprecation warning only). Changed provider test includes a typed access-block case and confirms sensitive exception details do not appear in health output.
- Source findings are in `docs/REFERENCE_PROJECTS.md`; no integration was copied because every referenced Frontier data path is undocumented, uses browser/session access, or claims anti-bot evasion, and some repos lack a code license. Schedule views from the websites are not availability evidence. Paid/award integrations remain blocked on a supplier-supported API plus owner authorization/credentials.
- Remaining work: remove research clones, commit and push, wait for CI, deploy the API image only, verify API health, remeasure resources and finalize this checkpoint. Do not alter TLS/firewall/DNS.
