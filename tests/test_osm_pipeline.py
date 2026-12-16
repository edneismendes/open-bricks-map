import os
from pathlib import Path

import pytest

from open_bricks_map.config import ObmConfig
from open_bricks_map.osm import classify, pipeline

DATA = Path(__file__).resolve().parents[1] / "data" / "ref" / "sp_saude"
PBF = Path(__file__).resolve().parent / "fixtures" / "sao_paulo_mini.osm.pbf"


def test_category_sql_covers_every_rule():
    sql = pipeline.category_sql()
    assert sql.count("WHEN") == len(pipeline.CATEGORY_RULES)
    assert "tags['amenity'] IN ('clinic', 'dentist', 'doctors', 'hospital', 'pharmacy')" in sql


def test_gold_poi_sql_joins_regions_only_when_asked():
    cfg = ObmConfig(catalog="c")
    with_regions = " ".join(pipeline.gold_poi_sql(cfg, with_regions=True))
    assert "ST_Contains(m.geometry, p.geometry)" in with_regions
    assert "ALTER COLUMN rs_nome COMMENT" in with_regions
    without = " ".join(pipeline.gold_poi_sql(cfg, with_regions=False))
    assert "municipios_saude" not in without


@pytest.mark.spark
@pytest.mark.sedona
@pytest.mark.skipif(
    "sedona" not in os.environ.get("OBM_SPARK_PACKAGES", ""),
    reason="needs OBM_SPARK_PACKAGES with Delta + Sedona",
)
class TestPipelineOnSpark:
    @pytest.fixture(scope="class")
    def spark(self, tmp_path_factory):
        from pyspark.sql import SparkSession

        from open_bricks_map.spark import get_spark

        active = SparkSession.getActiveSession()
        if active is not None and "sedona" not in active.conf.get("spark.jars.packages", ""):
            active.stop()
        os.environ.setdefault("OBM_SPARK_MASTER", "local[2]")
        os.environ.setdefault("OBM_SPARK_WAREHOUSE", str(tmp_path_factory.mktemp("warehouse")))
        return get_spark(app_name="obm-osm-tests")

    @pytest.fixture(scope="class")
    def cfg(self, spark):
        from open_bricks_map.ref import sp_saude

        cfg = ObmConfig(catalog="spark_catalog", schema_prefix="osmtest_")
        for layer in ("bronze", "silver", "gold", "ref"):
            spark.sql(f"CREATE DATABASE IF NOT EXISTS {cfg.schema(layer)}")
        sp_saude.write_tables(spark, cfg, sp_saude.load_layers(DATA))
        pipeline.run(spark, cfg, str(PBF), source="fixture")
        return cfg

    def test_rerun_only_gold(self, spark, cfg):
        spark.sql(f"DROP TABLE {cfg.table('gold', 'osm_poi')}")
        pipeline.run(spark, cfg, None, start_at="gold")
        assert spark.table(cfg.table("gold", "osm_poi")).count() == 6

    def test_every_geometry_is_wgs84(self, spark, cfg):
        for layer, table in [
            ("silver", "osm_nodes"),
            ("silver", "osm_ways"),
            ("gold", "osm_poi"),
            ("ref", "municipios"),
            ("gold", "municipios_saude"),
        ]:
            srids = {
                r[0]
                for r in spark.sql(
                    f"SELECT DISTINCT ST_SRID(geometry) FROM {cfg.table(layer, table)} "
                    "WHERE geometry IS NOT NULL"
                ).collect()
            }
            assert srids == {4326}, (table, srids)

    def test_bronze_keeps_every_element(self, spark, cfg):
        df = spark.table(cfg.table("bronze", "osm_elements"))
        counts = {r.kind: r["count"] for r in df.groupBy("kind").count().collect()}
        assert counts == {"node": 12, "way": 2, "relation": 2}

    def test_ways_get_line_and_polygon(self, spark, cfg):
        rows = {
            r.id: r
            for r in spark.sql(
                "SELECT id, is_closed, is_area, missing_nodes, ST_AsText(geometry) AS wkt "
                f"FROM {cfg.table('silver', 'osm_ways')}"
            ).collect()
        }
        assert rows[100].is_area and rows[100].wkt.startswith("POLYGON")
        assert not rows[101].is_area and rows[101].wkt.startswith("LINESTRING")
        assert rows[101].missing_nodes == 0

    def test_relation_members(self, spark, cfg):
        rel = spark.table(cfg.table("silver", "osm_relations")).filter("id = 1000").first()
        assert rel.members[0].asDict() == {"type": "way", "ref": 100, "role": "outer"}

    def test_poi_has_category_and_health_region(self, spark, cfg):
        poi = {
            (r.osm_type, r.osm_id): r for r in spark.table(cfg.table("gold", "osm_poi")).collect()
        }
        hospital = poi[("node", 1)]
        assert hospital.category == "health" and hospital.subtype == "hospital"
        assert hospital.cd_mun == "3550308"
        assert hospital.drs_nome == "Grande São Paulo"
        assert poi[("way", 100)].category == classify({"amenity": "hospital"})
        assert ("way", 101) not in poi  # roads are lines, not points of interest
        assert ("node", 4) not in poi  # veterinary is not a health category
        assert poi[("node", 6)].cd_mun is None  # Rio de Janeiro: outside SP regions


def test_gold_poi_sql_centroid_fallback():
    sql = " ".join(pipeline.gold_poi_sql(ObmConfig(), interior_point="ST_Centroid"))
    assert "ST_Centroid(geometry)" in sql and "ST_PointOnSurface" not in sql
    with pytest.raises(ValueError):
        pipeline.gold_poi_sql(ObmConfig(), interior_point="DROP")


def test_start_at_gold_needs_no_pbf():
    from open_bricks_map.cli import ingest_osm_main

    with pytest.raises(SystemExit):
        ingest_osm_main(["--catalog", "c"])  # bronze without --pbf/--url


def test_interior_point_falls_back_when_missing():
    from open_bricks_map.spatial import interior_point_function

    class NoPointOnSurface:
        def sql(self, q):
            if "ST_PointOnSurface" in q:
                raise RuntimeError("UNRESOLVED_ROUTINE")
            return self

        def collect(self):
            return []

    assert interior_point_function(NoPointOnSurface()) == "ST_Centroid"
