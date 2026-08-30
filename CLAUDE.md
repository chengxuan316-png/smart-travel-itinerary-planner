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

## Code conventions
- Keep each module single-responsibility; separate optimization logic from the API
  layer so it can be tested independently.
- Write optimization functions as pure functions (input: POI list + constraints,
  output: itinerary), with no dependence on global state.
- Key algorithms (clustering, TSP) must have standalone runnable test scripts that
  can be fed data and verified in isolation.
- Keep frontend components small and focused; separate map logic from itinerary-card logic.
- Small commit granularity — commit each working feature separately.

## Development approach
- Iterate in small steps: implement one module at a time, get it running and verified
  before continuing.
- Explain the purpose before adding any new dependency.
- Phase 1 is single-city + local dataset + basic optimization only. Do not implement
  later-phase features early.

## Later phases (do NOT implement yet — recorded as direction only)
- Phase 2: time-window constraints (VRPTW via OR-Tools), real travel-time matrix
- Phase 3: drag-to-reorder + incremental re-optimization after locking a POI
- Phase 4: live POI APIs, multi-city, user-preference embedding recommendations
