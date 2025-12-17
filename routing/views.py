from __future__ import annotations

import json
from typing import Any

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .services import plan_trip


def _json_error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


def _parse_location(data: dict[str, Any], key: str) -> dict[str, float] | None:
    value = data.get(key)
    if not isinstance(value, dict):
        return None
    try:
        lat = float(value["lat"])
        lon = float(value["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    return {"lat": lat, "lon": lon}


@csrf_exempt
def plan_route(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return _json_error("Only POST is allowed", status=405)

    try:
        body_data = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return _json_error("Invalid JSON payload", status=400)

    start = _parse_location(body_data, "start")
    finish = _parse_location(body_data, "finish")
    if start is None or finish is None:
        return _json_error(
            "Request body must contain 'start' and 'finish' objects with 'lat' and 'lon'",
            status=400,
        )

    try:
        result = plan_trip(start=start, finish=finish)
    except Exception as exc:  # noqa: BLE001
        return _json_error(f"Failed to plan route: {exc}", status=502)

    return JsonResponse(result, status=200)


