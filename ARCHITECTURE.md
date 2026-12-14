# Architecture & Module Reference

This document explains how the React frontend, Django REST API, pure-Python domain engine, and external providers connect end to end.

## High-Level Data Flow

```text
Browser (React + MapLibre GL)
  │
  ├── GET /api/geocode/?q=...
  │     └─► api.views.geocode ─► services.geocoding.search_places ─► Mapbox Geocoding v6
  │
  ├── POST /api/analyze/
  │     └─► api.views.analyze ─► serializers.AnalyzeRequestSerializer
  │           └─► services.analysis.analyze_trip
  │                 ├─► services.analysis.find_routes (cached 10m)
  │                 │     ├─► services.geocoding.resolve_place (if coords missing)
  │                 │     └─► services.directions.get_routes ─► Mapbox Directions v5
  │                 ├─► domain.checkpoints.sample_checkpoints (10 / 25 / 50 mi + ETA)
  │                 ├─► services.weather.fetch_weather_at (1 batched call, cached 30m)
  │                 │     └─► Open-Meteo Hourly Forecast API
  │                 ├─► domain.risk.assess (wind / rain / snow + load overrides)
  │                 ├─► domain.scoring.score_route (mile-weighted summary)
  │                 └─► domain.recommend.rank_routes (lexicographic winner + reasons)
  │
  └── POST /api/heatmap/
        └─► api.views.heatmap ─► serializers.AnalyzeRequestSerializer
              └─► services.heatmap.heatmap_for_trip
                    ├─► services.analysis.find_routes (hits 10m route cache)
                    ├─► services.heatmap.corridor_points (merges route corridors <= 160 pts)
                    ├─► services.weather.fetch_series (49 hourly frames, hits 30m cache)
                    └─► domain.risk.assess + continuous intensity telemetry (hours 0..48)
```

---

## Backend (`backend/`)

### 1. Project Configuration (`backend/config/`)

| File | Responsibility |
| :--- | :--- |
| `config/settings.py` | Loads `.env` (`MAPBOX_TOKEN`, `TRUCK_SPEED_FACTOR`, `DEBUG`, `ALLOWED_HOSTS`), configures DRF, `LocMemCache`, `GZipMiddleware`, and `WhiteNoiseMiddleware` pointing at `frontend/dist`. |
| `config/urls.py` | Routes `/admin/`, `/api/*` (`api.urls`), and falls back all other non-static paths to `TemplateView("index.html")` so Django serves the React SPA in production. |

### 2. HTTP Layer (`backend/api/`)

| File | Responsibility |
| :--- | :--- |
| `api/urls.py` | Maps `health/`, `sample-weather/`, `geocode/`, `analyze/`, and `heatmap/`. |
| `api/serializers.py` | Validates `PlaceInputSerializer` (`label` and/or `lat`/`lon`) and `AnalyzeRequestSerializer` (`departure_time` within `[-5m, +14d]`, `load_weight_lb` in `[0, 200000]`, `interval_miles` in `{10, 25, 50}`). |
| `api/views.py` | Thin DRF views that validate inputs, invoke services with server config + cache, and translate `DirectionsError`, `GeocodingError`, and `WeatherError` into clean JSON error responses. |

### 3. Pure Domain Engine (`backend/api/domain/`)

Zero Django or network I/O; fully unit-tested in isolation.

| Module | Key Symbols | Responsibility |
| :--- | :--- | :--- |
| `domain/geo.py` | `haversine_miles`, `cumulative_miles`, `point_at_mile`, `resample`, `offset_point`, `approx_miles` | Great-circle distance calculations, polyline cumulative mileage, linear interpolation, corridor resampling, and fast equirectangular overlap checks. |
| `domain/checkpoints.py` | `Checkpoint`, `sample_checkpoints` | Places checkpoints at mile `0`, every `interval_miles` (`10`/`25`/`50`), and the destination. Computes each checkpoint's ETA using rescaled Mapbox `annotation.duration` segments when aligned, falling back to distance-proportional time. |
| `domain/risk.py` | `Risk`, `wind_risk`, `rain_risk`, `snow_risk`, `apply_load_rules`, `assess` | Implements the assignment risk threshold table and truck load-weight wind rules (`>=55 mph` -> No Travel, `45-54 mph + >30k lb` -> No Travel, `35-44 mph + >40k lb` -> at least Severe). Only escalates risk and records `load_rule` when it actually raises the base hazard level. |
| `domain/scoring.py` | `attribute_miles`, `RouteScore`, `score_route` | Assigns each checkpoint half the distance to its neighbors so segment miles sum exactly to route length, totals miles per `Risk`, isolates missing weather into `unknown_miles`, and computes mile-weighted `avg_risk` over known miles. |
| `domain/recommend.py` | `RouteCandidate`, `rank_key`, `rank_routes` | Strict lexicographic ranking: `No Travel` miles -> `Severe` miles -> `High` miles -> `avg_risk` -> `duration_s` (quantized with `MILE_EPS = 0.05` to avoid float-noise ties). Emits human-readable comparison reasons for the winning route. |

### 4. External Services & Orchestration (`backend/api/services/`)

| Module | Key Symbols | Responsibility |
| :--- | :--- | :--- |
| `services/geocoding.py` | `Place`, `search_places`, `resolve_place` | Calls Mapbox Geocoding v6 globally (`country` optional) for live autocomplete and fallback text resolution. |
| `services/directions.py` | `RouteData`, `get_routes`, `overlap_fraction` | Requests Mapbox Directions (`alternatives=true`, `overview=full`, `annotations=duration,distance`). If fewer than 3 distinct routes return, synthesizes perpendicular via-point detours (`VIA_ATTEMPTS`), filters slow detours (`> 1.6x` fastest), and drops `>= 92%` overlapping duplicates. |
| `services/weather.py` | `WeatherPoint`, `fetch_series`, `fetch_weather_at`, `parse_location`, `to_mph`, `to_inches` | Batches unique rounded coordinates (`0.01°` grid) in chunks of 40 against Open-Meteo (`wind_speed_10m`, `rain`, `showers`, `snowfall`), verifies `hourly_units`, retries transient errors with backoff, caches per-location series for 30 minutes, and matches each checkpoint to its nearest forecast hour. |
| `services/analysis.py` | `find_routes`, `analyze_trip` | Coordinates parallel origin/destination resolution, 10-minute route caching, checkpoint sampling, one batched `fetch_weather_at` call across all routes, risk scoring, warning generation, and ranking. |
| `services/heatmap.py` | `corridor_points`, `build_heatmap`, `heatmap_for_trip` | Samples unified corridor points (`CELL_DEG = 0.2`, capped at `MAX_POINTS = 160`) across all routes, fetches 49 hourly frames (`0..48h`), evaluates load-adjusted `Risk`, and emits GeoJSON points (`"0".."48"`) plus continuous `telemetry` (`[intensity, wind_mph, rain_in_hr, snow_in_hr]`). |

---

## Frontend (`frontend/src/`)

| File | Responsibility |
| :--- | :--- |
| `main.tsx` / `index.css` | Boots React 19 and Tailwind CSS v4 theme tokens (`@fontsource-variable/geist`). |
| `types.ts` | TypeScript contracts matching `/api/analyze/` and `/api/heatmap/` JSON payloads. |
| `api.ts` | `analyze` and `fetchHeatmap` wrappers with Django/DRF error formatting. |
| `constants.ts` | Shared risk colors (`#22c55e` .. `#7f1d1d`), risk labels, unknown color, and route line colors (`route-1..3`). |
| `App.tsx` | Top-level trip state (`data`, `heatmap`, `selectedId`, loading/error states) with a request sequence guard so superseded responses are ignored. |
| `components/TripForm.tsx` | Origin/destination inputs, local departure picker (bounded to `[now, +14d]`), load weight (`lb`), and checkpoint interval (`10 / 25 / 50 mi`). |
| `components/PlaceInput.tsx` | Debounced (`300ms`) `/api/geocode/` autocomplete input that stores selected `{ label, lat, lon }` coordinates and clears coordinates on manual edits. |
| `components/RouteCards.tsx` | Displays ranked route cards, stacked risk-mile distribution bar, per-level mile tiles, average risk, and recommendation reasons; clicking a card syncs map selection. |
| `lib/riskSegments.ts` | Splits the selected route `LineString` at checkpoint midpoints into per-checkpoint colored GeoJSON segments. |
| `components/MapCanvas.tsx` | Configures `maplibregl.setWorkerUrl(...)` for Vite, renders the OpenFreeMap basemap, corridor heatmap + interactive hover dots, alternate/selected route layers, checkpoints, `A`/`B` origin/destination pins, route pills, and click popups. |
| `components/HeatmapControls.tsx` | Floating 0–48h forecast timeline bar with shadcn `Slider`, Play/Pause animation, frame timestamp, peak corridor risk badge, live max wind/precip readout, and heatmap visibility toggle. |
