import os
from pathlib import Path

import pytest

from open_bricks_map.analytics import saude
from open_bricks_map.config import ObmConfig

DATA = Path(__file__).resolve().parents[1] / "data" / "ref" / "sp_saude"
PBF = Path(__file__).resolve().parent / "fixtures" / "sao_paulo_mini.osm.pbf"


@pytest.mark.parametrize(
    ("raw", "tipo"),
    [
        # values seen in the real São Paulo extract
        ("hospital", "Hospital"),
        ("clinic;hospital", "Hospital"),
        ("hospital_ward", "Hospital"),
        ("pharmacy", "Farmácia"),
        ("dentist", "Odontologia"),
        ("laboratory", "Laboratório / Diagnóstico"),
        ("sample_collection", "Laboratório / Diagnóstico"),
        ("medical_imaging", "Laboratório / Diagnóstico"),
        ("doctors", "Consultório médico"),
        ("doctor", "Consultório médico"),
        ("blood_donation", "Hemoterapia"),
        ("blood_bank;dialysis", "Hemoterapia"),
        ("clinic", "UBS / Clínica"),
        ("centre", "UBS / Clínica"),
        ("polyclinic", "UBS / Clínica"),
        ("unidade_básica_de_saúde", "UBS / Clínica"),
        ("unidade_básica_de_saúde_(ubs)", "UBS / Clínica"),
        ("physiotherapist", "Outros serviços de saúde"),
        (None, "Outros serviços de saúde"),
    ],
)
def test_tipo(raw, tipo):
    assert saude.tipo_python(raw) == tipo


def test_tipo_sql_matches_python_rules():
    sql = saude.tipo_sql()
    assert sql.count("WHEN") == len(saude.TIPOS)
    assert "'Hospital'" in sql and saude.OUTROS in sql


def test_sql_is_qualified_with_layer_catalogs():
    cfg = ObmConfig(layer_catalogs={"gold": "x_curated", "silver": "x_staging"})
    sql = " ".join(saude.indicadores_sql(cfg, "ST_Centroid"))
    assert "`x_curated`.`gold`.`indicadores_saude_municipio`" in sql
    assert "`x_staging`.`silver`.`osm_relations`" in sql


@pytest.mark.spark
@pytest.mark.sedona
@pytest.mark.skipif(
    "sedona" not in os.environ.get("OBM_SPARK_PACKAGES", ""),
    reason="needs OBM_SPARK_PACKAGES with Delta + Sedona",
)
class TestAnalyticsOnSpark:
    @pytest.fixture(scope="class")
    def tables(self, tmp_path_factory):
        from pyspark.sql import SparkSession

        from open_bricks_map.osm import pipeline
        from open_bricks_map.ref import sp_saude
        from open_bricks_map.spark import get_spark

        active = SparkSession.getActiveSession()
        if active is not None and "sedona" not in active.conf.get("spark.jars.packages", ""):
            active.stop()
        os.environ.setdefault("OBM_SPARK_MASTER", "local[2]")
        os.environ.setdefault("OBM_SPARK_WAREHOUSE", str(tmp_path_factory.mktemp("warehouse")))
        spark = get_spark(app_name="obm-analytics-tests")
        cfg = ObmConfig(catalog="spark_catalog", schema_prefix="ana_")
        for layer in ("bronze", "silver", "gold", "ref"):
            spark.sql(f"CREATE DATABASE IF NOT EXISTS {cfg.schema(layer)}")
        sp_saude.write_tables(spark, cfg, sp_saude.load_layers(DATA))
        pipeline.run(spark, cfg, str(PBF), source="fixture")
        saude.build(spark, cfg)
        return spark, cfg

    def test_estabelecimentos(self, tables):
        spark, cfg = tables
        rows = {
            r.osm_id: r for r in spark.table(cfg.table("gold", "estabelecimentos_saude")).collect()
        }
        assert set(rows) == {1, 2, 3, 5, 100}  # RJ hospital and veterinary excluded
        assert rows[5].tipo == "Hospital"  # healthcare=yes + amenity=clinic;hospital
        assert rows[3].tipo == "UBS / Clínica"
        assert rows[2].tipo == "Farmácia"
        assert rows[1].h3_r7 is not None
        assert rows[1].latitude == pytest.approx(-23.5557)

    def test_indicadores_capital(self, tables):
        spark, cfg = tables
        ind = spark.table(cfg.table("gold", "indicadores_saude_municipio"))
        assert ind.count() == 645
        sp = ind.filter("cd_mun = '3550308'").first()
        assert sp.nome_municipio == "São Paulo"
        assert sp.qtd_hospitais == 3 and sp.qtd_farmacias == 1
        assert not sp.sem_hospital_mapeado
        assert 1500 < sp.area_km2 < 1550
        assert ind.filter("sem_hospital_mapeado").count() == 644

    def test_h3_and_status(self, tables):
        spark, cfg = tables
        h3 = spark.table(cfg.table("gold", "saude_h3"))
        assert h3.agg({"qtd_servicos": "sum"}).first()[0] == 5
        status = spark.table(cfg.table("gold", "status_ingestao")).first()
        assert status.arquivo == "fixture" and status.ultima_ingestao is not None

    def test_dashboard_queries_run(self, tables):
        import json

        spark, cfg = tables
        dash = json.loads(
            (Path(__file__).resolve().parents[1] / "dashboards" / "saude_sp.lvdash.json").read_text(
                encoding="utf-8"
            )
        )
        spark.sql(f"USE {cfg.full_schema('gold')}")
        for ds in dash["datasets"]:
            rows = spark.sql("".join(ds["queryLines"])).collect()
            assert rows, ds["name"]
