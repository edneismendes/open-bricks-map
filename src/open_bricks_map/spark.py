"""Spark session helper that works both on Databricks and on a laptop/CI."""

from __future__ import annotations

import os

PACKAGES_ENV = "OBM_SPARK_PACKAGES"

#: Maven coordinates that reproduce Databricks locally (Spark 4.0 / Scala 2.13).
LOCAL_PACKAGES = ",".join(
    [
        "io.delta:delta-spark_2.13:4.0.0",
        "org.apache.sedona:sedona-spark-shaded-4.0_2.13:1.9.1",
        "org.datasyslab:geotools-wrapper:1.9.1-33.5",
    ]
)


def get_spark(app_name: str = "open-bricks-map", with_sedona: bool = True):
    """Return the active SparkSession, or build a local one.

    * On Databricks the session already exists (Delta, Unity Catalog and native
      ``ST_`` functions included), so it is returned untouched.
    * Locally a ``local[*]`` session is created. Set ``OBM_SPARK_PACKAGES`` to a
      comma-separated list of Maven coordinates (``LOCAL_PACKAGES`` is a good
      default) to add Delta Lake and Apache Sedona, so the same SQL runs here.
    """
    from pyspark.sql import SparkSession

    active = SparkSession.getActiveSession()
    if active is not None:
        return active

    packages = os.environ.get(PACKAGES_ENV, "")
    builder = (
        SparkSession.builder.appName(app_name)
        .master(os.environ.get("OBM_SPARK_MASTER", "local[*]"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
    )
    if packages:
        builder = builder.config("spark.jars.packages", packages)
    if os.environ.get("OBM_SPARK_WAREHOUSE"):
        builder = builder.config("spark.sql.warehouse.dir", os.environ["OBM_SPARK_WAREHOUSE"])
    if "delta-spark" in packages:
        builder = builder.config(
            "spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension"
        ).config(
            "spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"
        )
    spark = builder.getOrCreate()

    if with_sedona and "sedona" in packages:
        from sedona.spark import SedonaContext

        spark = SedonaContext.create(spark)
    return spark
