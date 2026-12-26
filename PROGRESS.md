# Progress

Current phase: Phase 2 (Real pages, site search, account support)
Status: probe-driven improvements implemented; full pytest suite passes

## Done
- `/find` runs original and targeted searches concurrently, merges by URL, applies domain filters for court, filing, RFC/registry, and public-reference intents, and uses role-specific query topics.
- Ranking matches exact year/date/version periods and prioritizes usable page content over unusable pages.
- `/inspect` tries Tavily extract for pages with no slices and returns an official warning if extraction cannot provide content.
- Fixed nested table row duplication and retained table captions, headers, labels, and cell units. Table handling is structural for large HTML filing pages.
- Search cache TTL is seven days and cache hits are logged.
- Added `probe.ps1` for incremental live checks against port 8790, printing top results/trust, find duration, warnings, top slices, and a content excerpt.

## Test output
- `.\\.venv\\Scripts\\python.exe -m pytest -q` — `17 passed, 7 warnings in 16.71s`.
- Warnings: Starlette `httpx` TestClient deprecation and six selectolax/re compatibility deprecation notices from nested table tests.

## Open issues
- `probe.ps1` has not been run against a live server.
- Domain targeting is general heuristic matching; software project-specific official domains are not inferred automatically.

## Next step
- Review probe output from a human-run live check. Do not run practice or final mode.


## Latest ranking changes
- Added general page-level signals for release histories, first-hand measurement evidence, matching court party names, requested financial table rows, and role-specific vendor documentation.
- Role-based test-site reranking now receives the query plus role and the full passage, with model order used without keyword blending. Second-hop discovery now annotates and evaluates up to three named candidates against explicit birthplace clues.
- Added invented regression fixtures for each preference and for full-passage reranking.

## Latest test output
- `.\.venv\Scripts\python.exe -m pytest -q --tb=short` ? `91 passed, 2 warnings in 23.86s`.


## Latest cleaning and table fixes
- Fixed hidden-style detection so inherited colors and unrelated transparent backgrounds do not hide visible text. Color and off-screen rules cannot remove structural table or main containers. Cleaning logs removed-element details if a style cleanup would remove over 20% of visible words.
- Preserved table header cells, rowspans, linked/footnoted labels, and complete rows across table slices.
- Full suite: `.\.venv\Scripts\python.exe -m pytest -q --tb=short` ? `96 passed, 2 warnings in 24.18s`.
