"""Spark schemas for the OSM silver layer.

OSM has three element types:

* **Node**: a point (lat/lon) with tags.
* **Way**: an ordered list of node references (a line, or a polygon when closed).
* **Relation**: an ordered list of members (nodes, ways or other relations)
  with roles, e.g. a multipolygon boundary or a bus route.

Geometry is stored as WKB (``BINARY``) for portability across Spark, Sedona and
Databricks; on Databricks it is converted to the native ``GEOMETRY`` type with
``ST_GeomFromWKB`` in the gold layer.
"""

from __future__ import annotations

from pyspark.sql.types import (
    ArrayType,
    BinaryType,
    BooleanType,
    DoubleType,
    IntegerType,
    LongType,
    MapType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)

_COMMON = [
    StructField("id", LongType(), nullable=False),
    StructField("version", IntegerType()),
    StructField("timestamp", TimestampType()),
    StructField("changeset", LongType()),
    StructField("uid", LongType()),
    StructField("user", StringType()),
    StructField("tags", MapType(StringType(), StringType())),
]

NODE_SCHEMA = StructType(
    [
        *_COMMON,
        StructField("lat", DoubleType()),
        StructField("lon", DoubleType()),
        StructField("geometry_wkb", BinaryType()),
    ]
)

WAY_SCHEMA = StructType(
    [
        *_COMMON,
        StructField("node_refs", ArrayType(LongType(), containsNull=False)),
        StructField("is_closed", BooleanType()),
        StructField("geometry_wkb", BinaryType()),
    ]
)

MEMBER_SCHEMA = StructType(
    [
        StructField("type", StringType(), nullable=False),  # node | way | relation
        StructField("ref", LongType(), nullable=False),
        StructField("role", StringType()),
    ]
)

RELATION_SCHEMA = StructType(
    [
        *_COMMON,
        StructField("members", ArrayType(MEMBER_SCHEMA, containsNull=False)),
        StructField("geometry_wkb", BinaryType()),
    ]
)

SCHEMAS: dict[str, StructType] = {
    "osm_nodes": NODE_SCHEMA,
    "osm_ways": WAY_SCHEMA,
    "osm_relations": RELATION_SCHEMA,
}
