# Smart Travel Itinerary Planner

Plan a multi-day trip on a map, then adjust it by dragging stops or talking to an assistant. The assistant translates requests into constraints. A route solver schedules each day around opening hours, travel times and fixed arrivals.

**React · TypeScript · Mapbox · FastAPI · KMeans · OR-Tools · PostgreSQL / pgvector · Redis · OpenTelemetry**

[Quick start](#quick-start) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Tests](#tests) · [Documentation](#documentation)

**Project status** — [v1.1 development](V1.1.md) is available as a private local preview. The [v1.0.0 tag](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/tree/v1.0.0) preserves the earlier release and its deployment configuration.

## Architecture

```mermaid
flowchart TD
    UI["React map and daily timeline"] <--> API["FastAPI"]
    API --> Planner["Filter and rank places"]
    Planner --> Cluster["KMeans day assignment"]
    Cluster --> Solver["OR-Tools time windows"]
    Solver --> Plan["Scheduled stops and skipped places"]
    Plan --> UI
    API --> Agent["Trip assistant and tool permissions"]
    Agent -->|Proposed constraints| Planner
    Agent <--> Search["Tokyo knowledge service"]
    Search --> Index[("pgvector, BM25 and Redis")]
    Agent <--> Gateway["Java LLM Gateway"]
    Gateway <--> Models["Model providers"]
    API <--> Trips[("Versioned trips in SQLite")]
```

### Planning a trip

- **Explore.** Start with the bundled Tokyo places, save must-sees from the map, choose a curated day route or import places from a travel guide. Add companions with their own interests and pace.
- **Schedule.** KMeans groups nearby stops into days. OR-Tools orders visits using travel times and time windows. The timeline shows waiting time, travel between stops and why a visit could not fit.
- **Adjust.** Move stops, change visit lengths, set hotel and meal preferences or pin an arrival time. Preview a rainy-day alternative or estimate the trip budget in JPY.
- **Collaborate.** Separate view and edit links control access to shared trips. A three-way merge preserves independent edits and reports conflicts when two people change the same field.

### Assistant permissions

> Are tickets still available for Senso-ji at 10 AM on day one?

The [turn policy](backend/app/agent/turn_authority.py) treats a recognized availability question as read-only. The model sees only read tools. If it still requests a write, the backend discards the turn's draft and returns the original itinerary. Completed model calls still count toward usage.

| Request | Expected behavior |
| --- | --- |
| Move a place missing from the itinerary | Ask before adding it and discard any draft changes. |
| Pin a visit to an exact time | Check the scheduling intent, place, day and time together. Show a preview. A pin only affects the local schedule. |
| Add, remove, replace or move stops | Show the proposed plan and wait for confirmation. |
| Delay one day's departure by a whole number of hours | Allow automatic application only when the edit matches the request, other constraints and stops stay intact, and the client still has the same plan version. |

The assistant uses English and Chinese rules that can miss ambiguous or compound instructions. Review proposed edits before accepting them. The app cannot buy tickets or reserve venues.

### Evidence and model calls

The [Tokyo catalog](backend/app/tokyo.json) contains 102 reviewed records with sources and validity dates. The [retrieval service](knowledge/server.py) combines BGE-M3 vector search and BM25 with reciprocal rank fusion, reranks candidates with BGE-Reranker and caches results in Redis. [Coverage checks](knowledge/coverage.py) look for evidence about the requested entity, attribute or route. A second check runs on the generated answer.

When configured, the [LLM Gateway](https://github.com/chengxuan316-png/llm-gateway#readme) handles model calls for parsing, guide imports and the assistant. One trace connects tool calls, solver runs and provider attempts. Each gateway request ID links to a usage record. The default assistant limits are eight tool rounds and a 90,000-token budget per turn.

## Quick start

### Local planner

Use Python 3.11 and Node.js 20.19+ or 22.12+ with npm. A fresh checkout can generate Tokyo itineraries without API credentials. The map requires a public Mapbox token. The assistant requires a configured gateway. Use the Docker preview below to include the Tokyo knowledge service.

**Terminal 1 — start the API from the repository root**

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --reload
```

**Terminal 2 — start the web app from the repository root**

```bash
cd frontend
npm ci
npm run dev
```

Open [the planner](http://localhost:5173) or try the API directly.

```bash
curl -fsS http://localhost:8000/api/itinerary \
  -H 'Content-Type: application/json' \
  -d '{"text":"Tokyo, relaxed pace, cafes and temples","days":5}'
```

The explicit `days` field sets the number of day groups. Expect five entries in `day_plans`. The `meta` section reports the solver used for each day and whether travel times came from routing or distance estimates.

### Private Docker preview

Use Docker Compose v2, Node.js, npm, `curl`, `openssl` and `shasum`. From the repository root, install the frontend dependencies and create any missing local configuration files.

```bash
(cd frontend && npm ci)
test -f backend/.env || cp backend/.env.example backend/.env
test -f frontend/.env.local || cp frontend/.env.example frontend/.env.local
```

Set `VITE_MAPBOX_TOKEN` in `frontend/.env.local` to a public token starting with `pk.`. The preview build validates it. The first model download is about 1.17 GB and includes checksum verification.

```bash
cd deploy
sh models.sh
sh prepare.sh
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:4173/api/health
```

Open [the private preview](http://127.0.0.1:4173). Nginx serves the production build and rate-limits API calls. The stack binds to loopback and has no public sign-in layer. Keep it private. Run `docker compose down` from `deploy/` to stop the stack and retain its volumes.

## Configuration

Use the example files in [backend](backend/.env.example), [frontend](frontend/.env.example) and [deploy](deploy/.env.example). The preview preparation script generates private passwords once. Keep those files and `deploy/pgpass` with the corresponding volumes. Existing database and Grafana accounts require separate password changes.

Leave Google integration disabled for the local demo. See the [data and map restrictions](THIRD_PARTY.md) before enabling external services. The API and frontend can run without downloaded model weights in local development.


| Setting | Where to set it | Effect |
| --- | --- | --- |
| `VITE_MAPBOX_TOKEN` | [Frontend environment](frontend/.env.example) | Draws the map. Only use a public browser token. |
| `MAPBOX_TOKEN` | [Backend environment](backend/.env.example) | Enables Matrix routing. Without it the planner estimates travel times from distance. |
| `GOOGLE_PLACES_API_KEY` | `backend/.env` | Optional live search. Keep disabled with the Mapbox UI pending license review. |
| `LLM_GATEWAY_KEY` | `backend/.env` | Virtual key issued by the gateway. Keep provider credentials on the gateway. |
| `LLM_GATEWAY_URL` | `backend/.env` for local development | Set to `http://localhost:8080/v1` for a gateway on the same host. |
| `LLM_MODEL` and `AGENT_MODEL` | `backend/.env` | Select gateway aliases. The assistant needs tool calling and defaults to `LLM_MODEL`. |
| `TRAVEL_GATEWAY_URL` | Compose environment | Defaults to `http://host.docker.internal:8080/v1`. Use `http://gateway:8080/v1` with the bundled `gateway` profile. |

The [deployment guide](deploy/README.md) covers the optional gateway and monitoring profiles, catalog approval and expiry alerts. The Compose gateway profile builds from a sibling checkout of `llm-gateway` by default. Live model, map and place requests may incur charges.

## Evaluation

The [third evaluation set](evaluation/blind3/RERUN.md) compared two configurations of [build `2ec8a4e`](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/commit/2ec8a4e03196a5f76f335cabd3d2766448cd4bb0). Both used retrieval. Configuration D added evidence coverage checks and post-generation fact checking. Each configuration ran three times per prompt across 48 prompts, for 288 assistant turns.

| Metric | A · Retrieval only | D · Both checks enabled |
| --- | ---: | ---: |
| Task success | 96/144 (66.67%) | 108/144 (75.00%) |
| Correct abstentions | 11/15 | 14/15 |
| Partial answers meeting the rubric | 55/75 | 56/75 |
| P95 turn latency | 19.9 s | 19.7 s |
| Mean tokens per turn | 22,075 | 22,977 |

**Task success increased by 8.33 percentage points** on this set. The paired 95% bootstrap interval was **+0.69 to +15.97 points**, resampling the 48 prompts 10,000 times. Only five prompts were unanswerable, so the evidence for fewer unsupported answers remains inconclusive.

- **Study design.** A separate agent wrote the prompts in isolation. The project team supplied the [labels and scoring rules](evaluation/blind3/LABELING.md) without independent human relabeling.
- **Run history.** The [first attempt](evaluation/blind3/RESULTS.md) stopped on request 241 when a budget guard omitted the experiment label. The table uses only the [amended rerun](evaluation/blind3/AMENDMENT.md). The system had already processed these prompts. [Later permission fixes](V1.1.md) postdate these scores.
- **Retrieval trade-off.** On a separate 48-query set, coverage checks increased correct empty results from 15/36 to 24/36 while Recall@5 fell from 75.0% to 66.7%. A stricter evidence filter can discard useful passages.

## Tests

Run the offline checks from the repository root after installing the local dependencies.

```bash
(cd backend && .venv/bin/python -m pytest -m "not live")
(cd frontend && npm run lint && npm run build)
```

The [turn authorization tests](backend/tests/test_turn_authority.py) inject incorrect model calls. The [browser checks](e2e/turn-authority.cjs) cover preview, confirmation, discard and undo at desktop and mobile widths. The [gateway failover test](e2e/gateway_failover.py) checks that a simulated 503 triggers one fallback, a move runs once and every model call produces one usage record.

Review the [evaluation guide](evaluation/README.md) before running experiments. Some scripts send paid model requests even without a `--live` flag.

## Documentation

The [third-party review](THIRD_PARTY.md) and [dependency inventory](DEPENDENCIES.md) cover the source snapshot. The release notes, deployment guide and detailed evaluation reports are in Chinese.

| Topic | References |
| --- | --- |
| Planning | [Frontend](frontend/src/) · [Optimization](backend/app/optimization/) · [Assistant tools](backend/app/agent/) · [Local places](data/tokyo_pois.json) |
| Operations | [Private deployment](deploy/README.md) · [Catalog history](knowledge/history.jsonl) · [Trace verification](e2e/trace_check.py) |
| Evaluation | [Analysis plan](evaluation/blind3/ANALYSIS_PLAN.md) · [Rerun results](evaluation/blind3/RERUN.md) · [Partial-answer review](evaluation/blind3/PARTIAL_REVIEW.md) |
| Versions | [v1.1 changes](V1.1.md) · [v1.0.0 results](evaluation/FINAL.md) · [Frozen deployment](deploy/release-v1/README.md) |
| Design | [Architecture and interview notes](INTERVIEW.md) · [Solver examples](backend/scripts/) · [Earlier model comparisons](backend/evals/results/SUMMARY.md) |
