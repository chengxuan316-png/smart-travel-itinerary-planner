# Smart Travel Itinerary Planner

A travel itinerary planner that treats trip planning as a constrained optimization
problem rather than something an LLM freely generates. The LLM's only role is parsing a
free-text request into structured preferences; day grouping and stop ordering are solved
with KMeans clustering and TSP (OR-Tools / nearest-neighbor + 2-opt).

**Phase 1 scope:** single city (Tokyo), a local POI dataset, and a mock NLU parser
(no live Claude API call yet). See `/Users/xuan/.claude/plans/asa-encapsulated-raven.md`
for the full phase plan.

## Layout

- `backend/` — FastAPI app: NLU (mock) → candidate filtering → KMeans day-clustering →
  per-day TSP ordering → itinerary API.
- `frontend/` — React + Vite + Mapbox GL JS: preference input, map with per-day routes,
  collapsible itinerary panel.
- `data/tokyo_pois.json` — the Phase 1 POI dataset.

## Running locally

**Backend**
```
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

**Frontend**
```
cd frontend
npm install
npm run dev
```

Copy each `.env.example` to `.env` / `.env.local` and fill in values before running
(a Mapbox token is required for the frontend map; no API key is required for the backend
in Phase 1, since the NLU layer is mocked).
