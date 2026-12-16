"""End-to-end load with Delta + Sedona. Runs only when OBM_SPARK_PACKAGES is set:

    export OBM_SPARK_PACKAGES=$(python -c \
        "from open_bricks_map.spark import LOCAL_PACKAGES as p; print(p)")
    pytest -m sedona
"""

import os
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.spark,
    pytest.mark.sedona,
    pytest.mark.skipif(
        "sedona" not in os.environ.get("OBM_SPARK_PACKAGES", ""),
        reason="needs OBM_SPARK_PACKAGES with Delta + Sedona",
    ),
]

DATA = Path(__file__).resolve().parents[1] / "data" / "ref" / "sp_saude"


@pytest.fixture(scope="module")
def spark(tmp_path_factory):
    from pyspark.sql import SparkSession

    from open_bricks_map.spark import get_spark

    active = SparkSession.getActiveSession()
    if active is not None:  # a plain session from another test module
        active.stop()
    os.environ.setdefault("OBM_SPARK_MASTER", "local[2]")
    os.environ["OBM_SPARK_WAREHOUSE"] = str(tmp_path_factory.mktemp("warehouse"))
    s = get_spark(app_name="obm-sedona-tests")
    yield s
    s.stop()


def test_load_ref_and_spatial_join(spark):
    from open_bricks_map.config import ObmConfig
    from open_bricks_map.ref import sp_saude

    spark.sql("CREATE DATABASE IF NOT EXISTS test_ref")
    spark.sql("CREATE DATABASE IF NOT EXISTS test_gold")
    cfg = ObmConfig(catalog="spark_catalog", schema_prefix="test_")
    sp_saude.write_tables(spark, cfg, sp_saude.load_layers(DATA))

    gold = spark.table("spark_catalog.test_gold.municipios_saude")
    assert gold.count() == 645
    assert gold.filter("drs_id IS NULL").count() == 0
    assert gold.select("drs_id").distinct().count() == 17
    capital = gold.filter("cd_mun6 = '355030'").first()
    assert capital.drs_nome == "Grande São Paulo"
