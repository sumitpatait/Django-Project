## Route & Fuel Planning API (Django)

This project is a small Django API that:

- Takes a **start** and **finish** location within the USA (latitude/longitude).
- Calls a free routing API (OSRM public demo server) **once** to get the driving route.
- Uses the provided `fuel-prices-for-be-assessment.csv` to find the **cheapest fuel price**.
- Assumes a vehicle with:
  - **Maximum range**: 500 miles
  - **Fuel economy**: 10 miles per gallon
- Returns:
  - A **map route geometry** (GeoJSON LineString) you can display on a map.
  - **Optimal fuel-up locations along the route** (placed at each 500-mile interval, when needed).
  - **Total fuel cost** for the trip based on the cheapest price in the CSV.

### Tech stack

- Django 5 (latest stable)
- Standard Django views returning JSON (no extra frameworks)
- `requests` to call the OSRM routing service

---

### Setup

From the project root (`DJANGo`):

```bash
python -m venv .venv
.venv\Scripts\activate  # on Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

The API will be available at:

- `http://127.0.0.1:8000/api/plan-route/`

---

### Request format (for Postman)

**Method**: `POST`  
**URL**: `http://127.0.0.1:8000/api/plan-route/`  
**Headers**:

- `Content-Type: application/json`

**Body (raw JSON)**:

```json
{
  "start": { "lat": 37.7749, "lon": -122.4194 },
  "finish": { "lat": 34.0522, "lon": -118.2437 }
}
```

All coordinates must be valid WGS84 lat/lon in the USA; the OSRM demo service computes the driving route between them.

---

### Response format (example shape)

```json
{
  "route": {
    "distance_miles": 381.52,
    "duration_minutes": 356.7,
    "geometry": {
      "type": "LineString",
      "coordinates": [
        [-122.4194, 37.7749],
        ...
      ]
    }
  },
  "vehicle": {
    "max_range_miles": 500.0,
    "miles_per_gallon": 10.0
  },
  "fuel": {
    "price_per_gallon_used": 2.899,
    "total_gallons": 38.15,
    "total_cost": 110.59,
    "currency": "USD"
  },
  "stops": [
    {
      "sequence": 1,
      "distance_along_route_miles": 500.0,
      "location": { "lat": 36.1234, "lon": -120.5678 },
      "price_per_gallon": 2.899,
      "note": "Refuel to full",
      "station": {
        "truckstop_id": 36,
        "truckstop_name": "SHENANDOAH TRUCK CENTER",
        "city": "Mount Jackson",
        "state": "VA"
      }
    }
  ]
}
```

Notes:

- The **route geometry** is a standard GeoJSON LineString; you can plug it into most map libraries (Leaflet, Mapbox, etc).
- **Fuel stops**:
  - Are placed along the route where the 500-mile range is exceeded (interpolated from the OSRM geometry).
  - Always use the **cheapest price** found in `fuel-prices-for-be-assessment.csv`, which is optimal from a purely cost perspective.
  - The station metadata (name, city, state) comes from the CSV, while the exact coordinates are taken from the route.

---

### Design decisions and assumptions

- **Single routing call**: Each request makes exactly one call to the OSRM `/route` endpoint and uses its geometry + per-segment distances to:
  - Compute total distance and duration.
  - Place fuel stops along the route without any extra API calls.
- **Fuel prices CSV**:
  - Loaded once on first use and cached in memory for fast responses.
  - We extract `OPIS Truckstop ID`, `Truckstop Name`, `City`, `State`, and `Retail Price`.
  - We use the **single cheapest `Retail Price`** in the file as the optimal fuel price.
- Because the CSV does **not contain lat/lon coordinates**, we:
  - Use its prices and station metadata.
  - Place stops at real coordinates **along the computed route** based on distance, not the CSV address text.

This keeps the API fast, uses **one routing API call per request**, and focuses on cost-effective fueling based on the provided price data.


"# Django-Project" 
"# Django-Project" 
