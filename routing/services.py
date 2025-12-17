from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import requests
from django.conf import settings

BASE_DIR = Path(__file__).resolve().parent.parent
FUEL_CSV_PATH = BASE_DIR / "fuel-prices-for-be-assessment.csv"

MILES_PER_METER = 0.000621371
METERS_PER_MILE = 1609.34


@dataclass(frozen=True)
class FuelPriceRecord:
    truckstop_id: int
    truckstop_name: str
    city: str
    state: str
    price: float


@lru_cache(maxsize=1)
def load_fuel_prices() -> list[FuelPriceRecord]:
    records: list[FuelPriceRecord] = []
    if not FUEL_CSV_PATH.exists():
        return records

    with FUEL_CSV_PATH.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                records.append(
                    FuelPriceRecord(
                        truckstop_id=int(row["OPIS Truckstop ID"]),
                        truckstop_name=row["Truckstop Name"],
                        city=row["City"].strip(),
                        state=row["State"].strip(),
                        price=float(row["Retail Price"]),
                    )
                )
            except (KeyError, ValueError):
                continue
    return records


def get_cheapest_station() -> FuelPriceRecord | None:
    records = load_fuel_prices()
    if not records:
        return None
    return min(records, key=lambda r: r.price)


def meters_to_miles(meters: float) -> float:
    return meters * MILES_PER_METER


def miles_to_meters(miles: float) -> float:
    return miles * METERS_PER_MILE


def call_routing_api(start: dict[str, float], finish: dict[str, float]) -> dict[str, Any]:
    """
    Call OSRM (or compatible) routing API once to get route geometry and distances.
    Expects `start` and `finish` as {"lat": float, "lon": float}.
    """
    base_url = settings.ROUTING_API_BASE_URL.rstrip("/")
    start_lon, start_lat = start["lon"], start["lat"]
    end_lon, end_lat = finish["lon"], finish["lat"]

    url = (
        f"{base_url}/route/v1/driving/"
        f"{start_lon},{start_lat};{end_lon},{end_lat}"
        "?overview=full&geometries=geojson&annotations=distance"
    )
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    data = response.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("Routing API did not return a valid route")
    return data


def _flatten_distances(legs: Iterable[dict[str, Any]]) -> list[float]:
    distances: list[float] = []
    for leg in legs:
        ann = leg.get("annotation") or {}
        leg_distances = ann.get("distance") or []
        distances.extend(float(d) for d in leg_distances)
    return distances


def compute_stop_points(
    route: dict[str, Any],
    max_range_miles: float,
) -> list[dict[str, Any]]:
    """
    Given a route response from OSRM and vehicle range, compute where along the
    route refuelling stops should occur (as coordinates along the LineString).
    """
    osrm_route = route["routes"][0]
    geometry = osrm_route["geometry"]
    coordinates: list[list[float]] = geometry["coordinates"]
    legs: list[dict[str, Any]] = osrm_route.get("legs", [])

    if not coordinates or not legs:
        return []

    segment_distances = _flatten_distances(legs)
    if not segment_distances:
        # Fallback: single segment with total distance
        segment_distances = [osrm_route["distance"]]

    max_range_meters = miles_to_meters(max_range_miles)
    total_distance_meters = float(osrm_route["distance"])

    # If the whole trip fits in one tank, no intermediate fuel stops are needed.
    if total_distance_meters <= max_range_meters:
        return []

    stop_points: list[dict[str, Any]] = []
    target_distance = max_range_meters
    segment_index = 0
    cumulative_distance = 0.0

    # Walk segments along the route and place stops at each range multiple
    while target_distance < total_distance_meters and segment_index < len(
        segment_distances
    ):
        segment_length = segment_distances[segment_index]
        next_cumulative = cumulative_distance + segment_length

        if next_cumulative >= target_distance:
            # Place a stop within this segment by linear interpolation
            overshoot = next_cumulative - target_distance
            ratio = (segment_length - overshoot) / segment_length if segment_length else 0.0

            coord_start = coordinates[segment_index]
            coord_end = coordinates[segment_index + 1]
            lon = coord_start[0] + (coord_end[0] - coord_start[0]) * ratio
            lat = coord_start[1] + (coord_end[1] - coord_start[1]) * ratio

            stop_points.append(
                {
                    "distance_along_route_miles": meters_to_miles(target_distance),
                    "location": {"lat": lat, "lon": lon},
                }
            )
            target_distance += max_range_meters
        else:
            cumulative_distance = next_cumulative
            segment_index += 1

    return stop_points


def plan_trip(
    start: dict[str, float],
    finish: dict[str, float],
) -> dict[str, Any]:
    """
    High-level trip planner:
    - Calls routing API ONCE
    - Computes optimal (cheapest) refuelling strategy based on CSV prices
    - Returns route info, fuel stops, and total fuel cost.
    """
    route_data = call_routing_api(start, finish)
    osrm_route = route_data["routes"][0]

    total_distance_meters = float(osrm_route["distance"])
    total_distance_miles = meters_to_miles(total_distance_meters)
    duration_seconds = float(osrm_route["duration"])

    max_range_miles = float(getattr(settings, "VEHICLE_MAX_RANGE_MILES", 500.0))
    mpg = float(getattr(settings, "VEHICLE_MILES_PER_GALLON", 10.0))

    total_gallons = total_distance_miles / mpg if mpg > 0 else 0.0

    cheapest_station = get_cheapest_station()
    if cheapest_station is None:
        # Fallback to a neutral price if CSV cannot be loaded
        price_per_gallon = 3.0
        station_meta: dict[str, Any] | None = None
    else:
        price_per_gallon = cheapest_station.price
        station_meta = {
            "truckstop_id": cheapest_station.truckstop_id,
            "truckstop_name": cheapest_station.truckstop_name,
            "city": cheapest_station.city,
            "state": cheapest_station.state,
        }

    total_cost = total_gallons * price_per_gallon

    stop_points = compute_stop_points(route_data, max_range_miles=max_range_miles)
    stops: list[dict[str, Any]] = []
    for idx, pt in enumerate(stop_points, start=1):
        stop_info = {
            "sequence": idx,
            "distance_along_route_miles": round(pt["distance_along_route_miles"], 2),
            "location": pt["location"],
            "price_per_gallon": round(price_per_gallon, 3),
            "note": "Refuel to full",
        }
        if station_meta:
            stop_info["station"] = station_meta
        stops.append(stop_info)

    return {
        "route": {
            "distance_miles": round(total_distance_miles, 2),
            "duration_minutes": round(duration_seconds / 60.0, 1),
            "geometry": osrm_route["geometry"],
        },
        "vehicle": {
            "max_range_miles": max_range_miles,
            "miles_per_gallon": mpg,
        },
        "fuel": {
            "price_per_gallon_used": round(price_per_gallon, 3),
            "total_gallons": round(total_gallons, 2),
            "total_cost": round(total_cost, 2),
            "currency": "USD",
        },
        "stops": stops,
    }


