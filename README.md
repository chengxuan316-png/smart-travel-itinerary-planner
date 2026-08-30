# Smart Travel Itinerary Planner

Trip planning treated as a constrained optimization problem rather than something a
language model writes. The LLM's only job is turning a free-text request into structured
preferences; which places make the trip, how they group into days, and what order you
visit them in are all decided by classical algorithms.

```
"Tokyo, 5 days, relaxed, lots of cafes"
        │
        ▼
  NLU  ─────────────►  {city, days, daily_intensity_cap, tag_weights,
  (mock in Phase 1)     must_visit, exclude, budget_tier}
        │
        ▼
  Candidates  ───────►  hard constraints (budget, exclusions) + match scoring
        │
        ▼
  Clustering  ───────►  KMeans groups stops into days, capped per day
  (scikit-learn)
        │
        ▼
  Ordering  ─────────►  open-path TSP per day
  (OR-Tools)            ≤8 stops exact · >8 nearest-neighbour + 2-opt
        │
        ▼
  Map + itinerary cards
```

## Phase 1 status

Working end to end, single city (Tokyo), from a local POI dataset.

- The NLU layer is a **rule-based mock** — no API key needed, no Claude call yet.
- Travel time is estimated from great-circle distance over an average city speed. No
  road network, no transit schedules.
- Not built yet, by design: time-window constraints, drag-to-reorder, live POI APIs,
  multi-city. See `CLAUDE.md` for the phase roadmap.

## Layout

```
backend/     FastAPI app — NLU, candidate filtering, clustering, TSP, pipeline
frontend/    React + Vite + Mapbox GL JS
data/        tokyo_pois.json — 35 POIs across 8 districts
```

The backend's optimization modules are pure functions with no global state, so each can
be tested — and run — on its own.

## Running it

**Backend** (Python 3.9+):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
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

The planner works without a Mapbox token — the itinerary is solved server-side — but the
map area will show instructions instead of routes until you add
`VITE_MAPBOX_TOKEN=pk...` to `frontend/.env.local`.

## Trying the API directly

```bash
curl -X POST localhost:8000/api/itinerary \
  -H 'Content-Type: application/json' \
  -d '{"text": "Tokyo, 5 days, relaxed, minimal walking, lots of cafes", "days": 5}'
```

`days` is sent explicitly rather than only inferred from the text: it decides how many
clusters the optimizer builds, and the rule-based parser is too fragile to be the sole
source for a value the whole solve depends on.

The response includes a `meta` block reporting how the itinerary was produced — candidate
counts, the clustering method, and which TSP solver ran on each day.

An unsatisfiable request (filters leaving fewer candidates than days) returns 422 with an
explanation.

## Inspecting the algorithms on their own

Both core algorithms run standalone, so you can feed them data and check the output
without the API or the frontend:

```bash
cd backend
python scripts/run_clustering.py --days 5 --text "Tokyo, relaxed, cafes and temples"
python scripts/run_tsp.py --district Asakusa
python scripts/run_tsp.py --ids tokyo-skytree,shibuya-crossing,senso-ji,ueno-park
```

`run_clustering.py` prints each day's districts, stops, and geographic spread.
`run_tsp.py` prints the solved order and the distance saved against the input order.

## Tests

```bash
cd backend && python -m pytest
```

Covers the dataset, parser, filters, distance maths, clustering (including the per-day
cap and redistribution), TSP against brute-force optimal, and the API end to end.
