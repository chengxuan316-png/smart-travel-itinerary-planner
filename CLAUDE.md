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
**Phases 1, 2 and 3 are complete.** The pipeline runs end to end: free text → preferences →
candidate filtering → day clustering → time-window scheduling → map and timed itinerary
cards. Tokyo from the curated local dataset; other cities from Google Places
(`places/`) when `GOOGLE_PLACES_API_KEY` is set.

Phase 2 delivered three things: a real travel-time matrix (`optimization/travel.py`), a
walk-or-transit mode choice (`optimization/distance.py`), and time-window scheduling
(`optimization/schedule.py`).

Phase 3 delivered drag-and-pin re-solving: the traveller drags a stop within a day, which
pins it, and the day is re-solved around the pins (`schedule.py` `DayArrangement`,
`pipeline.py`, `frontend/src/components/DayCard.tsx`).

**The NLU layer is now real too** (`nlu/claude_parser.py`), which closes the last gap in
the original architecture: every layer is what it was meant to be.

### What is real
- **The NLU parse.** `nlu/parser.py` is the entry point; it selects the Claude parser
  when `ANTHROPIC_API_KEY` is set and the mock otherwise, and the Claude parser falls back
  to the mock whenever its call fails. Claude reads one line of text
  and fills preference fields — it chooses no places, orders nothing, schedules nothing.
  `claude-haiku-4-5` at `temperature=0`: this is extraction, so sampling variety is pure
  downside. Newer models reject `temperature` with a 400; `request_parse` retries once
  without it and remembers the model, so switching `ANTHROPIC_MODEL` cannot silently
  turn every parse into a mock parse. `scripts/eval_parser.py` scores any model on
  `evals/parser_cases.json`; Haiku 4.5 scored 22/22 at ~2 s median. Structured outputs constrain the response to a schema, so prose and markdown
  fences are unrepresentable rather than merely discouraged — there is no JSON scraping
  anywhere.
  It infers a day window from genuine timing cues, direct or indirect: "not morning
  people" and "slow mornings" push the start to 11:00, "out till late" the end to 23:00.
  It infers nothing from company, budget, mood or interests — "with a toddler" says how
  busy a day should be, not when it starts, and leaves the window unset.
- **Travel times.** Mapbox Matrix API, walking profile, when `MAPBOX_TOKEN` is set. Day
  matrices are fetched concurrently and cached.
- **Scheduling.** Days are solved as a TSP with time windows. Opening hours and the
  traveller's day window are **hard constraints**; every stop carries an arrival and
  departure time. A stop that cannot be fitted is dropped and reported with a reason
  rather than failing the day or vanishing silently.
- **Idle time is costed.** A soft penalty on how much of the day gets consumed, so the
  solver will not buy a stop with hours of dead waiting unless the request actually asked
  for it. Soft by design — it changes which feasible schedule wins, never feasibility.
- **Drag and pin.** Pinned stops hold the rank the traveller gave them; unpinned stops are
  re-optimized freely on either side. Edits travel with each request as `day_edits`, so
  the server stores nothing.
- **Explore ranking.** `frontend/src/data/explore.ts`: no interests → must-see sights by
  review count; interests → matches by Bayesian-average rating. Places the traveller
  finds with `GET /api/places/search` travel with every plan as `extra_places` (full
  summaries, since the server keeps nothing) and their ids in `added`.
- **One-day routes** (`backend/app/day_routes/`). Neighbourhood walks are generated from
  the city's places and timed by the normal planner. Classic walks and hikes live in
  `data/curated_routes.json`: every fact there (distance, time, grade, transport, alerts)
  must come from the route's `source_url`; do not add one from memory. Stops are found on
  Google once by `query`; `curated_route_places.json` keeps only place ids and coordinates
  and refreshes coordinates after 30 days (Google's limit), so it is gitignored. A chosen
  route takes a whole day after the planned days and its stops are not planned again.
- **The map.** Verified against a real token: basemap, a coloured route line and numbered
  markers per day, sidebar-to-marker hover. Token in `frontend/.env.local` (gitignored).

### What is still approximated or mocked
- **The rule-based mock parser is the NLU fallback** (`nlu/mock_parser.py`). It runs when
  no `ANTHROPIC_API_KEY` is set, and whenever the Claude call fails (auth, rate limit,
  network, refusal, schema or validation failure). It must keep working with **zero API
  keys configured**, and both parsers must return the same `Preferences` shape so nothing
  downstream can tell which one ran.
- **Transit scheduling is a heuristic.** Mapbox has no transit profile, so legs where
  transit would beat walking are re-costed from distance at an assumed speed plus a
  station overhead. The step-by-step directions a traveller can open
  (`GET /api/transit`, Google Routes, `places/google_routes.py`) are display only:
  fetched one hop at a time when opened, never fed back into the solver.
  Google's API has no transit for Japan (its apps do; the data is not licensed
  to API users): Japanese hops always come back empty, so the panel says so
  and links the hop to Google Maps instead. Every hop carries that link. Scheduling on
  real transit times is Phase 4.
- **Travel times fall back** to a calibrated straight-line estimate with no token, on any
  API failure, and above the API's coordinate limit. The response reports which was used,
  and a single estimated day downgrades the whole itinerary's reported precision.
- **Everything runs without any token**: the itinerary is solved server-side either way,
  and the map area explains how to add one.

### Travelling as a group
- **Companions blend into one solve** (`candidates/group.py`, `ItineraryRequest.companions`).
  The planner's own settings are the traveller "You". Each traveller's interests are
  scaled to the same total (`PER_TRAVELLER_WEIGHT`) before averaging, so ticking eight
  interests does not outvote ticking one. Every must-see is planned; a place someone
  would rather skip is removed unless anyone named it as a must-see (noted in
  `group_notes`); days run at the slowest pace. Stops carry `for_travellers` and the
  response a `TravellerTally` per person, so an unfair plan is visible, not hidden.
- Alone (no companions) nothing changes: no blending, empty tallies.

### Shared trips (`trips/`, `/api/trips`)
- **The only state the server keeps.** Planning stays stateless; a shared trip is a stored
  `ItineraryRequest` with a version number, in SQLite (`trips_db_path`, gitignored). Every
  version is kept: merging an edit needs the version it was made on as its base.
- **Saves are compare-and-set** (`store.save_if_current`, read and write inside one
  `BEGIN IMMEDIATE`). A save that loses the race re-reads and re-merges, up to
  `SAVE_ATTEMPTS`. Do not replace this with read-then-write outside a transaction: two
  saves would both win and one would vanish.
- **An edit on an old version is merged, not refused** (`merge.three_way`): per field, and
  per keyed item in lists (bookings and day assignments by place, day hours and day edits
  by day, companions by name). Edits to different things both land. The same thing
  changed two ways keeps the earlier save and tells the later one (`conflicts`). 409 is
  only for a base version that does not exist.
- **Keys, not accounts.** Edit key and view key; a wrong key reads as 404, so keys cannot
  be probed. Editors get the view key to share; viewers get none.
- **Saves are serial and numbered** (`App.tsx` `runSaves`). Every local edit bumps
  `editSeq`; each save carries the number of the latest edit it contains; "Saved" shows
  only when `savedSeq` has caught up with `editSeq`. One save loop at most: a second call
  joins it, and it goes round until the latest edit is confirmed. If a save comes back
  merged while newer edits wait, the draft is rebased onto what was saved
  (`/api/plans/merge`) before the next round, or the next save would undo others' edits.
- **An assistant reply is a change to the plan it was asked about.** `ask` keeps that
  plan; on reply, if the page has moved on (a teammate's version arrived, or an edit here)
  the reply is merged onto the current plan with `/api/plans/merge`, never put in its
  place. The merge lives on the server only, so the page and saves agree on it.
- **What-ifs are previews.** A hypothetical message (`assistant.is_hypothetical`) or the
  `show_as_preview` tool returns `preview: true` with an `impact` list; the page applies it
  only on "Use this plan", merged onto the plan the preview was made on.
- The page saves 0.7 s after the last local edit, polls every 4 s for others' versions
  (skipping while it has unsaved edits, which merge when they save), and never saves a
  plan it received (`applyingRemote`), so edits do not echo.

### The LLM gateway and the trip assistant
- **All model calls go through the LLM gateway when it is configured**
  (`llm/gateway.py`, `LLM_GATEWAY_URL` + `LLM_GATEWAY_KEY`): plain httpx to its
  OpenAI-compatible endpoint. The direct Claude path remains for when it is not.
  On the gateway path parsing and guide reading use JSON mode, which guarantees JSON
  but not the schema, so `request_parse_via_gateway` treats missing fields as unset and
  drops unknown tags before validating. `meta.nlu_source` is then "llm_gateway".
- **The assistant** (`agent/assistant.py`, `agent/tools.py`, `POST /api/agent`) is a
  tool-calling loop. Its tools edit the `ItineraryRequest` only; `plan` calls
  `api/planning.solve_request`, the same function the itinerary route uses. Do not
  give it a tool that writes stops or times directly: that is the one thing this
  project's design forbids.

## Project structure
```
backend/app/
  api/          routes.py (thin HTTP adapter), schemas.py (wire contract)
  models/       poi.py, preferences.py, hours.py
  nlu/          parser.py (entry point, picks one), claude_parser.py, mock_parser.py
  llm/          gateway.py — the only module that calls a model through the LLM gateway
  agent/        assistant.py (tool-calling loop), tools.py (tools over the plan request)
  places/       provider.py (city -> POIs and their source), google_places.py (Text Search
                client + normalisation into POI)
  candidates/   filter.py — hard constraints + match scoring
  optimization/ distance.py, travel.py, clustering.py, tsp.py, schedule.py, pipeline.py
backend/scripts/  run_clustering.py, run_tsp.py, run_schedule.py — standalone runners
backend/tests/
frontend/src/  App.tsx (plan state: one PlanRequest, every edit re-solves a copy)
               stages: home -> explore (city picked, places listed) -> plan
               components/ SearchBar (where/days/mode), FilterBar (pace, budget, hours,
                 interests), ExplorePanel (places + hearts), ItineraryPanel, DayCard +
                 DayTimeline, AddPlaceDialog, MapView (name pills as symbol layers)
               data/locations.ts (continent -> country -> city menus)
               api/itineraryClient.ts, types/itinerary.ts (mirrors schemas.py)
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
- Scope is now through Phase 3 plus live POIs from Google Places for cities beyond the
  dataset. The rest of Phase 4 (real transit, embeddings) is not started.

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
- **Ties in match score break on review count** (`filter.rank_key`), in the candidate
  order, the per-day cap and which stop a full day gives up. With no interests every
  place scores 0, and the default trip used to follow the data file's or Google's
  result order instead of the must-sees the explore page shows. Review count only
  breaks ties: an interest match always outranks popularity.
- **Drop penalties scale with match score**, so the worst match goes first and must-visit
  POIs are effectively undroppable. A must-visit that genuinely cannot fit is still
  skipped — with an explanation.
- **Idle time is charged from the start of the traveller's day, not from the first
  stop.** A soft upper bound on the route's end cumul does this. Penalising only the
  span between stops looks equivalent and is not: the solver then erases a midday gap
  by starting hours late, which is the same dead time moved to the morning.
- **Each drop penalty includes the stop's own stay.** The idle charge on the route's end
  counts every minute of the day used, time *at* stops included, so without this a long
  visit looked like that much dead time: a day open until 21:30 ended at 16:00 having
  dropped a museum it had room for. With the stay added back, keeping a stop costs only
  the travel and waiting it adds. Do not remove it to "simplify" the penalty.
- **Traveller controls live in `DayRules`** (bookings, meal windows, kept stops, may run
  late, hotel row). Bookings ignore listed opening hours (the traveller holds the ticket)
  and stretch the day's bounds to fit; a day with a stay the traveller set may run up to
  `LATE_ALLOWANCE_MINUTES` past its end with a small per-minute charge, and only that day.
  If bookings or kept stops cannot all hold, `schedule_day` re-solves with them droppable
  at `SOFT_HOLD_PENALTY` and the skip says which booking gave way.
- **With a hotel, the open-path dummy node *is* the hotel**: it sits as the last row of the
  day's matrix, so leaving and returning cost real travel. The day's end still bounds the
  last departure, not the return; the End cumul may run past it by the trip back.
- **Meals are restaurants only** (Google's "markets" include flea and antique markets) and
  sit outside the day's stop cap. When none is near, the pipeline searches the day's
  district on Google; tests pass `pois`, which turns that search off.
- **Far-off candidates are trimmed before clustering** (`_within_reach`: beyond
  max(8 km, 2.5 x median distance) from the hotel, else from the review-weighted centre),
  keeping must-visits. Without it a few suburban temples became a day of their own.
- **Arc cost is travel only; time spent at a stop is deliberately out of the
  objective.** It still drives the schedule through the Time dimension. Charging for it
  would make a 90-minute museum look more expensive than a 20-minute landmark and get
  it dropped for being worth visiting.
- **The drop penalty and the idle penalty share one currency (minutes)** and are only
  meaningful relative to each other. `DROP_PENALTY_BASE` reads as: a stop is worth
  about this much dead time before dropping it is the better trade. Raising one
  without the other silently changes whether late-opening venues survive.
- **Plural phrases match through their singular only at a word start.** `_matches_any`
  is substring-based, so "museums" never matched "museum". The singular fallback is
  anchored to a word start because a bare substring would let "bars" exclude every POI in
  Akihabara.
- **`meta.nlu_source` reports which parser ran** — "claude", "mock" (no key) or
  "mock_fallback" (key set, call failed). Keep every fallback path returning
  `SOURCE_FALLBACK`; a fallback that reports "claude" or "mock" is invisible again.
- **The dataset city uses the dataset; every other city needs Google Places.**
  `places_for_city` never answers one city with another's POIs: no key means
  `UnsupportedCityError` (422), an upstream failure `PlacesUnavailableError` (502). The
  mock parser must keep recognising other cities for this to hold — with "tokyo" as its
  only city, "Paris" read as Tokyo and was planned as Tokyo.
- **Google places without opening hours are dropped, not given defaults** — except market
  streets and arcades (types market / farmers_market / shopping_mall, not an
  association), which get `ESTIMATED_STREET_HOURS` and `hours_estimated=True`, shown as
  "(estimated)". Every stall keeps its own hours, so Google reports none, and dropping
  them lost Kyoto's Nishiki Market. Hours are hard
  constraints. Each place collapses to the one daily window it keeps on most of its open
  days (closed days ignored, a lunch break keeps its longer stretch), because `POI` has
  no weekdays.
- **Google types map onto the existing tag vocabulary only** (`TYPE_TAGS`); a test checks
  every emitted tag against `KNOWN_TAGS`. A passed-through type would weight nothing.
- **Any failed category search fails the city.** A city planned from half its categories
  would look complete. Failed searches are never cached.
- **The Places cache is memory only, up to an hour** (`places_cache_ttl_minutes`).
  Google's terms allow storing place ids (indefinitely) and coordinates (30 days), not
  search results, so it must not go back to disk. It costs a re-fetch after a restart:
  nine Enterprise-tier searches per city (1,000 free a month).
- **`conftest.py` clears `GOOGLE_PLACES_API_KEY`** with the other credentials.
- **The request's explicit fields win over the parse.** `city` (from the location menus),
  `overrides` (from the chips), `added` and `removed` are applied in
  `_apply_overrides` after parsing; `travel_mode` replaces the old server-wide
  `TRAVEL_PROFILE` per request. The frontend sends cities as "City, Country".
- **Map pills are a Mapbox symbol layer, not DOM markers.** `icon-text-fit` stretches a
  canvas-drawn pill to each name and Mapbox's collision detection hides overlaps, leaving
  the dot layer underneath. DOM markers would overlap freely and cost a node per place.
  The candidate list's order is the label priority (`symbol-sort-key`).
- **Planned stops are DOM markers, candidates are symbol layers.** A stop's marker is its
  round photo in the day's colour, which a symbol layer cannot draw without loading every
  image into the style; there are only a dozen or two. The hundreds of candidate places
  stay a symbol layer for collision handling. The stop-dots / stop-pills layers remain,
  hidden, because the hover pill and view fitting read their source.
- **Every Google photo shown is credited where it shows.** Stop thumbnails carry
  "Photo: author" in the stop's meta line; photos on the map are credited in the strip at
  the map's bottom-left ("Photos from Google Maps by ..."). A new place a photo appears
  needs its credit too.
- **Photos go through place ids and are never stored.** Google lets place ids be kept
  indefinitely but says photo names expire and may not be cached, so `/api/photos/{id}`
  asks Place Details (`photos`, IDs-only tier) and Place Photo (`skipHttpRedirect`) on
  every call. The client asks only for cards near the viewport and keeps results for the
  session. Each photo must show `author_name` (linked) and link to `maps_uri`; any list
  showing Google data off a Google map shows the words "Google Maps".
- **City photos resolve a place id once, then fetch fresh.** `city_place_id` keeps
  name -> id in `data/city_place_ids.json` (ids may be stored; IDs-only Text Search to
  find them). Never write photo names or URLs there.
- **Blank text skips parsing** (`nlu_source` "none"). The UI sets trips through menus and
  chips; Claude would otherwise be called on nothing and report a fallback.
- **`leg_mode` reads the costing, it does not re-decide it.** A walking leg is "transit"
  exactly when the transit estimate is the minimum the matrix stored.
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
  count, and free-text parsing — Claude or the mock — is not reliable enough to be its
  only source.
- **`cluster_by_day` takes an unused `preferences` argument.** It is a deliberate seam for
  later must-visit and day-balancing logic.
- **Pins are hard constraints, not preferences.** A pinned stop gets no disjunction, so the
  solver cannot drop it, and its rank is enforced as precedence on arrival cumuls against
  every other ranked stop in the day. Each precedence is relaxed by the horizon only when
  the *other* stop is dropped — otherwise a dropped stop's leftover cumul makes the day
  look infeasible.
- **Order without pins carries no weight.** A `DayArrangement` with no pins is empty, so
  re-solving an untouched day ignores whatever order the client sent back.
- **`day_edits` are stateless and re-sent with every request.** Pins naming a stop that is
  no longer in that day (the request changed and the days regrouped) are discarded rather
  than constraining a solve they no longer describe.
- **Pins conflict only with each other.** Precedence binds only stops that stay in the
  day, so a lone pin the earlier stops cannot make room for is held by dropping unpinned
  stops ranked above it — that is not a release. Only pinned stops are undroppable, so
  only a set of pins can be jointly infeasible.
- **Stops dropped to hold a pin say so.** On a pinned day with drops, `schedule_day`
  re-solves once without pins; a dropped stop that fits then is in
  `DaySchedule.displaced_by_pins`, and its skipped reason names the pin instead of "no
  time left". The reason gives no rank: once stops ahead of a pin drop, its displayed
  position no longer matches where it was placed. Costs one extra solve, only on those
  days.
- **Conflicting pins release the later placement, not the day.** If the pins admit no
  schedule, `schedule_day` re-admits them in the order they were placed and releases each
  one that breaks feasibility (`DaySchedule.released_pins`, `DayPlan.released_pins` with a
  reason). The released stop is then placed like any other, or skipped. `DayEdit.pinned`
  is therefore ordered, oldest placement first, and `DayArrangement.pinned` keeps that
  order. The frontend stops sending released pins. Cost: up to one extra solve per pin,
  only on conflict.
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
- ~~Phase 3: drag-to-reorder + re-optimization around pinned POIs~~ (done)
- **Phase 4 — in progress:** ~~live POI APIs, multi-city~~ (Google Places, done). Next:
  weekday-aware opening hours (needs trip dates), user-preference embedding
  recommendations, real transit data (replacing the mode-choice heuristic in
  `distance.py`)
