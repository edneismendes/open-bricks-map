"""Regenerates sao_paulo_mini.osm.pbf (needs `pip install osmium`).

Usage: python tests/fixtures/make_osm_fixture.py tests/fixtures/sao_paulo_mini.osm.pbf
"""

import datetime
import sys

import osmium

out = sys.argv[1]
w = osmium.SimpleWriter(out)
ts = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)


def node(i, lat, lon, tags=None):
    w.add_node(
        osmium.osm.mutable.Node(
            id=i,
            location=(lon, lat),
            tags=tags or {},
            version=1,
            changeset=10,
            uid=7,
            user="mapper",
            timestamp=ts,
        )
    )


# hospital POI in Sao Paulo
node(1, -23.5557, -46.6696, {"amenity": "hospital", "name": "Hospital das Clínicas"})
node(2, -23.5500, -46.6400, {"amenity": "pharmacy", "name": "Farmácia"})
# square building nodes
for i, (la, lo) in enumerate(
    [(-23.56, -46.66), (-23.56, -46.65), (-23.55, -46.65), (-23.55, -46.66)], start=10
):
    node(i, la, lo)
# road nodes
node(20, -23.57, -46.70)
node(21, -23.57, -46.60)
w.add_way(
    osmium.osm.mutable.Way(
        id=100,
        nodes=[10, 11, 12, 13, 10],
        tags={"building": "hospital", "amenity": "hospital", "name": "Bloco A"},
        version=2,
        changeset=11,
        uid=7,
        user="mapper",
        timestamp=ts,
    )
)
w.add_way(
    osmium.osm.mutable.Way(
        id=101,
        nodes=[20, 21],
        tags={"highway": "primary", "name": "Av. Paulista"},
        version=1,
        changeset=11,
        uid=7,
        user="mapper",
        timestamp=ts,
    )
)
w.add_relation(
    osmium.osm.mutable.Relation(
        id=1000,
        members=[("w", 100, "outer")],
        tags={"type": "multipolygon", "landuse": "healthcare"},
        version=1,
        changeset=12,
        uid=7,
        user="mapper",
        timestamp=ts,
    )
)
w.close()
