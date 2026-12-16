import pytest

from open_bricks_map.geodesy import geojson_area_km2


def test_one_degree_square_at_equator():
    sq = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    assert geojson_area_km2(sq) == pytest.approx(12_364, rel=0.01)


def test_hole_and_multipolygon():
    outer = [[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]
    hole = [[0.5, 0.5], [1.5, 0.5], [1.5, 1.5], [0.5, 1.5], [0.5, 0.5]]
    with_hole = geojson_area_km2({"type": "Polygon", "coordinates": [outer, hole]})
    full = geojson_area_km2({"type": "Polygon", "coordinates": [outer]})
    assert with_hole == pytest.approx(full * 0.75, rel=0.01)
    multi = geojson_area_km2({"type": "MultiPolygon", "coordinates": [[outer], [outer]]})
    assert multi == pytest.approx(2 * full)


def test_rejects_points():
    with pytest.raises(ValueError):
        geojson_area_km2({"type": "Point", "coordinates": [0, 0]})
