"""Spark session helper that works both on Databricks and on a laptop/CI."""

from __future__ import annotations

import os

SEDONA_PACKAGES_ENV = "OBM_SEDONA_PACKAGES"


def get_spark(app_name: str = "open-bricks-map", with_sedona: bool = True):
    """Return the active SparkSession, or build a local one.

    * On Databricks the session already exists and native ``ST_`` functions are
      available, so it is returned untouched.
    * Locally a ``local[*]`` session is created. With ``with_sedona`` Apache
      Sedona is registered so the same ``ST_`` SQL runs outside Databricks.
      Maven coordinates for Sedona jars can be supplied in ``OBM_SEDONA_PACKAGES``.
    """
    from pyspark.sql import SparkSession

    active = SparkSession.getActiveSession()
    if active is not None:
        return active

    builder = (
        SparkSession.builder.appName(app_name)
        .master(os.environ.get("OBM_SPARK_MASTER", "local[*]"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
    )
    packages = os.environ.get(SEDONA_PACKAGES_ENV)
    if with_sedona and packages:
        builder = builder.config("spark.jars.packages", packages)
    spark = builder.getOrCreate()

    if with_sedona and packages:
        from sedona.spark import SedonaContext

        spark = SedonaContext.create(spark)
    return spark
