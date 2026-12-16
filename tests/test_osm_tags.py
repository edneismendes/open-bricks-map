import pytest

from open_bricks_map.osm import classify, is_area


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"amenity": "hospital"}, "health"),
        ({"healthcare": "laboratory"}, "health"),
        ({"amenity": "school"}, "education"),
        ({"highway": "bus_stop"}, "transport"),
        ({"highway": "primary"}, "road"),
        ({"building": "yes"}, "building"),
        ({"building": "no"}, None),
        ({"name": "sem categoria"}, None),
        ({}, None),
        (None, None),
    ],
)
def test_classify(tags, expected):
    assert classify(tags) == expected


def test_is_area():
    assert is_area({"building": "yes"}, is_closed=True)
    assert not is_area({"building": "yes"}, is_closed=False)
    assert not is_area({"highway": "pedestrian"}, is_closed=True)
    assert is_area({"highway": "pedestrian", "area": "yes"}, is_closed=True)
    assert not is_area({"landuse": "forest", "area": "no"}, is_closed=True)
