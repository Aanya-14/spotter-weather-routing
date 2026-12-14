# Spotter – Weather-Aware Truck Routing

A full-stack commercial freight routing application that evaluates up to three truck-compliant routes against **ETA-timed weather forecasts** and **cargo-load wind thresholds**, recommending the safest route while accounting for travel time.

- **Live Application:** https://spotter-weather-routing-three.vercel.app/
- **Backend Health Endpoint:** https://spotter-weather-routing-api-sage.vercel.app/api/health/
- **GitHub Repository:** https://github.com/Aanya-14/spotter-weather-routing

---

## Problem Statement & Objectives

Commercial freight dispatches often rely solely on shortest travel time or distance, leaving heavy vehicles exposed to severe crosswinds, heavy rain, or snowstorms hours into a trip. Weather at departure time does not reflect conditions a truck will encounter hundreds of miles down the highway.

**Objectives:**
1. Generate up to **3 truck-compliant alternative routes** between an origin and destination using commercial truck routing constraints.
2. Sample weather checkpoints every **10, 25, or 50 miles** and fetch hourly forecasts matched to each checkpoint's **estimated arrival time (ETA)** in the origin's local timezone.
3. Classify hazard severity across **wind**, **rain**, **snow**, and **cargo load weight**, aggregating risk strictly by **segment distance (miles)** rather than raw checkpoint counts.
4. Recommend the safest navigable route using a deterministic safety-first priority order while transparently flagging unsafe (`NO_TRAVEL`) or partially forecast-covered trips.
5. Visualize route alternatives, checkpoints, ETAs, and a **0–48-hour corridor weather heatmap** on an interactive map.

---

## Key Features

- **Three Alternative Truck Routes:** Uses TomTom Routing API (`travelMode=truck`, `vehicleCommercial=true`, `maxAlternatives=2`, `alternativeType=anyRoute`, `departAt`). Optional `gross_vehicle_weight_lb` is converted to kilograms (`vehicleWeight`) only when explicitly supplied—never silently assuming a tare weight.
- **Configurable Weather Checkpoints (10, 25, 50 Miles):** Samples origin, interval markers, and destination along each route's polyline geometry, interpolating checkpoint ETAs from TomTom `guidance_offsets` (with distance-proportional fallback).
- **Origin-Timezone Awareness:** Resolves the origin's IANA timezone via TomTom Search (`timeZone=iana`) with an Open-Meteo `timezone=auto` fallback for coordinates-only requests. Naive `datetime-local` departures from React are localized via Python `zoneinfo.ZoneInfo` on the backend and converted to UTC for TomTom and Open-Meteo (explicitly offset timestamps are preserved as-is). All route, checkpoint, and slider ETAs are displayed in `origin_timezone`.
- **Weather & Cargo-Load Risk Classification:** Evaluates hourly wind (`mph`), liquid rain (`in/hr`), snowfall (`in/hr`), and `cargo_load_weight_lb` at every checkpoint against exact thresholds.
- **Distance-Weighted Route Risk Aggregation:** Assigns each checkpoint midpoint-partitioned `segment_start_mile`, `segment_end_mile`, and `segment_miles` bounds so segment spans sum exactly to `total_miles`, computing `low_miles`, `moderate_miles`, `high_miles`, `severe_miles`, `no_travel_miles`, `uncovered_miles`, and distance-weighted `average_risk`.
- **Best-Route Recommendation & Safeguards:** Excludes `NO_TRAVEL` routes from recommendation, prefers routes with complete forecast coverage (marking incomplete fallback picks as `PROVISIONAL_RECOMMENDATION`), and ranks eligible routes strictly by:
  1. Fewest **Severe** miles
  2. Fewest **High** miles
  3. Lowest distance-weighted **average risk**
  4. Shortest **travel time**
- **Interactive Map & Route-Specific 0–48h Heatmap:** Built with React + Leaflet (`react-leaflet`), featuring color-coded route polylines, clickable checkpoint pins and table rows (showing midpoint ranges such as `825–875 mi`), and a `0–48h` forecast slider anchored to `departure_time_utc` floored to the hour. Uses non-additive geographic `L.circle` corridor cells (`17,500 m` radius) with within-tier opacity modulation, `1.5px` darker borders on `Moderate`+ cells, per-point availability tracking (`partial` / `unavailable_count`), and live hourly peak metrics.

---

## Architecture & Repository Structure

```text
Spotter-weather-routing/
├── backend/                          # Python Django + DRF REST API
│   ├── manage.py
│   ├── requirements.txt
│   ├── .python-version               # 3.12 (Vercel native Python runtime)
│   ├── .env.example
│   ├── config/
│   │   ├── settings.py               # Env-driven security, CORS, CSRF, HTTPS settings
│   │   ├── urls.py
│   │   └── wsgi.py                   # Standard WSGI entry point (application)
│   └── routing/
│       ├── urls.py                   # /api/health/, /api/geocode/, /api/routes/analyze/
│       ├── serializers.py            # Input & naive/aware departure validation
│       ├── views.py                  # Request orchestration & horizon pre-validation
│       ├── thresholds.py             # Wind, rain, snow & cargo-load rule functions
│       ├── tests.py                  # 21 unit & integration tests
│       └── services/
│           ├── geocoding.py          # TomTom Fuzzy Search + IANA timezone lookup
│           ├── truck_routing.py      # TomTom commercial truck routing + alternatives
│           ├── checkpoints.py        # Polyline sampling, midpoint bounds & ETA math
│           ├── weather.py            # Open-Meteo 16-day batch client & unit checks
│           ├── heatmap.py            # Route-specific corridor sampling & 0–48h frames
│           ├── risk_engine.py        # Checkpoint scoring, mileage aggregation & ranking
│           └── exceptions.py         # Structured HTTP service exceptions
└── frontend/                         # React + Vite SPA
    ├── package.json
    ├── vite.config.js                # Dev server (:5173) + /api proxy
    ├── .env.example
    └── src/
        ├── App.jsx
        ├── api/client.js             # Axios client (VITE_API_BASE_URL || '/api', 60s timeout)
        ├── utils/riskColors.js       # Risk palette, duration & origin-TZ formatting
        └── components/
            ├── RouteForm.jsx         # Autocomplete, departure, cargo/GVW, interval
            ├── RouteSummaryList.jsx  # Recommendation banner & route comparison cards
            ├── RouteMap.jsx          # Interactive Leaflet polylines & checkpoint pins
            ├── HeatmapLayer.jsx      # Non-additive corridor risk overlay & tooltips
            ├── ForecastSlider.jsx    # 0–48h forecast scrubber & live hourly metrics
            └── CheckpointDrawer.jsx  # Checkpoint table with midpoint segment ranges
```

---

## Tech Stack

| Layer | Technology & Verified Versions |
| :--- | :--- |
| **Frontend** | React (`^18.3.1`), React DOM (`^18.3.1`), Vite (`^6.0.7`), Axios (`^1.7.9`), Leaflet (`^1.9.4`), React Leaflet (`^4.2.1`) *(note: `leaflet.heat` `^0.2.0` remains listed in `frontend/package.json` though `HeatmapLayer.jsx` renders with native Leaflet `L.circle`)* |
| **Backend** | Python `3.12+` (tested on `3.14.7`; `.python-version` `3.12` on Vercel), Django (`>=5.1,<6.1`; tested `6.0.11`), Django REST Framework (`>=3.15,<4.0`; `3.18.3`), `django-cors-headers` (`>=4.4,<5.0`; `4.9.0`), `requests` (`>=2.32,<3.0`; `2.34.2`), `python-dotenv` (`>=1.0,<2.0`; `1.2.4`), Gunicorn (`27.0.1`, for Linux WSGI hosts) |
| **Routing & Geocoding** | TomTom Routing API v1 (`calculateRoute`) & TomTom Search API v2 |
| **Weather & Heatmap Data** | Open-Meteo Forecast API (`forecast_days=16`, batched coordinates) |
| **Hosting** | Vercel (two independent projects: Frontend Vite SPA & Backend native Django) |

---

## Weather Risk, Forecast Coverage & Recommendation Rules

### Checkpoint Hazard Thresholds

| Hazard | Low (1) | Moderate (2) | High (3) | Severe (4) | No Travel (5) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Wind (`mph`)** | `< 25` | `25` to `< 35` | `35` to `< 45` | `45` to `< 55` | `>= 55` |
| **Rain (`in/hr`)** | `< 0.10` | `0.10` to `0.25` | `> 0.25` to `0.50` | `> 0.50` to `1.00` | `> 1.00` |
| **Snow (`in/hr`)** | `< 0.5` | `0.5` to `1.0` | `> 1.0` to `2.0` | `> 2.0` to `3.0` | `> 3.0` |

### Open-Meteo Unit Handling
- Requests `hourly=rain,snowfall,precipitation,wind_speed_10m,temperature_2m` with `wind_speed_unit=mph`, `precipitation_unit=inch`, `temperature_unit=fahrenheit`, `forecast_days=16`, and `timezone=UTC` (with defensive Python fallback conversions if metric units are returned).
- Evaluates liquid `rain` (not total `precipitation`) against rain thresholds so snow water equivalent is not double-counted as rain; Open-Meteo `snowfall` (default `cm/hr`) is converted to `inches/hour`.

### Cargo-Load Escalation Rules (`cargo_load_weight_lb`)
- **Wind `>= 55 mph`:** `No Travel` for any load.
- **`45 <= wind < 55 mph` and cargo `> 30,000 lb`:** Escalates to `No Travel`.
- **`35 <= wind < 45 mph` and cargo `> 40,000 lb`:** Escalates to `Severe`.

### Route Safety Statuses & Forecast-Coverage Safeguards
- **`SAFE`:** Every checkpoint is `Low` risk and `forecast_coverage_complete` is `true`.
- **`CAUTION`:** Zero `No Travel` checkpoints, with at least one `Moderate`, `High`, `Severe`, or `UNAVAILABLE` checkpoint.
- **`NO_TRAVEL`:** One or more checkpoints trigger `No Travel` (`no_travel_miles > 0`). Excluded from recommendation; if every route is `NO_TRAVEL`, `recommendation_status` is `"ALL_ROUTES_UNSAFE"` and `recommended_route_id` is `null`.
- **Forecast Window Validation:** Departure times outside Open-Meteo's actual `hourly.time` horizon fail fast with `400 Bad Request` **before** calling TomTom routing or running route risk analysis.
- **Partial Forecast Coverage:** When departure is valid but later checkpoint ETAs extend past Open-Meteo's horizon (or values are missing/`null`), those checkpoints are marked `weather_available: false` and `risk_status: "UNAVAILABLE"` (`risk_score: null`)—never coerced to `0` or `Low`. Complete-coverage routes are preferred over incomplete routes; if all navigable routes are incomplete, the top pick is labeled `PROVISIONAL_RECOMMENDATION` (`is_provisional: true`).

---

## API Endpoints

### `GET /api/health/`
Returns `{"status": "ok", "tomtom_configured": true|false}`. Pass `?check_external=1` to also probe Open-Meteo and TomTom reachability.

### `GET /api/geocode/?q=<query>&limit=5`
Address autocomplete backed by TomTom Search (`limit` clamped to `1..10`, queries `< 2` chars return `{"results": []}`). Returns:
```json
{
  "results": [
    {
      "label": "Chicago, IL",
      "lat": 41.883229,
      "lon": -87.632398,
      "country": "US",
      "admin_area": "IL",
      "timezone": "America/Chicago"
    }
  ]
}
```

### `POST /api/routes/analyze/`
**Request JSON:**
- `origin` *(required)*: Address string or `{"lat": number, "lon": number, "label"?: string, "timezone"?: string}`
- `destination` *(required)*: Address string or `{"lat": number, "lon": number, "label"?: string, "timezone"?: string}`
- `departure_time` *(required)*: ISO-8601 datetime string (naive strings like `"2026-12-15T08:00"` are interpreted in `origin_timezone`; explicit offsets like `"Z"` or `"-05:00"` are preserved)
- `cargo_load_weight_lb` *(required)*: Number `>= 0`
- `gross_vehicle_weight_lb` *(optional)*: Number `>= cargo_load_weight_lb`
- `checkpoint_interval_miles` *(optional, default `25`)*: `10`, `25`, or `50`

**Response JSON (top-level summary):**
- `origin`, `destination`, `origin_timezone`, `departure_time_utc`, `forecast_window_utc` (`start`, `end`)
- `cargo_load_weight_lb`, `gross_vehicle_weight_lb`, `gross_weight_applied`, `checkpoint_interval_miles`
- `recommendation_status` (`"RECOMMENDED"` | `"PROVISIONAL_RECOMMENDATION"` | `"ALL_ROUTES_UNSAFE"`), `recommended_route_id`, `is_provisional`, `recommendation_reason`
- `routes[]`: Each route includes `route_id`, `name`, `total_miles`, `travel_time_seconds`, `arrival_time_utc`, `safety_status`, `forecast_coverage_complete`, `covered_miles`, `uncovered_miles`, `low_miles`, `moderate_miles`, `high_miles`, `severe_miles`, `no_travel_miles`, `average_risk`, `is_recommended`, `is_provisional`, `checkpoints[]` (with `mile_marker`, `segment_start_mile`, `segment_end_mile`, `segment_miles`, `eta_utc`, `weather_available`, `wind_mph`, `rain_in_hr`, `snow_in_hr`, `risk_status`, `risk_score`, `triggered_by`), and `heatmap` (`reference_time_utc`, `horizon_hours`, `sample_count`, `frames[]`).

---

## Local Development Setup

### Prerequisites
- Python `3.12+`
- Node.js `18+` and npm
- A free [TomTom Developer API key](https://developer.tomtom.com/) with **Search API** and **Routing API** enabled (Open-Meteo requires no API key for non-commercial use)

### 1. Backend (`backend/`)

**macOS / Linux (bash):**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Add your TOMTOM_API_KEY
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # Add your TOMTOM_API_KEY
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```
*(If PowerShell script execution is enabled, you may activate with `.\.venv\Scripts\Activate.ps1`; otherwise invoking `.\.venv\Scripts\python.exe` directly avoids `PSSecurityException`.)*

### 2. Frontend (`frontend/`)

**macOS / Linux (bash):**
```bash
cd frontend
npm install
npm run dev
```

**Windows (PowerShell):**
```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to `http://127.0.0.1:8000` via [`frontend/vite.config.js`](frontend/vite.config.js).

---

## Running Tests & Production Build

**Backend system check and test suite (21 tests; external TomTom and Open-Meteo calls mocked):**
- **macOS / Linux:**
  ```bash
  cd backend
  python manage.py check
  python manage.py test routing --verbosity=2
  ```
- **Windows (PowerShell):**
  ```powershell
  backend\.venv\Scripts\python.exe backend\manage.py check
  backend\.venv\Scripts\python.exe backend\manage.py test routing --verbosity=2
  ```

**Frontend production build:**
- **macOS / Linux:** `cd frontend && npm run build`
- **Windows (PowerShell):** `cd frontend; npm.cmd run build`

---

## Deployment Notes (Vercel)

The application is deployed as **two independent Vercel projects** connected to the same GitHub repository:

### 1. Backend Project (`Root Directory: backend`)
- Uses Vercel's native zero-configuration Django support via [`backend/.python-version`](backend/.python-version) (`3.12`) and [`backend/config/wsgi.py`](backend/config/wsgi.py) (`application`), with no `vercel.json` catch-all override needed.
- **Required Backend Environment Variables** (see [`backend/.env.example`](backend/.env.example)):
  - `TOMTOM_API_KEY`: Your TomTom API key
  - `DJANGO_DEBUG`: `False` *(also defaults to `False` when omitted)*
  - `DJANGO_SECRET_KEY`: Unique random production secret (raises `ImproperlyConfigured` if missing/default when `DEBUG=False`)
  - `ALLOWED_HOSTS`: `<your-backend>.vercel.app` *(comma-separated)*
  - `CORS_ALLOWED_ORIGINS`: `https://<your-frontend>.vercel.app` *(comma-separated, exact origin without trailing slash)*
  - `CSRF_TRUSTED_ORIGINS`: `https://<your-backend>.vercel.app,https://<your-frontend>.vercel.app`
  - `DJANGO_BEHIND_TLS_PROXY`: `True` *(required on Vercel so `X-Forwarded-Proto: https` prevents `SECURE_SSL_REDIRECT` loops)*
  - Optional overrides when `DJANGO_DEBUG=False`: `DJANGO_SECURE_SSL_REDIRECT` (`True`), `DJANGO_SECURE_HSTS_SECONDS` (`31536000`), `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` (`True`), `DJANGO_SECURE_HSTS_PRELOAD` (`False`).
- **Serverless & Alternative Host Notes:**
  - Vercel invokes `config.wsgi:application` directly; `gunicorn==27.0.1` in [`backend/requirements.txt`](backend/requirements.txt) is unused by Vercel and kept for Linux/Docker WSGI deployments (`gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 60`; Gunicorn does not run natively on Windows).
  - Vercel's runtime filesystem is read-only (`/tmp` is ephemeral). All `/api/` endpoints are stateless and make no database writes; `/admin/` or future persistence would require external PostgreSQL. `LocMemCache` is per-instance and resets on cold starts.
  - Open-Meteo's public endpoint (`api.open-meteo.com`) is free for non-commercial use; commercial production workloads require an Open-Meteo commercial plan.

### 2. Frontend Project (`Root Directory: frontend`)
- **Framework Preset:** `Vite` | **Build Command:** `npm run build` | **Output Directory:** `dist`
- **Required Frontend Environment Variable** (see [`frontend/.env.example`](frontend/.env.example)):
  - `VITE_API_BASE_URL`: `https://spotter-weather-routing-api-sage.vercel.app/api` *(or your deployed backend `/api` URL)*
