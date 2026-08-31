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
**Phases 1 and 2 are complete.** The pipeline runs end to end: free text → preferences →
candidate filtering → day clustering → time-window scheduling → map and timed itinerary
cards. Single city (Tokyo), from a local POI dataset.

Phase 2 delivered three things: a real travel-time matrix (`optimization/travel.py`), a
walk-or-transit mode choice (`optimization/distance.py`), and time-window scheduling
(`optimization/schedule.py`).

### What is real
- **Travel times.** Mapbox Matrix API, walking profile, when `MAPBOX_TOKEN` is set. Day
  matrices are fetched concurrently and cached.
- **Scheduling.** Days are solved as a TSP with time windows. Opening hours and the
  traveller's day window are **hard constraints**; every stop carries an arrival and
  departure time. A stop that cannot be fitted is dropped and reported with a reason
  rather than failing the day or vanishing silently.
- **Idle time is costed.** A soft penalty on how much of the day gets consumed, so the
  solver will not buy a stop with hours of dead waiting unless the request actually asked
  for it. Soft by design — it changes which feasible schedule wins, never feasibility.
- **The map.** Verified against a real token: basemap, a coloured route line and numbered
  markers per day, sidebar-to-marker hover. Token in `frontend/.env.local` (gitignored).

### What is still approximated or mocked
- **The NLU layer is a rule-based mock** (`nlu/mock_parser.py`) — the one piece of the
  original architecture not yet real. It must keep running with **zero API keys
  configured**. Swapping in a Claude call means returning the same `Preferences` shape;
  nothing downstream should need to change.
- **Transit is a heuristic, not routing.** Mapbox has no transit profile, so legs where
  transit would beat walking are re-costed from distance at an assumed speed plus a
  station overhead. No timetables, stations or transfers. Real transit data is Phase 4.
- **Travel times fall back** to a calibrated straight-line estimate with no token, on any
  API failure, and above the API's coordinate limit. The response reports which was used,
  and a single estimated day downgrades the whole itinerary's reported precision.
- **Everything runs without any token**: the itinerary is solved server-side either way,
  and the map area explains how to add one.

## Project structure
```
backend/app/
  api/          routes.py (thin HTTP adapter), schemas.py (wire contract)
  models/       poi.py, preferences.py, hours.py
  nlu/          mock_parser.py
  candidates/   filter.py — hard constraints + match scoring
  optimization/ distance.py, travel.py, clustering.py, tsp.py, schedule.py, pipeline.py
backend/scripts/  run_clustering.py, run_tsp.py, run_schedule.py — standalone runners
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
python scripts/run_schedule.py --district Shinjuku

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
- Key algorithms (clustering, TSP, scheduling) must have standalone runnable test
  scripts that can be fed data and verified in isolation.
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
- Scope is single-city + local dataset, now through Phase 2 (real travel times and
  time-window scheduling). Do not implement later-phase features early.

## Decisions that are easy to break by accident
These look like bugs or oversights and are not. Changing any of them is a real decision,
not a cleanup.

- **`distance.py` is the geometry seam, `travel.py` the I/O one.** Every travel cost goes
  through them. `travel.py` is the only module allowed to do network I/O; it returns a
  plain matrix so `clustering` and `tsp` stay pure. Never re-implement distance maths
  elsewhere.
- **`order_route` minimises whatever matrix it is given** — kilometres when no matrix is
  passed. Its returned total is in the matrix's own units; use `travel.path_totals` to get
  km and minutes for a solved order. The pipeline no longer calls it: `schedule.py`
  supersedes it now that every day is solved against the clock. It is kept as the
  time-free ordering solver and is still directly tested.
- **A day can legitimately drop stops.** Time windows make some stops unschedulable, so
  `schedule_day` returns them in `dropped` and the API reports them in `skipped` with a
  reason. Never silently omit them — the traveller asked for those places. Windows that
  cannot fit under any ordering are filtered *before* the model is built, because an
  impossible range makes the whole solve infeasible instead of costing one stop.
- **Drop penalties scale with match score**, so the worst match goes first and must-visit
  POIs are effectively undroppable. A must-visit that genuinely cannot fit is still
  skipped — with an explanation.
- **Idle time is charged from the start of the traveller's day, not from the first
  stop.** A soft upper bound on the route's end cumul does this. Penalising only the
  span between stops looks equivalent and is not: the solver then erases a midday gap
  by starting hours late, which is the same dead time moved to the morning.
- **Arc cost is travel only; time spent at a stop is deliberately out of the
  objective.** It still drives the schedule through the Time dimension. Charging for it
  would make a 90-minute museum look more expensive than a 20-minute landmark and get
  it dropped for being worth visiting.
- **The drop penalty and the idle penalty share one currency (minutes)** and are only
  meaningful relative to each other. `DROP_PENALTY_BASE` reads as: a stop is worth
  about this much dead time before dropping it is the better trade. Raising one
  without the other silently changes whether late-opening venues survive.
- **Keyword tables match longest phrase first.** "nightlife and bars, early nights"
  contains both an interest word and an explicit day-end statement; list order would
  otherwise decide which wins.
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
`IDLE_PENALTY_WEIGHT = 1`, `DROP_PENALTY_BASE = 200`, `DROP_PENALTY_PER_SCORE = 300`
and `_SOLVER_TIME_LIMIT_MS = 60` (schedule.py), the default day window in
`preferences.py`,
`MAX_REDISTRIBUTION_KM = 4.0` (clustering.py), `STREET_DETOUR_FACTOR = 1.35` and
`_PROFILE_SPEED_KMH` (travel.py), `TRANSIT_SPEED_KMH = 20.0` and
`TRANSIT_OVERHEAD_MINUTES = 12.0` (distance.py — these two are the whole mode-choice
model, tune them together), and the pacing → stops-per-day table in `mock_parser.py`.

The solver budget and the detour factor are both load-bearing: guided local search always
spends its whole budget, so raising it slows every request; and the detour factor is what
keeps the offline estimate within ~15% of real walking times instead of 4x optimistic.

## Later phases (do NOT implement yet — recorded as direction only)
- ~~Phase 2: time-window constraints (VRPTW via OR-Tools), real travel-time matrix~~ (done)
- **Phase 3 — next up: drag-to-reorder + incremental re-optimization after locking a POI.**
  The seam for it exists: `schedule_day` already solves one day in isolation from a POI
  list, a travel matrix and preferences, so re-solving a single edited day is cheap.
- Phase 4: live POI APIs, multi-city, user-preference embedding recommendations, real
  transit data (replacing the mode-choice heuristic in `distance.py`)
