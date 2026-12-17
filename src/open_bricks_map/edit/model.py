"""Editing model in the OpenStreetMap style: nodes, ways, relations and changes.

Pure Python (no database, no Spark), so the rules are easy to test and reuse in the web app.

An upload is a list of :class:`Change` objects, like an OSM ``osmChange`` document:

* ``create`` uses a negative placeholder id (``-1``, ``-2``...). Later changes in the same upload
  may reference it, and the store answers with the definitive id.
* ``modify`` and ``delete`` use the real id plus the version the editor last saw
  (optimistic concurrency: a different current version is a conflict).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from open_bricks_map.osm.tags import is_area

ElementType = Literal["node", "way", "relation"]
Action = Literal["create", "modify", "delete"]

ELEMENT_TYPES: tuple[ElementType, ...] = ("node", "way", "relation")
ACTIONS: tuple[Action, ...] = ("create", "modify", "delete")

#: Limits from the OSM API 0.6, kept so data can round-trip to OSM tools.
MAX_WAY_NODES = 2000
MAX_RELATION_MEMBERS = 32000
MAX_TAG_LENGTH = 255
MAX_CHANGES_PER_UPLOAD = 10000

#: One-letter codes used in the database for relation members.
MEMBER_CODES: dict[ElementType, str] = {"node": "n", "way": "w", "relation": "r"}


def _tags(value: Mapping[str, str] | None) -> dict[str, str]:
    return dict(value or {})


@dataclass(frozen=True)
class Node:
    id: int
    lat: float = 0.0
    lon: float = 0.0
    tags: dict[str, str] = field(default_factory=dict)
    version: int | None = None

    type: ElementType = field(default="node", init=False)


@dataclass(frozen=True)
class Way:
    id: int
    node_ids: tuple[int, ...] = ()
    tags: dict[str, str] = field(default_factory=dict)
    version: int | None = None

    type: ElementType = field(default="way", init=False)

    @property
    def is_closed(self) -> bool:
        return len(self.node_ids) >= 4 and self.node_ids[0] == self.node_ids[-1]

    @property
    def is_area(self) -> bool:
        """Whether this way is drawn as a polygon (OSM area heuristic)."""
        return is_area(self.tags, self.is_closed)


@dataclass(frozen=True)
class Member:
    type: ElementType
    ref: int
    role: str = ""


@dataclass(frozen=True)
class Relation:
    id: int
    members: tuple[Member, ...] = ()
    tags: dict[str, str] = field(default_factory=dict)
    version: int | None = None

    type: ElementType = field(default="relation", init=False)


Element = Node | Way | Relation


@dataclass(frozen=True)
class Change:
    action: Action
    element: Element


def _check_tags(where: str, tags: object) -> Iterator[str]:
    if not isinstance(tags, Mapping):
        yield f"{where}: tags must be a key/value mapping"
        return
    for key, value in tags.items():
        if not isinstance(key, str) or not isinstance(value, str):
            yield f"{where}: tag keys and values must be text ({key!r})"
        elif not key.strip():
            yield f"{where}: empty tag key"
        elif len(key) > MAX_TAG_LENGTH or len(value) > MAX_TAG_LENGTH:
            yield f"{where}: tag {key[:40]!r} longer than {MAX_TAG_LENGTH} characters"


def validate(changes: Sequence[Change]) -> list[str]:
    """Check an upload without touching the database. Returns human-readable errors.

    >>> validate([Change("create", Node(-1, lat=-23.5, lon=-46.6))])
    []
    >>> validate([Change("create", Node(5, lat=-23.5, lon=-46.6))])
    ['node 5: new elements need a negative placeholder id']
    """
    errors: list[str] = []
    if not changes:
        return ["empty upload"]
    if len(changes) > MAX_CHANGES_PER_UPLOAD:
        errors.append(f"too many changes: {len(changes)} > {MAX_CHANGES_PER_UPLOAD}")

    created: set[tuple[ElementType, int]] = set()
    touched: set[tuple[ElementType, int]] = set()

    def ref_ok(where: str, kind: ElementType, ref: int) -> None:
        if ref < 0 and (kind, ref) not in created:
            errors.append(f"{where}: placeholder {kind} {ref} is used before it is created")

    for change in changes:
        el = change.element
        where = f"{el.type} {el.id}"
        if change.action not in ACTIONS:
            errors.append(f"{where}: unknown action {change.action!r}")
            continue
        key = (el.type, el.id)
        if key in touched:
            errors.append(f"{where}: appears more than once in the upload")
        touched.add(key)

        if change.action == "create":
            if el.id >= 0:
                errors.append(f"{where}: new elements need a negative placeholder id")
            created.add(key)
        else:
            if el.id <= 0:
                errors.append(f"{where}: {change.action} needs the real (positive) id")
            if not el.version or el.version < 1:
                errors.append(f"{where}: {change.action} needs the version you edited")
        if change.action == "delete":
            continue

        errors.extend(_check_tags(where, el.tags))
        if isinstance(el, Node):
            if not (math.isfinite(el.lat) and -90 <= el.lat <= 90):
                errors.append(f"{where}: latitude {el.lat} out of range")
            if not (math.isfinite(el.lon) and -180 <= el.lon <= 180):
                errors.append(f"{where}: longitude {el.lon} out of range")
        elif isinstance(el, Way):
            n = len(el.node_ids)
            if not 2 <= n <= MAX_WAY_NODES:
                errors.append(f"{where}: a way needs 2 to {MAX_WAY_NODES} nodes, got {n}")
            if any(a == b for a, b in zip(el.node_ids, el.node_ids[1:], strict=False)):
                errors.append(f"{where}: the same node twice in a row")
            for ref in el.node_ids:
                ref_ok(where, "node", ref)
        elif isinstance(el, Relation):
            if len(el.members) > MAX_RELATION_MEMBERS:
                errors.append(f"{where}: more than {MAX_RELATION_MEMBERS} members")
            for m in el.members:
                if m.type not in ELEMENT_TYPES:
                    errors.append(f"{where}: unknown member type {m.type!r}")
                    continue
                if len(m.role) > MAX_TAG_LENGTH:
                    errors.append(f"{where}: member role longer than {MAX_TAG_LENGTH}")
                if (m.type, m.ref) == key:
                    errors.append(f"{where}: a relation cannot contain itself")
                ref_ok(where, m.type, m.ref)
    return errors


class PlaceholderIds:
    """Hands out negative placeholder ids for new elements: -1, -2, -3..."""

    def __init__(self, start: int = -1) -> None:
        if start >= 0:
            raise ValueError("placeholder ids are negative")
        self._next = start

    def __call__(self) -> int:
        value = self._next
        self._next -= 1
        return value


Coord = tuple[float, float]  # (lon, lat), the GeoJSON order


def _ring(coords: Iterable[Sequence[float]]) -> list[Coord]:
    ring = [(float(c[0]), float(c[1])) for c in coords]
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring.pop()
    if len(set(ring)) < 3:
        raise ValueError("a polygon ring needs at least 3 distinct points")
    return ring


def _line_nodes(
    coords: Sequence[Coord], new_id: PlaceholderIds, closed: bool
) -> tuple[list[Change], list[int]]:
    changes = [Change("create", Node(new_id(), lat=lat, lon=lon)) for lon, lat in coords]
    ids = [c.element.id for c in changes]
    if closed:
        ids.append(ids[0])
    return changes, ids


def point_to_changes(
    coord: Sequence[float],
    tags: Mapping[str, str] | None = None,
    new_id: PlaceholderIds | None = None,
) -> list[Change]:
    new_id = new_id or PlaceholderIds()
    return [
        Change("create", Node(new_id(), lat=float(coord[1]), lon=float(coord[0]), tags=_tags(tags)))
    ]


def line_to_changes(
    coords: Sequence[Sequence[float]],
    tags: Mapping[str, str] | None = None,
    new_id: PlaceholderIds | None = None,
) -> list[Change]:
    new_id = new_id or PlaceholderIds()
    points = [(float(c[0]), float(c[1])) for c in coords]
    if len(points) < 2:
        raise ValueError("a line needs at least 2 points")
    changes, ids = _line_nodes(points, new_id, closed=False)
    changes.append(Change("create", Way(new_id(), node_ids=tuple(ids), tags=_tags(tags))))
    return changes


def polygon_to_changes(
    rings: Sequence[Sequence[Sequence[float]]],
    tags: Mapping[str, str] | None = None,
    new_id: PlaceholderIds | None = None,
) -> list[Change]:
    """Turn a drawn polygon (GeoJSON rings, outer first) into OSM changes.

    Without holes it becomes one closed way carrying the tags (``area=yes`` is added when the tags
    alone would not make it an area). With holes it becomes untagged ways plus a
    ``type=multipolygon`` relation with ``outer`` and ``inner`` members, as in OSM.
    """
    if not rings:
        raise ValueError("a polygon needs at least an outer ring")
    new_id = new_id or PlaceholderIds()
    tags = _tags(tags)
    parsed = [_ring(r) for r in rings]

    if len(parsed) == 1:
        changes, ids = _line_nodes(parsed[0], new_id, closed=True)
        if not is_area(tags, True):
            tags["area"] = "yes"
        changes.append(Change("create", Way(new_id(), node_ids=tuple(ids), tags=tags)))
        return changes

    changes: list[Change] = []
    members: list[Member] = []
    for i, ring in enumerate(parsed):
        ring_changes, ids = _line_nodes(ring, new_id, closed=True)
        way = Way(new_id(), node_ids=tuple(ids))
        changes += [*ring_changes, Change("create", way)]
        members.append(Member("way", way.id, "outer" if i == 0 else "inner"))
    relation_tags = {**tags, "type": "multipolygon"}
    changes.append(Change("create", Relation(new_id(), members=tuple(members), tags=relation_tags)))
    return changes


def geometry_to_changes(
    geometry: Mapping[str, object],
    tags: Mapping[str, str] | None = None,
    new_id: PlaceholderIds | None = None,
) -> list[Change]:
    """Convert a GeoJSON geometry (as drawn in the editor) into OSM changes.

    Supports Point, LineString, Polygon and MultiPolygon. A MultiPolygon becomes one multipolygon
    relation whose outer and inner rings are separate ways.
    """
    new_id = new_id or PlaceholderIds()
    kind = geometry.get("type")
    coords = geometry.get("coordinates")
    if kind == "Point":
        return point_to_changes(coords, tags, new_id)  # type: ignore[arg-type]
    if kind == "LineString":
        return line_to_changes(coords, tags, new_id)  # type: ignore[arg-type]
    if kind == "Polygon":
        return polygon_to_changes(coords, tags, new_id)  # type: ignore[arg-type]
    if kind == "MultiPolygon":
        changes: list[Change] = []
        members: list[Member] = []
        for polygon in coords:  # type: ignore[union-attr]
            for i, ring in enumerate(polygon):
                ring_changes, ids = _line_nodes(_ring(ring), new_id, closed=True)
                way = Way(new_id(), node_ids=tuple(ids))
                changes += [*ring_changes, Change("create", way)]
                members.append(Member("way", way.id, "outer" if i == 0 else "inner"))
        relation_tags = {**_tags(tags), "type": "multipolygon"}
        changes.append(
            Change("create", Relation(new_id(), members=tuple(members), tags=relation_tags))
        )
        return changes
    raise ValueError(f"unsupported geometry type: {kind!r}")
