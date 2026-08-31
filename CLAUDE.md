# Project: Smart Travel Itinerary Planner

## Core philosophy
Separate LLM and symbolic-algorithm responsibilities: the LLM only parses natural
language into structured preferences; all itinerary optimization (clustering, routing,
constraints) is done by classical algorithms. Do NOT use the LLM to generate the
itinerary itself.

## Tech stack
- Frontend: React + Vite + Mapbox GL JS
- Backend: Python + FastAPI
- Optimization: Google OR-Tools, scikit-learn
- LLM: Anthropic Claude API (NLU only)

## Current state
Phase 1 is complete and runs end to end: free text → preferences → candidate filtering →
day clustering → per-day route ordering → map and itinerary cards.

Phase 2 is **half done**: real travel times are in (`app/optimization/travel.py`), routes
are solved on real walking minutes, and the response reports `travel_source`. Time-window
constraints (VRPTW) are **not started** — `opening_hours` is still a display-only string
that no algorithm reads.

Deliberately not real yet, by phase scope:
- The NLU layer is a **rule-based mock** (`app/nlu/mock_parser.py`). It must keep running
  with **zero API keys configured**. Replacing it with a real Claude call means returning
  the same `Preferences` shape — nothing downstream should need to change.
- Travel times come from the Mapbox Matrix API (walking) when `MAPBOX_TOKEN` is set, and
  fall back to a calibrated straight-line estimate otherwise. No transit — Mapbox has no
  transit profile, which matters for cross-city legs in Tokyo.
- The map is verified working with a real Mapbox token: basemap, one coloured route line
  and numbered markers per day, and sidebar-to-marker hover linking. The token lives in
  `frontend/.env.local` (gitignored). The app still runs without one — the map area then
  explains how to add it, since the itinerary is solved server-side either way.

## Project structure
```
backend/app/
  api/          routes.py (thin HTTP adapter), schemas.py (wire contract)
  models/       poi.py, preferences.py
  nlu/          mock_parser.py
  candidates/   filter.py — hard constraints + match scoring
  optimization/ distance.py, clustering.py, tsp.py, pipeline.py
backend/scripts/  run_clustering.py, run_tsp.py — standalone algorithm runners
backend/tests/
frontend/src/  components/, api/itineraryClient.ts, types/itinerary.ts
data/tokyo_pois.json  — 35 POIs across 8 districts
```

`pipeline.py` is the only module importing across the NLU, candidate, and optimization
layers. Keep it that way: it is what lets every other module be tested on its own.

## Commands
```bash
cd backend && source .venv/bin/activate

python -m pytest                                    # full suite
uvicorn app.main:app --reload                       # API on :8000
python scripts/run_clustering.py --days 5 --text "..."
python scripts/run_tsp.py --district Asakusa

cd frontend && npm run dev                          # UI on :5173
./node_modules/.bin/tsc --noEmit -p tsconfig.app.json   # typecheck
```

Backend runs on **Python 3.9** — `list[str]` is fine, but `X | None` unions are not; use
`Optional[X]` and `List[X]` from `typing`.

## Code conventions
- Keep each module single-responsibility; separate optimization logic from the API
  layer so it can be tested independently.
- Write optimization functions as pure functions (input: POI list + constraints,
  output: itinerary), with no dependence on global state.
- Key algorithms (clustering, TSP) must have standalone runnable test scripts that
  can be fed data and verified in isolation.
- Keep frontend components small and focused; separate map logic from itinerary-card logic.
- Small commit granularity — commit each working feature separately (see Version control).

## Version control
Work is committed and pushed as it happens, so the project's state is never lost and any
change can be reverted.

- Remote: `https://github.com/chengxuan316-png/smart-travel-itinerary-planner` (private,
  remote `origin`, default branch `main`).
- Commit each working, verified feature or module as its own commit — do not batch
  several modules into one commit, and do not leave verified work uncommitted.
- Push after committing. Never end a work session with unpushed commits.
- Write clean commit messages: a `type: summary` subject line (`feat:`, `fix:`, `chore:`,
  `docs:`, `data:`, `test:`, `refactor:`) under ~72 characters, plus a body explaining
  what changed and why when the reason isn't obvious from the subject.
- Commit only after the module is verified per the Development approach below — a commit
  should represent a state the project actually runs in.
- Never commit secrets, `.env` files, `backend/.venv/`, or `frontend/node_modules/`; the
  root `.gitignore` covers these, and only `.env.example` placeholders are tracked.

## Development approach
- Iterate in small steps: implement one module at a time, get it running and verified
  before continuing.
- Explain the purpose before adding any new dependency.
- Phase 1 is single-city + local dataset + basic optimization only. Do not implement
  later-phase features early.

## Decisions that are easy to break by accident
These look like bugs or oversights and are not. Changing any of them is a real decision,
not a cleanup.

- **`distance.py` is the geometry seam, `travel.py` the I/O one.** Every travel cost goes
  through them. `travel.py` is the only module allowed to do network I/O; it returns a
  plain matrix so `clustering` and `tsp` stay pure. Never re-implement distance maths
  elsewhere.
- **`order_route` minimises whatever matrix it is given** — travel minutes in production,
  kilometres when no matrix is passed. Its returned total is in the matrix's own units;
  use `travel.path_totals` to get km and minutes for a solved order.
- **Tests must not hit the network.** The autouse `offline_by_default` fixture in
  `conftest.py` clears the token; tests that exercise routing pass a token or a fake
  matrix explicitly. Without it, anyone with `MAPBOX_TOKEN` in `.env` silently makes the
  suite slow, flaky and billable.
- **If any one day falls back to estimates, the whole itinerary reports as estimated.**
  Mixed precision should not be presented as routed.
- **A day's route is an open path, not a closed tour.** `tsp.py` adds a zero-cost dummy
  node so OR-Tools' closed-tour model yields a path; dropping that would make every day
  loop back to its first stop.
- **GeoJSON coordinates are `[lng, lat]`** — the reverse of `POI.lat/lng` used everywhere
  else. Mapbox requires it. Do not "fix" it.
- **`days` is an explicit API field**, not only parsed from the text. It sets the cluster
  count, and the rule-based parser is too fragile to be its only source.
- **`cluster_by_day` takes an unused `preferences` argument.** It is a deliberate seam for
  later must-visit and day-balancing logic.
- **Must-visit POIs bypass budget and exclusion filters** and carry a large score bonus so
  they are never trimmed or displaced. An explicit request outranks an inferred constraint.

- **Long legs are costed as transit, not walking.** Routing returns walking times only, so
  `hybrid_leg_minutes` takes `min(walk, transit)` per leg. There is deliberately **no
  distance cut-off** — an earlier one made a 1.51 km hop cheaper than a 1.50 km walk, and
  the solver exploited it. The station overhead is what keeps transit unattractive on
  short legs, so the crossover emerges from the comparison and the cost stays continuous.
  Only the walking profile is re-costed; cycling and driving are explicit choices.

Tuned constants, calibrated against real output — change them on evidence, not taste:
`EXACT_SOLVE_MAX_POIS = 8` and `_SOLVER_TIME_LIMIT_MS = 60` (tsp.py),
`MAX_REDISTRIBUTION_KM = 4.0` (clustering.py), `STREET_DETOUR_FACTOR = 1.35` and
`_PROFILE_SPEED_KMH` (travel.py), `TRANSIT_SPEED_KMH = 20.0` and
`TRANSIT_OVERHEAD_MINUTES = 12.0` (distance.py — these two are the whole mode-choice
model, tune them together), and the pacing → stops-per-day table in `mock_parser.py`.

The solver budget and the detour factor are both load-bearing: guided local search always
spends its whole budget, so raising it slows every request; and the detour factor is what
keeps the offline estimate within ~15% of real walking times instead of 4x optimistic.

## Later phases (do NOT implement yet — recorded as direction only)
- Phase 2: ~~real travel-time matrix~~ (done) · time-window constraints (VRPTW via
  OR-Tools) — still to do
- Phase 3: drag-to-reorder + incremental re-optimization after locking a POI
- Phase 4: live POI APIs, multi-city, user-preference embedding recommendations
