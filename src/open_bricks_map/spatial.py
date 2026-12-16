"""Small compatibility layer over the ``ST_`` functions of each Spark runtime.

Databricks added Spatial SQL functions over several runtime versions, and
Apache Sedona names a few of them differently. SQL builders take the function
name as a parameter and :func:`interior_point_function` picks one that exists.
"""

from __future__ import annotations

_PROBE = "SELECT {fn}(ST_GeomFromWKT('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'))"


def has_function(spark, name: str) -> bool:
    """Whether ``name`` can be called with one geometry argument on this session."""
    try:
        spark.sql(_PROBE.format(fn=name)).collect()
        return True
    except Exception:  # AnalysisException on a missing routine
        return False


def interior_point_function(spark) -> str:
    """``ST_PointOnSurface`` (always inside the polygon) or ``ST_Centroid`` as fallback.

    ``ST_PointOnSurface`` is missing on some Databricks Runtime versions (e.g. 17.3
    classic compute) even where serverless already has it.
    """
    return "ST_PointOnSurface" if has_function(spark, "ST_PointOnSurface") else "ST_Centroid"


def h3_cell_expression(spark, geometry: str = "geometry", resolution: int = 7) -> str:
    """SQL for the H3 cell (BIGINT) of a point geometry at ``resolution``.

    Databricks has ``h3_longlatash3``; Apache Sedona has ``ST_H3CellIDs``.
    """
    if not 0 <= int(resolution) <= 15:
        raise ValueError("H3 resolution must be between 0 and 15")
    try:
        spark.sql("SELECT h3_longlatash3(-46.63, -23.55, 7)").collect()
        return f"h3_longlatash3(ST_X({geometry}), ST_Y({geometry}), {int(resolution)})"
    except Exception:
        return f"ST_H3CellIDs({geometry}, {int(resolution)}, true)[0]"
