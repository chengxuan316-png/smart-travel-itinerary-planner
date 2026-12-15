# Smart Travel Itinerary Planner

## v1.1 开发版

[本轮变更与验证](V1.1.md) · [私有部署](deploy/README.md) · [四维复核结果](evaluation/ablation/dimensions-reliability3.jsonl)

当前分支增加行程修改确认、到期提醒和地图懒加载。下方成绩和冻结部署文件对应 v1.0.0，请在该标签的副本中使用发布校验清单。

[第三套助手对照修订后重跑](evaluation/blind3/RERUN.md)共 48 题、288 次请求。开启双阶段证据校验后，任务通过从 96/144 增至 108/144，提高 8.33 个百分点，按题配对的 95% 区间为 [+0.69, +15.97] 个百分点。未证实应拒答却作答的比例显著降低。[首次执行](evaluation/blind3/RESULTS.md)因预算保护提前返回缺少组名而中止，检索已完成，正确拒答从 15/36 增至 24/36，Recall@5 从 75.0% 降至 66.7%。

本次评测后已加强[整轮权限与固定时间授权检查](V1.1.md)，另有[部分回答的逐条复核](evaluation/blind3/PARTIAL_REVIEW.md)。上方成绩对应修复前的评测构建。

## 智能旅行计划 v1.0.0

用户可以在地图上拖动行程，也可以用自然语言要求改期、查资料或估算预算。模型负责理解需求和调用工具，KMeans 与 OR-Tools 负责分天和排程。东京知识库提供带来源的资料，Java 网关统一处理模型请求。

[冻结版部署](deploy/release-v1/README.md) · [架构与面试题库](INTERVIEW.md) · [实验结论与局限](evaluation/FINAL.md) · [本机预览](http://127.0.0.1:4173/)

第一套首次盲测通过 72/90。第二套首次盲测中双阶段校验通过 75/90，较基线的差异未达显著。后续严格口径回归中，部分可答题改善，但正确拒答从 11/12 降到 5/12。v1.0.0 冻结时，第三套仍封存。

## Planning pipeline

```
"Tokyo, 5 days, relaxed, lots of cafes"
        │
        ▼
  NLU  ─────────────►  {city, days, daily_intensity_cap, tag_weights,
  (Claude Haiku,        must_visit, exclude, budget_tier, day window}
   mock fallback)
        │
        ▼
  Candidates  ───────►  hard constraints (budget, exclusions) + match scoring
        │
        ▼
  Clustering  ───────►  KMeans groups stops into days, capped per day
  (scikit-learn)
        │
        ▼
  Scheduling  ───────►  open-path TSP with time windows, on real travel time
  (OR-Tools)            respects opening hours + the traveller's day window;
                        stops that cannot fit are dropped with a reason
        │
        ▼
  Map + timed itinerary cards
```

## The interface

The flow follows a booking site: **pick a place first, explore it, then plan.**

1. **Where** — continent, then country or region, then city, from the search bar or one of
   six photo cards on the home screen (`GET /api/city-photo`; a city's Google place id is
   looked up once and kept in `data/city_place_ids.json`).
2. **Explore** — the city opens on its cover photo with its name set large and a line of
   counts from the data (places, places to eat, saved). Below: the must-sees, then up to five rows of the best-rated places for an
   interest (*Where to eat*, *Hidden gems*, *Live shows*…), one branch of a chain per row,
   each with *See all*. Every card carries its category chip in the map's colour. Beside it,
   a street map of every place in the city (framed on where they are dense; interests narrow
   it to the matches), where each place is a name pill with a
   badge in its category's colour and icon (overlapping pills give way to dots in the
   same colour, like price pills on a rental map; a key names the colours). Cards, map
   and key share one table, `frontend/src/data/categories.ts`. With no
   interests picked it shows only the city's **must-see sights**, most reviewed first.
   A filter row sets the **pace** (Chill, Balanced, Busy), **budget**, **day hours** and
   **interests**; picking interests swaps the must-sees for every matching place,
   **sorted by Google rating** (a Bayesian average, so a 5.0 from four reviews does not
   outrank a 4.7 from thousands). The **heart** saves a must-see. **Add your own place**
   searches Google for anything in the city (`GET /api/places/search`); added places are
   hearted and sent with the plan as `extra_places`.
   Cards show a **Google photo** when the place has a Google place id (live cities always;
   Tokyo after `python scripts/resolve_place_ids.py`), with the photographer's credit and a
   link to the photo on Google Maps. Of Google's first few photos the server picks a large
   landscape one, since a portrait snapshot crops badly to a card. Clicking a place on the
   map opens a card with its photo, rating and hours. Photos load only as cards scroll into view.
   **One-day routes** sit under the cover, in three rows: popular day trips (Sydney: Blue
   Mountains, Kiama; Tokyo: Nikko, Hakone, Kamakura; Kyoto: Arashiyama, Uji, Nara; Paris:
   Versailles, Giverny; Barcelona: Girona, Montserrat; New York: Beacon, the Statue of
   Liberty and Ellis Island), classic walks and hikes (Sydney: Bondi to Coogee, Spit to Manly, the Prince
   Henry Cliff Walk, the Coast Track), and neighbourhood walks the planner builds from the
   city's best-rated places. Hand-written routes carry their facts, transport and alerts
   from the source each one links to; a day trip says how each hop is made (train, ferry,
   walk). A route opens with its line on the map, drawn along the
   footpaths by Mapbox walking directions. *Use as a day of my trip* gives it one whole day
   in its own order (`route_days`); single stops can be saved instead.
   **Import from a guide**: paste a Xiaohongshu note, a blog post or an itinerary (any
   language), or a link to one. Claude lists the places it names, each with a short tip from
   the guide's own words (`POST /api/guide`); each is found on Google Maps in the trip's city.
   Places Google names differently from the guide are flagged to check and left unticked;
   places elsewhere or not found are listed, not added. Picked places become must-sees (or go
   straight into the days once there is a plan) and carry their tip into the cards and stops.
   Links are read once like a reading view; pages that need a login (most Xiaohongshu notes)
   ask for the text instead.
3. **Plan** — sends the choices as `overrides` and the hearts as `added` (no free text).
   The plan shows day-coloured numbered pills on the map, a timeline per day, and each
   hop's mode and time. A transit hop opens into **step-by-step directions** from the
   Google Routes API (`GET /api/transit`): walks, then each line with its colour, stops,
   direction and times, for a typical weekday at the planned departure. Google does not offer
   transit through its API in Japan, so there each hop links to Google Maps instead. Other places stay on the map as dots: click one to add it.
   **Adding** (map card, *Add a place*, which also searches Google Maps, or *Add your own
   place*) says what happened: the day and time the place got, anything it pushed out to
   make room, or why it could not fit, with *Undo*.
   Changing a filter re-plans; stops can be removed, dragged or pinned.
   **Your own say over the days** (all re-plan at once, all sent with every request):
   - *Stay*: each stop's stay opens into *Quick look / Normal / Take my time* or exact
     minutes (`stay_minutes`). A day holding a stay you set may run past its end rather
     than lose a stop, and says so ("Runs to 20:30, 1 h 30 min past the 19:00 end").
     Default stays scale with how many people have reviewed a place: a world-famous
     museum gets about 3 h, a one-room gallery 45 min.
   - *Arrive at a set time* holds a stop on that day at that time, for tickets and
     reservations (`bookings`); the rest of the day is planned around it.
   - *Day hours*: each day's clock button sets its own start and end (`day_hours`), e.g.
     an arrival day from 15:00. A shorter day holds proportionally fewer stops.
   - *Hotel*: search for where you stay (`hotel`); each day leaves from it and returns,
     the trips there and back are shown, and places far from it stay out of the days.
   - *Meals*: lunch (on, around 12:30) and dinner (off) times (`meals`). A restaurant the
     day already holds takes the meal; otherwise the best-rated one near the day joins it,
     searching the day's neighbourhood on Google when the city's list has none nearby.
   Skipped places say what blocked them, e.g. "closes at 18:00, so a 2 h 15 min visit has
   to start by 15:45 ... A shorter stay may fit it".

## Planning together

**Travelling with** adds companions, each with their own interests, pace, must-sees and
places to skip. The planner blends them into one trip: each person's interests count the
same however many they tick, every must-see is planned, a place someone would rather skip
is left out unless someone else named it, and days run at the slowest pace. Each stop
shows whom it is for, and each person how many stops and must-sees they got.

**Share this trip** gives an edit link and a view link. Everyone with the trip open sees
the others' edits within a few seconds, with who made them. Two people editing at once
do not overwrite each other: the server keeps every version, and an edit made on an older
one is three-way merged into the current trip. Edits to different things both land; if
both changed the same thing, the first save stays and the second person is told.

## The trip assistant, through the LLM gateway

A chat panel above the plan takes changes in words ("make day 1 lighter", "we have
Skytree tickets at 15:00 on day 2", "第二天轻松点"). It is a tool-calling agent, built so
it cannot write an itinerary:

```
message ─► model (via the LLM gateway) ─► tools ─► plan request ─► solver ─► days
                 ▲                                                      │
                 └──────────── tool results (the solved days) ◄─────────┘
```

- **The tools edit constraints, not days**: `find_places`, `add_places`, `remove_places`,
  `book`, `set_day_hours`, `set_stay`, `update_trip` (pace, budget, hours, interests) change
  the same plan request the buttons change; `plan` runs the solver and returns its days. So
  every time the assistant states came from OR-Tools, and it can do nothing a traveller
  could not do by tapping.
- **Tokyo facts, weather and budget**: `search_knowledge` cites reviewed Tokyo records,
  `get_weather` reads the Open-Meteo forecast, `calculate_budget` prices the planned stops
  in JPY, and `preview_conditions` re-plans for a start date or rainy days as a preview.
  See `deploy/README.md`.
- **Bounded**: at most `AGENT_MAX_STEPS` (8) tool rounds per message, and at most
  `AGENT_TOKEN_BUDGET` tokens; a message that runs out keeps the original plan. When they run out,
  one last call with `tool_choice: none` makes the model say where it got to.
- **Errors are data**: a made-up id or an impossible time comes back to the model as an
  error it can correct on its next step, not as a crash.
- **Stateless**: the client sends its plan request and the recent turns with each message;
  the plan sent back is always a fresh solve of the request sent back, and the app adopts
  both, so the filters and day controls show what the assistant changed.

Every model call (the assistant, request parsing, guide reading) goes through the
[LLM gateway](https://github.com/chengxuan316-png/llm-gateway) when `LLM_GATEWAY_URL`
and `LLM_GATEWAY_KEY` are set: this backend holds only a virtual gateway key, and the
gateway does auth, per-key rate limits, billing and failover. Each assistant reply lists
the gateway request ids of its calls, which are the ids in the gateway's logs and usage
table. The assistant needs a model with function calling (`AGENT_MODEL`, e.g. DeepSeek);
parsing uses JSON mode and validates the answer here, falling back to the keyword parser.

### Where the time goes: tracing

One assistant turn is one OpenTelemetry trace across this backend and the gateway. When a
change takes twelve seconds, the trace shows which round, which upstream attempt, which tool
or which solve took them:

```
POST /api/agent
└─ assistant.turn
   ├─ solver.solve ─ solver.ortools × days        the trip as it arrived
   ├─ assistant.round 1
   │  ├─ llm.chat                                  this backend's call
   │  │  └─ [gateway] http post /v1/chat/completions
   │  │     ├─ gateway.auth, gateway.quota.admit
   │  │     ├─ gateway.upstream.attempt × n        one per upstream tried
   │  │     └─ gateway.relay ─ gateway.settle
   │  └─ tool.find_places
   ├─ assistant.round 2 … tool.plan ─ solver.solve ─ solver.ortools
   └─ …
PUT /api/trips/{id} ─ trip.save                     the page's save of the change
```

The gateway joins the trace from the `traceparent` header on each call. The page sends the
turn's `traceparent` (returned in the reply, with `trace_id`) on the merge and save of a change
it applies straight away, so those land in the same tree. The page's polling is not traced.

Spans are always recorded; they are sent only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. With
the gateway's monitoring stack running (`docker compose --profile monitoring up -d` in
llm-gateway, and the gateway started with `TRACING_EXPORT=true`):

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 uvicorn app.main:app --reload
```

Then Grafana (http://localhost:3000) → Explore → Tempo, and paste the reply's `trace_id`
(it is also in the backend log: `assistant turn: … trace=…`).

## Status

Working end to end. Tokyo is planned from a curated local dataset; any other city comes
from Google Places when `GOOGLE_PLACES_API_KEY` is set, and is refused with a reason when
it is not.

- The NLU layer is **Claude Haiku** (`claude-haiku-4-5`, `temperature=0`, structured
  outputs validated by Pydantic) when `ANTHROPIC_API_KEY` is set. It only fills preference
  fields — it picks no places and orders nothing. Without a key, or if the call fails, a
  rule-based mock parser takes over and everything downstream behaves the same.
- The parser reads timing cues, direct or indirect ("not morning people", "out till
  late"), into the traveller's day window, and infers nothing from company, budget or
  mood.
- Travel times are **real walking routes** from the Mapbox Matrix API when `MAPBOX_TOKEN`
  is set, and a calibrated straight-line estimate otherwise. The response and the UI say
  which was used.
- Days are scheduled against the clock: every stop has an arrival and departure time
  inside its opening hours, and anything that cannot be fitted is reported with the
  reason rather than quietly dropped.
- Legs where transit would beat walking are re-costed with a speed-and-overhead
  estimate for scheduling. The detailed directions shown for a hop come from Google
  Routes on demand and do not feed back into the schedule.
- **Drag and pin.** Dragging a stop within a day pins it at that rank; the other stops
  are re-optimized around it (precedence constraints in OR-Tools). Pins are hard: if two
  pins cannot both hold, the later placement is released and reported with a reason,
  and the rest of the day is still planned. Edits travel with the request as `day_edits`, so the server stays
  stateless.
- **Other cities, live.** Sixteen Google Places Text Searches per city: nine for the main
  categories (museums, temples, parks, viewpoints, markets, cafes, nightlife, shopping,
  attractions) and seven that fill interests (restaurants, desserts, art galleries, zoos and
  theme parks, live shows, waterfront, anime shops), about 250 places a city, normalised
  into the same POI model. A place found by several searches keeps the first category and
  gains every search's tags. A few tags come from Google's numbers, not its types:
  *Icons* (10,000+ reviews), *Hidden gems* (4.7+ from 50 to 2,000 reviews), *Upscale*
  (expensive price level). The filter row hides interests the city has no places for and
  shows how many it has. Places without opening hours are dropped, since the scheduler
  cannot place them honestly, except market streets and beaches or promenades, which get
  daytime hours marked as estimated. Results are reused from memory for up to an hour, never stored. The response reports the source
  (`meta.poi_source`).
- Not built yet, by design: scheduling on real transit times, weekday-aware opening hours. See
  `CLAUDE.md` for the phase roadmap.

## Layout

```
backend/     FastAPI app — NLU, filtering, clustering, routing, scheduling, pipeline
frontend/    React + Vite + Mapbox GL JS
e2e/         checks that run the assistant against a real LLM gateway
data/        tokyo_pois.json — 35 POIs across 8 districts (the curated Tokyo dataset)
knowledge/   retrieval service over reviewed Tokyo facts (BGE-M3 + pgvector, BM25, RRF, reranker)
deploy/      private localhost preview with Docker Compose (see deploy/README.md)
evaluation/  agent, retrieval, route and gateway-fault experiments (see evaluation/README.md)
```

The backend's optimization modules are pure functions with no global state, so each can
be tested — and run — on its own.

## Running it

**Backend** (Python 3.9+):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env           # optional: ANTHROPIC_API_KEY, MAPBOX_TOKEN
uvicorn app.main:app --reload
```

**Frontend** (Node 20+), in a second terminal:

```bash
cd frontend
npm install
cp .env.example .env.local     # add your Mapbox token
npm run dev
```

Then open http://localhost:5173.

Every key is optional; the app runs end to end with none of them.

- `ANTHROPIC_API_KEY` in `backend/.env` turns on the Claude parser. Without it the
  rule-based mock parses the request.
- `GOOGLE_PLACES_API_KEY` in `backend/.env` enables cities other than Tokyo (Places API
  (New), Text Search). A new city costs nine Enterprise-tier requests; Google gives 1,000
  of those free per month. Without the key, other cities get a 422 that says so.

A Mapbox token is used in two places:

- `VITE_MAPBOX_TOKEN` in `frontend/.env.local` draws the map. Without it the map area
  explains how to add one; the itinerary is still solved and listed.
- `MAPBOX_TOKEN` in `backend/.env` gets real walking times from the Matrix API. Without
  it travel is estimated from straight-line distance, and the panel says so.

The difference is not cosmetic. Real routing put day one of the sample trip at 51 minutes
of walking where the estimate said 14, and it changes the solved order of stops where the
street network diverges from the crow flight.

## Trying the API directly

```bash
curl -X POST localhost:8000/api/itinerary \
  -H 'Content-Type: application/json' \
  -d '{"text": "Tokyo, 5 days, relaxed, minimal walking, lots of cafes", "days": 5}'
```

`days` is sent explicitly rather than only inferred from the text: it decides how many
clusters the optimizer builds, and free-text parsing — LLM or rule-based — is not a
reliable enough sole source for a value the whole solve depends on.

To re-solve after the traveller rearranges a day, send the same request with
`day_edits`: the day as it now reads, and the stops they pinned.

```json
{"text": "...", "days": 5,
 "day_edits": [{"day_index": 2,
                "order": ["senso-ji", "tokyo-skytree", "ueno-park"],
                "pinned": ["tokyo-skytree"]}]}
```

The response includes a `meta` block reporting how the itinerary was produced — candidate
counts, the clustering method, which solver ran on each day, and whether travel times
were really routed or estimated.

An unsatisfiable request (filters leaving fewer candidates than days) returns 422 with an
explanation, as does a city that needs live data when no Places key is set. A Places API
failure returns 502.

## Inspecting the algorithms on their own

Each core algorithm runs standalone, so you can feed it data and check the output
without the API or the frontend:

```bash
cd backend
python scripts/run_clustering.py --days 5 --text "Tokyo, relaxed, cafes and temples"
python scripts/run_tsp.py --district Asakusa
python scripts/run_tsp.py --ids tokyo-skytree,shibuya-crossing,senso-ji,ueno-park
python scripts/run_schedule.py --district Shinjuku --text "Tokyo, early nights"
```

`run_clustering.py` prints each day's districts, stops, and geographic spread.
`run_tsp.py` prints the solved order and the distance saved against the input order.
`run_schedule.py` prints the timetable, the waiting gaps, and what would not fit.

## Tests

```bash
cd backend && python -m pytest
```

The backend tests cover the dataset, both parsers (the Claude parser against a
stubbed client — the suite clears API keys so it never makes a paid call), filters,
distance and mode choice, clustering (including the per-day cap and redistribution), TSP
against brute-force optimal, time-window scheduling with pins, and the API end to end.

### How well the assistant follows instructions

`backend/scripts/eval_agent.py` runs 42 fixed requests through the real assistant, solver and gateway. It covers
moving, adding and removing places, bookings and day hours, preferences, what-ifs, messages that must
not change anything (small talk, out of scope, an unclear "it"), multi-step edits and companions.
Each case is judged on the result, not the wording. Checks cover where places end up, whether anything
not asked for changed, whether a what-if came back as a preview, and which tools ran. Every failure is
labelled by kind, so a run reads as "which mistakes, how often" across models.

```bash
cd backend
.venv/bin/python scripts/eval_agent.py --model deepseek-flash --repeat 3
.venv/bin/python scripts/eval_agent.py --model gpt --repeat 3
```

Google Places and Mapbox are off during a run: only the curated Tokyo dataset is used, so results repeat and
only the model calls cost money. Reports go to `backend/evals/results/`. The judge itself is tested
(`tests/test_eval_agent.py`): right answers must pass and each kind of wrong answer must fail under its label.

### Against the real gateway

`e2e/gateway_failover.py` runs the assistant through a live LLM gateway. It sends the fixed
request "把浅草寺移到第二天" to the gateway's `mock-gpt-ha` model and plays both of its upstreams.
The primary answers its first call with 503, and a scripted model asks for find_places, then
move_to_day, then plan, then a reply. Then, following the gateway request ids the assistant
returns, it checks:

- that only the first round failed over, and to the backup;
- that `move_to_day` was requested and run exactly once;
- that Senso-ji ends up on day 2;
- that each round has exactly one usage row in the gateway (provider and attempt count included).

```bash
# in llm-gateway: docker compose up -d mysql redis
#                 GATEWAY_ADMIN_TOKEN=e2e-admin java -jar target/llm-gateway-*.jar
cd backend && GATEWAY_ADMIN_TOKEN=e2e-admin .venv/bin/python ../e2e/gateway_failover.py
```

`e2e/trace_check.py` runs the same turn with tracing on, fetches the trace back from Tempo
and checks it is one tree: both services' spans under one trace id, every gateway request
under the `llm.chat` that sent it, two upstream attempts in the round that failed over and
one elsewhere, the `traceparent` the upstream received naming its attempt, and the tools,
solves and merge in place. It prints the tree with durations.

```bash
# in llm-gateway: docker compose --profile monitoring up -d
#                 TRACING_EXPORT=true GATEWAY_ADMIN_TOKEN=e2e-admin java -jar target/llm-gateway-*.jar
cd backend && OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 .venv/bin/python ../e2e/trace_check.py
```
