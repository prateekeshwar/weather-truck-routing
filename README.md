# Weather-Aware Truck Routing

A full-stack **React + Django** application that helps truck drivers and dispatchers compare up to 3 route options by weather hazard risk, load weight rules, checkpoint ETAs, and travel time—complete with an interactive MapLibre map and a **0–48 hour corridor weather heatmap slider**.

## Features

- **Global Geocoding & 3-Route Generation**: Search any origin and destination worldwide via Mapbox Geocoding v6 (`autocomplete`) and generate up to 3 distinct routes using Mapbox Directions (with perpendicular via-point detours and 92% overlap deduplication when fewer than 3 alternatives are returned).
- **Arrival-Time Checkpoint Weather**: Samples checkpoints every **10, 25, or 50 miles** using per-segment router durations (when aligned) to compute the truck's exact ETA at each checkpoint, then fetches hourly forecasts (`wind_speed_10m`, `rain`, `showers`, `snowfall`) from Open-Meteo in batched, cached requests.
- **Weather Risk & Load Rules**: Classifies every checkpoint into `Low`, `Moderate`, `High`, `Severe`, or `No Travel` using the assignment thresholds and load-weight wind overrides.
- **Lexicographic Route Recommendation**: Ranks routes strictly by safety first, then time, and explains the deciding criterion in plain language.
- **Interactive Map & 0–48h Corridor Heatmap**:
  - Risk-colored selected route, color-coded alternates, origin (`A`) / destination (`B`) pins, route summary pills, and clickable checkpoints/routes with ETA & hazard popups.
  - GPU-accelerated MapLibre heatmap along all route corridors across **0–48 hours**, with instant frame scrubbing, Play/Pause animation, peak-risk indicator, and layer visibility toggle.

## Risk & Recommendation Rules

### Thresholds & Boundary Conventions

| Condition | Low | Moderate | High | Severe | No Travel |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Wind (mph) | `< 25` | `25 – 34` (`[25, 35)`) | `35 – 44` (`[35, 45)`) | `45 – 54` (`[45, 55)`) | `>= 55` |
| Rain (`rain + showers`, in/hr) | `< 0.10` | `[0.10, 0.25)` | `[0.25, 0.50)` | `[0.50, 1.00]` | `> 1.00` |
| Snow (in/hr) | `< 0.5` | `[0.5, 1.0)` | `[1.0, 2.0)` | `[2.0, 3.0]` | `> 3.0` |

- Rain sums `rain + showers` (never `precipitation`, which includes snow water equivalent).
- Missing or beyond-forecast hours are tracked separately as `unknown_miles` (never silently treated as `Low`).

### Load Rules

- Wind `>= 55 mph` → **No Travel** for any load
- Wind `45–54 mph` + load `> 30,000 lb` → **No Travel**
- Wind `35–44 mph` + load `> 40,000 lb` → at least **Severe**

Load rules only escalate risk (never lower risk triggered by rain or snow).

### Route Recommendation Order

Routes are sorted lexicographically by:

1. Fewest **No Travel** miles *(safety assumption: an impassable route must never beat one without `No Travel` miles)*
2. Fewest **Severe** miles
3. Fewest **High** miles
4. Lowest mile-weighted **average risk** (`0..4`)
5. Shortest **travel time**

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for a full module-by-module breakdown and data-flow diagram.

```text
backend/
  config/         # Django settings, WhiteNoise SPA serving, URL routing
  api/
    domain/       # Pure Python: geo math, checkpoint ETAs, risk, scoring, ranking
    services/     # Mapbox geocoding/directions, Open-Meteo batched client, analysis, heatmap
    tests/        # pytest suite (138 tests, mocked HTTP transports)
    serializers.py
    views.py      # /api/health/, /api/geocode/, /api/analyze/, /api/heatmap/
frontend/
  src/
    components/   # TripForm, PlaceInput, RouteCards, MapCanvas, HeatmapControls
    lib/          # Geometry risk segmentation
    api.ts        # Typed fetch helpers
    types.ts      # Request/response contracts
```

## Local Development

### Prerequisites

- Python 3.12+ and Node.js 20+
- A Mapbox access token (`MAPBOX_TOKEN`)

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create `backend/.env`:

```env
MAPBOX_TOKEN=your_mapbox_token_here
DEBUG=1
```

Run migrations and start Django:

```bash
python manage.py migrate
python manage.py runserver 8000
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Vite serves the UI at `http://localhost:5173` and proxies `/api/*` requests to `http://localhost:8000`.

## Verification & Build

```bash
# Backend unit & API tests
cd backend && .venv/bin/pytest

# Frontend type-check, production build, and lint
cd frontend && npm run build && npm run lint
```

### Production Build (`build.sh`)

[`build.sh`](build.sh) builds the React bundle into `frontend/dist`, installs Python dependencies, runs `collectstatic`, and migrates SQLite/DB so Django + WhiteNoise + Gunicorn can serve both the API and the SPA from a single service.
