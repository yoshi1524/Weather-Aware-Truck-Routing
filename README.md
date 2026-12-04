# Weather-Aware Truck Routing

A React + Django web application that evaluates 3 drivable truck route options against checkpoint ETAs, weather forecasts, and load-weight wind restrictions, and displays a 0–48 hour weather heatmap along the trip corridor.

## Stack

- **Backend:** Django 5, WhiteNoise, `requests`
- **Frontend:** React 19, TypeScript, Vite, MapLibre GL JS (3D perspective, 3D buildings, WebGL corridor heatmap, live GPS driver tracking)
- **External APIs (no API keys required):**
  - Geocoding: Nominatim (OpenStreetMap) with Photon fallback
  - Routing: OSRM (`router.project-osrm.org`)
  - Weather Forecast: Open-Meteo Forecast API

## Risk & Load Rules

Each checkpoint along a route (sampled every **10 / 25 / 50 miles** at the truck's estimated arrival time) is classified by the worst condition across wind, rain, and snow:

| Condition | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | `< 25` | `25–34` | `35–44` | `45–54` | `≥ 55` |
| Rain (in/hr) | `< 0.10` | `0.10–0.25` | `0.25–0.50` | `0.50–1.00` | `> 1.00` |
| Snow (in/hr) | `< 0.5` | `0.5–1.0` | `1.0–2.0` | `2.0–3.0` | `> 3.0` |

**Load-weight wind overrides:**
- `≥ 55 mph` → **No Travel** for any load
- `45–54 mph` + `> 30,000 lb` → **No Travel**
- `35–44 mph` + `> 40,000 lb` → **Severe**

## Route Recommendation Logic

Checkpoint intervals are partitioned by midpoint Voronoi segments so segment miles sum exactly to total route distance. Routes are ranked in priority order:

1. Avoid **No Travel** miles
2. Fewest **Severe** miles
3. Fewest **High** miles
4. Lowest distance-weighted **average risk** (`Low=1` … `No Travel=5`)
5. Shortest **travel time**

## Local Development

### 1. Backend (Django)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver 8000
```

### 2. Frontend (React + Vite)

```bash
cd frontend
npm install
# Optional: set VITE_CARTO_API_KEY in frontend/.env for CARTO Voyager basemaps
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

### 3. Tests & Build

```bash
# Backend unit & API tests (from backend/)
python manage.py test routing -v 2

# Frontend typecheck & production build
cd frontend && npm run build
```

## API Endpoints

- `GET /api/health/` — Health check
- `GET /api/geocode/?q=<query>` — Place/address autocomplete
- `POST /api/routes/analyze/` — Generate 3 routes, sample checkpoint weather at ETA, score risk, and return a 49-frame (0–48h) corridor heatmap

Example `POST /api/routes/analyze/` payload:

```json
{
  "origin": "Chicago, IL",
  "destination": "Denver, CO",
  "departure_time": "2026-12-04T14:00:00Z",
  "load_weight_lb": 42000,
  "interval_miles": 25
}
```

## Hosting

A multi-stage `Dockerfile` is included at the repository root. It builds `frontend/dist`, collects static assets, and serves both the React SPA and Django API on port `8000` (or `$PORT`) via `gunicorn` + `whitenoise`.

Environment variables for production:
- `DJANGO_SECRET_KEY` — Secret key string
- `DJANGO_DEBUG=false`
- `DJANGO_ALLOWED_HOSTS` — Comma-separated hostnames (e.g. `your-app.onrender.com`)
