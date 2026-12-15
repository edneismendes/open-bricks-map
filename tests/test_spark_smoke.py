"""Local Spark smoke test. Run with ``pytest -m spark`` (needs Java 17+)."""

import pytest

pytestmark = pytest.mark.spark


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from open_bricks_map.spark import get_spark

    s = get_spark(app_name="obm-tests", with_sedona=False)
    yield s
    s.stop()


def test_osm_schemas_build_dataframes(spark):
    from open_bricks_map.osm.schema import SCHEMAS

    for name, schema in SCHEMAS.items():
        df = spark.createDataFrame([], schema)
        assert "id" in df.columns, name
        assert "tags" in df.columns, name
