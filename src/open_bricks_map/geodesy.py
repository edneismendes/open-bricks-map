"""Pure-Python geodesic helpers (no GIS dependency, runs anywhere).

Areas use the spherical-excess approximation on the WGS84 equatorial radius
(same method as Turf.js / OpenLayers ``getArea``): error well under 0.5% for
municipal-size polygons, good enough for densities and rankings.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

EARTH_RADIUS_M = 6_378_137.0

Ring = Sequence[Sequence[float]]


def ring_area_m2(ring: Ring) -> float:
    """Unsigned area of a closed lon/lat ring, in square metres."""
    n = len(ring)
    if n < 4:
        return 0.0
    total = 0.0
    for i in range(n - 1):
        lon1, lat1 = ring[i][0], ring[i][1]
        lon2, lat2 = ring[i + 1][0], ring[i + 1][1]
        total += math.radians(lon2 - lon1) * (
            2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2))
        )
    return abs(total * EARTH_RADIUS_M**2 / 2.0)


def polygon_area_m2(rings: Sequence[Ring]) -> float:
    """Outer ring minus holes."""
    if not rings:
        return 0.0
    return max(ring_area_m2(rings[0]) - sum(ring_area_m2(r) for r in rings[1:]), 0.0)


def geojson_area_km2(geometry: Mapping[str, Any]) -> float:
    """Area of a GeoJSON Polygon or MultiPolygon in km²."""
    kind = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if kind == "Polygon":
        area = polygon_area_m2(coords)
    elif kind == "MultiPolygon":
        area = sum(polygon_area_m2(p) for p in coords)
    else:
        raise ValueError(f"Unsupported geometry type for area: {kind!r}")
    return area / 1_000_000.0
