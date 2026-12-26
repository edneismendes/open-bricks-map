"""Integration tests on a real PostGIS. Run with, for example:

    docker compose up -d postgis
    export OBM_TEST_PG_DSN="postgresql://obm:obm@localhost:5432/obm"
    pytest -m postgis

The tests drop and recreate the ``obm_edit`` schema, so never point them at a real database.
"""

import os

import pytest

from open_bricks_map.edit.model import Change, Member, Node, Relation, Way, polygon_to_changes

DSN = os.environ.get("OBM_TEST_PG_DSN", "")
pytestmark = [
    pytest.mark.postgis,
    pytest.mark.skipif(not DSN, reason="needs OBM_TEST_PG_DSN pointing to a test PostGIS"),
]

psycopg = pytest.importorskip("psycopg")

from open_bricks_map.edit import migrate  # noqa: E402
from open_bricks_map.edit.store import (  # noqa: E402
    ChangesetClosed,
    Conflict,
    EditStore,
    NotFound,
    ValidationFailed,
)

SQUARE = [[-46.65, -23.55], [-46.64, -23.55], [-46.64, -23.54], [-46.65, -23.54], [-46.65, -23.55]]
BOWTIE = [[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]
ANA, BIA = "ana@example.org", "bia@example.org"


@pytest.fixture()
def conn():
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS obm_edit CASCADE")
        assert migrate.migrate(c) == ["0001_init"]
        yield c


@pytest.fixture()
def store(conn):
    return EditStore(conn)


def _ids(diff, kind):
    return [d.new_id for d in diff if d.type == kind]


def test_migrate_is_idempotent(conn):
    assert migrate.migrate(conn) == []
    assert migrate.applied_versions(conn) == {"0001_init"}


def test_draw_polygon_creates_area_with_geometry(store):
    cs = store.open_changeset(ANA, comment="Território da UBS", source="desenho")
    diff = store.apply(cs, ANA, polygon_to_changes([SQUARE], {"name": "Território 1"}))
    (way_id,) = _ids(diff, "way")
    assert way_id >= 10**15  # far from OpenStreetMap ids
    way = store.get("way", way_id)
    assert way.tags == {"name": "Território 1", "area": "yes"} and way.version == 1
    assert store.geometry_wkt("way", way_id).startswith("POLYGON((-46.65 -23.55")
    with store.conn.cursor() as cur:
        cur.execute(
            "SELECT num_changes, ST_AsText(bbox) FROM obm_edit.changesets WHERE id=%s", (cs,)
        )
        num, bbox = cur.fetchone()
    assert num == 5 and bbox.startswith("POLYGON")


def test_moving_a_node_updates_way_geometry_and_history(store):
    cs = store.open_changeset(ANA)
    diff = store.apply(cs, ANA, polygon_to_changes([SQUARE], {"name": "T"}))
    node_id = _ids(diff, "node")[0]
    way_id = _ids(diff, "way")[0]
    store.apply(cs, ANA, [Change("modify", Node(node_id, lat=-23.56, lon=-46.66, version=1))])
    assert store.get("node", node_id).version == 2
    assert "-46.66 -23.56" in store.geometry_wkt("way", way_id)
    assert store.get("way", way_id).version == 1  # moving a node does not bump the way (as OSM)
    assert [v for v, _, _ in store.history("node", node_id)] == [1, 2]


def test_version_conflict_rolls_back_everything(store):
    cs = store.open_changeset(ANA)
    node_id = _ids(store.apply(cs, ANA, [Change("create", Node(-1, lat=1, lon=1))]), "node")[0]
    store.apply(cs, ANA, [Change("modify", Node(node_id, lat=2, lon=2, version=1))])
    with pytest.raises(Conflict, match="current is 2"):
        store.apply(
            cs,
            ANA,
            [
                Change("create", Node(-1, lat=5, lon=5)),
                Change("modify", Node(node_id, lat=3, lon=3, version=1)),  # stale
            ],
        )
    with store.conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM obm_edit.nodes")
        assert cur.fetchone()[0] == 1  # the new node of the failed upload is gone too


def test_cannot_delete_node_used_by_way_or_way_used_by_relation(store):
    cs = store.open_changeset(ANA)
    diff = store.apply(cs, ANA, polygon_to_changes([SQUARE], {"name": "T"}))
    node_id, way_id = _ids(diff, "node")[0], _ids(diff, "way")[0]
    with pytest.raises(Conflict, match="still used by way"):
        store.apply(cs, ANA, [Change("delete", Node(node_id, version=1))])
    rel = store.apply(
        cs, ANA, [Change("create", Relation(-1, members=(Member("way", way_id, "outer"),)))]
    )
    with pytest.raises(Conflict, match="still used by relation"):
        store.apply(cs, ANA, [Change("delete", Way(way_id, version=1))])
    rel_id = _ids(rel, "relation")[0]
    store.apply(
        cs,
        ANA,
        [Change("delete", Relation(rel_id, version=1)), Change("delete", Way(way_id, version=1))],
    )
    with pytest.raises(NotFound):
        store.get("way", way_id)
    assert store.geometry_wkt("way", way_id) is None
    store.apply(cs, ANA, [Change("delete", Node(node_id, version=1))])
    with pytest.raises(Conflict, match="already deleted"):
        store.apply(cs, ANA, [Change("delete", Node(node_id, version=2))])


def test_self_intersecting_polygon_is_rejected(store):
    cs = store.open_changeset(ANA)
    with pytest.raises(ValidationFailed, match="invalid polygon"):
        store.apply(cs, ANA, polygon_to_changes([BOWTIE], {"name": "laço"}))


def test_way_must_reference_existing_nodes(store):
    cs = store.open_changeset(ANA)
    with pytest.raises(Conflict, match="do not exist"):
        store.apply(cs, ANA, [Change("create", Way(-1, node_ids=(123, 456)))])


def test_changeset_rules(store):
    cs = store.open_changeset(ANA)
    with pytest.raises(Conflict, match="someone else"):
        store.apply(cs, BIA, [Change("create", Node(-1, lat=1, lon=1))])
    store.close_changeset(cs, ANA)
    with pytest.raises(ChangesetClosed):
        store.apply(cs, ANA, [Change("create", Node(-1, lat=1, lon=1))])
    with pytest.raises(NotFound):
        store.apply(999999, ANA, [Change("create", Node(-1, lat=1, lon=1))])
    with pytest.raises(ValidationFailed):
        store.open_changeset("")


def test_multipolygon_relation_round_trip(store):
    hole = [[-46.648, -23.548], [-46.642, -23.548], [-46.642, -23.542], [-46.648, -23.548]]
    cs = store.open_changeset(ANA)
    diff = store.apply(cs, ANA, polygon_to_changes([SQUARE, hole], {"landuse": "residential"}))
    rel = store.get("relation", _ids(diff, "relation")[0])
    assert rel.tags["type"] == "multipolygon"
    assert [m.role for m in rel.members] == ["outer", "inner"]
    assert [m.ref for m in rel.members] == _ids(diff, "way")
