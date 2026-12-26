"""Map viewer app (app/obm_app): SQL generation, OBO token handling and local mode."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from obm_app.layers import LAYERS_BY_ID, Location, features_sql, parse_bbox  # noqa: E402
from obm_app.main import create_app  # noqa: E402
from obm_app.sources import LocalSource, WarehouseSource, feature_collection  # noqa: E402

SP_BBOX = "-46.70,-23.60,-46.60,-23.50"


class FakeSource:
    mode = "fake"

    def __init__(self):
        self.calls = []

    def features(self, layer, bbox, limit, category, token):
        self.calls.append((layer.id, bbox, limit, category, token))
        return {"type": "FeatureCollection", "features": []}


def test_location_quotes_and_prefix():
    loc = Location(catalog_ref="3640918_ses_curated", catalog_gold="gold_cat", schema_prefix="dev_")
    assert loc.table("ref", "drs") == "`3640918_ses_curated`.`dev_ref`.`drs`"
    assert loc.table("gold", "osm_poi") == "`gold_cat`.`dev_gold`.`osm_poi`"
    with pytest.raises(ValueError):
        Location(catalog_ref="bad;name")


def test_location_from_env_falls_back_to_catalog():
    loc = Location.from_env({"OBM_CATALOG": "c", "OBM_CATALOG_GOLD": "g", "OBM_CATALOG_REF": ""})
    assert (loc.catalog_ref, loc.catalog_gold, loc.schema_prefix) == ("c", "g", "")


def test_polygon_sql_reads_stored_geojson():
    sql, params = features_sql(Location(), LAYERS_BY_ID["regioes_saude"])
    assert sql.startswith("SELECT `rs_id`, `rs_nome`")
    assert "geometry_geojson AS geojson FROM `open_bricks_map`.`ref`.`regioes_saude`" in sql
    assert sql.endswith("LIMIT 5000") and params == {}


def test_point_sql_filters_by_bbox_with_parameters():
    bbox = parse_bbox(SP_BBOX)
    sql, params = features_sql(Location(), LAYERS_BY_ID["osm_poi"], bbox, 100, "health")
    assert "ST_AsGeoJSON(geometry) AS geojson FROM `open_bricks_map`.`gold`.`osm_poi`" in sql
    assert "ST_X(geometry) BETWEEN :minx AND :maxx" in sql and "category = :category" in sql
    assert params == {
        "minx": -46.7,
        "miny": -23.6,
        "maxx": -46.6,
        "maxy": -23.5,
        "category": "health",
    }
    assert "health" not in sql and "-46.7" not in sql  # values only as parameters
    with pytest.raises(ValueError):
        features_sql(Location(), LAYERS_BY_ID["osm_poi"])  # bbox required
    with pytest.raises(ValueError):
        features_sql(Location(), LAYERS_BY_ID["drs"], limit=0)


@pytest.mark.parametrize("value", ["1,2,3", "a,b,c,d", "10,0,5,1", "-200,0,0,1"])
def test_bad_bbox(value):
    with pytest.raises(ValueError):
        parse_bbox(value)


def test_feature_collection_parses_geojson_and_skips_empty():
    rows = [
        {
            "drs_id": 1,
            "drs_nome": "Grande São Paulo",
            "geojson": '{"type":"Point","coordinates":[0,0]}',
        },
        {"drs_id": 2, "drs_nome": "sem geometria", "geojson": None},
    ]
    fc = feature_collection(rows, LAYERS_BY_ID["drs"])
    assert len(fc["features"]) == 1
    assert fc["features"][0]["properties"] == {"drs_id": 1, "drs_nome": "Grande São Paulo"}


def test_api_passes_user_token_and_validates_input():
    fake = FakeSource()
    client = TestClient(create_app(fake))
    assert client.get("/api/health").json() == {"status": "ok", "mode": "fake"}
    assert [layer["id"] for layer in client.get("/api/layers").json()][:2] == ["drs", "rras"]
    r = client.get(
        f"/api/layers/osm_poi/features?bbox={SP_BBOX}&limit=10",
        headers={"x-forwarded-access-token": "user-token", "x-forwarded-email": "ana@example.org"},
    )
    assert r.status_code == 200
    assert fake.calls[-1] == ("osm_poi", (-46.7, -23.6, -46.6, -23.5), 10, None, "user-token")
    assert client.get("/api/layers/nope/features").status_code == 404
    assert client.get("/api/layers/osm_poi/features").status_code == 400  # no bbox
    assert client.get("/api/layers/drs/features?bbox=1,2").status_code == 400
    assert client.get("/api/layers/drs/features?limit=999999").status_code == 422
    cfg = client.get("/api/config", headers={"x-forwarded-email": "ana@example.org"}).json()
    assert cfg["user"] == "ana@example.org" and "{z}" in cfg["basemap_url"]


def test_warehouse_mode_fails_closed_without_user_token():
    source = WarehouseSource("https://adb-1.azuredatabricks.net/", "abc123", Location())
    assert source.host == "adb-1.azuredatabricks.net"
    assert source.http_path == "/sql/1.0/warehouses/abc123"
    client = TestClient(create_app(source))
    assert client.get("/api/layers/drs/features").status_code == 401


def test_local_mode_serves_ses_sp_files():
    client = TestClient(create_app(LocalSource(ROOT / "data" / "ref" / "sp_saude")))
    drs = client.get("/api/layers/drs/features").json()
    assert len(drs["features"]) == 17
    assert {"drs_id", "drs_nome"} <= set(drs["features"][0]["properties"])
    rs = client.get("/api/layers/regioes_saude/features").json()
    assert len(rs["features"]) == 63
    poi = client.get(f"/api/layers/osm_poi/features?bbox={SP_BBOX}").json()
    assert poi["features"] == []  # gold tables only exist on Databricks
