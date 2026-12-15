"""Pure-Python helpers to interpret OSM tags (no Spark needed, easy to test).

They are wrapped as Spark UDFs or SQL ``CASE`` expressions in later layers.
"""

from __future__ import annotations

from collections.abc import Mapping

#: Thematic categories used by the gold layer. Order matters: first match wins.
CATEGORY_RULES: tuple[tuple[str, str, frozenset[str] | None], ...] = (
    # (category, key, accepted values or None for "any value")
    ("health", "amenity", frozenset({"hospital", "clinic", "doctors", "dentist", "pharmacy"})),
    ("health", "healthcare", None),
    ("education", "amenity", frozenset({"school", "university", "college", "kindergarten"})),
    ("public_safety", "amenity", frozenset({"police", "fire_station"})),
    ("transport", "public_transport", None),
    ("transport", "railway", frozenset({"station", "halt", "tram_stop", "subway_entrance"})),
    ("transport", "highway", frozenset({"bus_stop"})),
    ("road", "highway", None),
    ("water", "waterway", None),
    ("water", "natural", frozenset({"water"})),
    ("boundary", "boundary", None),
    ("building", "building", None),
    ("landuse", "landuse", None),
)

#: Keys that make a closed way an area (polygon) rather than a closed line.
AREA_KEYS: frozenset[str] = frozenset(
    {"building", "landuse", "amenity", "leisure", "natural", "place", "boundary", "area"}
)


def classify(tags: Mapping[str, str] | None) -> str | None:
    """Return the thematic category of an OSM element, or ``None``.

    >>> classify({"amenity": "hospital", "name": "Hospital das Clinicas"})
    'health'
    >>> classify({"highway": "residential"})
    'road'
    """
    if not tags:
        return None
    for category, key, values in CATEGORY_RULES:
        value = tags.get(key)
        if value is None or value == "no":
            continue
        if values is None or value in values:
            return category
    return None


def is_area(tags: Mapping[str, str] | None, is_closed: bool) -> bool:
    """Whether a way should be built as a polygon (OSM area heuristic)."""
    if not is_closed or not tags:
        return False
    if tags.get("area") == "no":
        return False
    if tags.get("area") == "yes":
        return True
    if "highway" in tags or "barrier" in tags:
        return False
    return any(k in tags for k in AREA_KEYS)
