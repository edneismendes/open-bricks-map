import pytest

from open_bricks_map.edit.model import (
    MAX_WAY_NODES,
    Change,
    Member,
    Node,
    PlaceholderIds,
    Relation,
    Way,
    geometry_to_changes,
    polygon_to_changes,
    validate,
)

SQUARE = [[-46.65, -23.55], [-46.64, -23.55], [-46.64, -23.54], [-46.65, -23.54], [-46.65, -23.55]]
HOLE = [[-46.648, -23.548], [-46.642, -23.548], [-46.642, -23.542], [-46.648, -23.548]]


def test_simple_polygon_becomes_closed_area_way():
    changes = polygon_to_changes([SQUARE], {"name": "Território 1"})
    nodes = [c.element for c in changes if isinstance(c.element, Node)]
    (way,) = [c.element for c in changes if isinstance(c.element, Way)]
    assert len(nodes) == 4  # the closing point is not duplicated
    assert way.node_ids[0] == way.node_ids[-1] and len(way.node_ids) == 5
    assert way.tags == {"name": "Território 1", "area": "yes"}
    assert way.is_area
    assert validate(changes) == []


def test_area_tag_not_added_when_tags_already_make_an_area():
    changes = polygon_to_changes([SQUARE], {"amenity": "hospital"})
    assert changes[-1].element.tags == {"amenity": "hospital"}


def test_polygon_with_hole_becomes_multipolygon_relation():
    changes = polygon_to_changes([SQUARE, HOLE], {"landuse": "residential"})
    rel = changes[-1].element
    assert isinstance(rel, Relation)
    assert rel.tags == {"landuse": "residential", "type": "multipolygon"}
    assert [m.role for m in rel.members] == ["outer", "inner"]
    ways = [c.element for c in changes if isinstance(c.element, Way)]
    assert all(w.tags == {} for w in ways)
    assert validate(changes) == []


def test_geometry_to_changes_dispatch():
    ids = PlaceholderIds()
    point = geometry_to_changes({"type": "Point", "coordinates": [-46.6, -23.5]}, {"a": "b"}, ids)
    assert point[0].element == Node(-1, lat=-23.5, lon=-46.6, tags={"a": "b"})
    line = geometry_to_changes({"type": "LineString", "coordinates": SQUARE[:3]}, None, ids)
    assert [c.element.id for c in line] == [-2, -3, -4, -5]
    multi = geometry_to_changes({"type": "MultiPolygon", "coordinates": [[SQUARE], [HOLE]]})
    assert multi[-1].element.tags["type"] == "multipolygon"
    assert [m.role for m in multi[-1].element.members] == ["outer", "outer"]
    with pytest.raises(ValueError):
        geometry_to_changes({"type": "GeometryCollection", "coordinates": []})


def test_degenerate_polygon_rejected():
    with pytest.raises(ValueError):
        polygon_to_changes([[[0, 0], [1, 1], [0, 0]]])


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ([], "empty upload"),
        ([Change("create", Node(3, lat=0, lon=0))], "negative placeholder"),
        ([Change("modify", Node(3, lat=0, lon=0))], "needs the version"),
        ([Change("delete", Node(-3, version=1))], "real (positive) id"),
        ([Change("create", Node(-1, lat=91, lon=0))], "latitude"),
        ([Change("create", Node(-1, lat=0, lon=float("nan")))], "longitude"),
        ([Change("create", Node(-1, tags={"": "x"}))], "empty tag key"),
        ([Change("create", Node(-1, tags={"k": "x" * 256}))], "longer than 255"),
        ([Change("create", Way(-1, node_ids=(-5, -6)))], "used before it is created"),
        ([Change("create", Way(-1, node_ids=(1,)))], "2 to 2000 nodes"),
        ([Change("create", Way(-1, node_ids=(1, 1)))], "same node twice"),
        ([Change("create", Way(-1, node_ids=tuple(range(1, MAX_WAY_NODES + 2))))], "2 to 2000"),
        (
            [Change("create", Relation(-1, members=(Member("relation", -1),)))],
            "cannot contain itself",
        ),
        (
            [Change("create", Relation(-1, members=(Member("area", 1),)))],  # type: ignore[arg-type]
            "unknown member type",
        ),
        (
            [Change("create", Node(-1)), Change("create", Node(-1))],
            "more than once",
        ),
    ],
)
def test_validate_errors(changes, message):
    errors = validate(changes)
    assert any(message in e for e in errors), errors


def test_modify_and_delete_with_versions_are_valid():
    changes = [
        Change("modify", Node(10, lat=1, lon=2, version=3)),
        Change("modify", Way(20, node_ids=(10, 11), version=1)),
        Change("delete", Relation(30, version=2)),
    ]
    assert validate(changes) == []


def test_placeholder_ids_must_be_negative():
    with pytest.raises(ValueError):
        PlaceholderIds(start=1)
