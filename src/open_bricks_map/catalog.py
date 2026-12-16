"""Unity Catalog bootstrap: catalog, medallion schemas, tags and grants.

Everything here *generates* SQL as plain strings so it can be reviewed, unit
tested and executed anywhere (notebook, job, Databricks SQL warehouse).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from open_bricks_map.config import LAYERS, ObmConfig

LAYER_COMMENTS: dict[str, str] = {
    "bronze": "OPEN BRICKS MAP - raw ingested files (OSM PBF, GeoJSON, CSV).",
    "silver": "OPEN BRICKS MAP - cleaned OSM nodes, ways and relations with geometry.",
    "gold": "OPEN BRICKS MAP - analytics-ready spatial tables for dashboards, Genie and alerts.",
    "ref": "OPEN BRICKS MAP - reference layers (administrative and health regions).",
}

PROJECT_TAGS: dict[str, str] = {
    "project": "open_bricks_map",
    "domain": "geospatial",
    "license": "odbl_apache2",
}


def _sql_str(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _tags(tags: dict[str, str]) -> str:
    return ", ".join(f"{_sql_str(k)} = {_sql_str(v)}" for k, v in tags.items())


def setup_statements(cfg: ObmConfig, create_catalog: bool = True) -> list[str]:
    """SQL statements that create and govern the OPEN BRICKS MAP lakehouse.

    Statements are idempotent (``IF NOT EXISTS``) so the setup job can run on
    every deploy.
    """
    stmts: list[str] = []
    if create_catalog:
        stmts.append(
            f"CREATE CATALOG IF NOT EXISTS {cfg.catalog} "
            f"COMMENT {_sql_str('OPEN BRICKS MAP - open source GIS on Databricks')}"
        )
    stmts.append(f"ALTER CATALOG {cfg.catalog} SET TAGS ({_tags(PROJECT_TAGS)})")

    for layer in LAYERS:
        schema = f"{cfg.catalog}.{cfg.schema(layer)}"
        stmts.append(
            f"CREATE SCHEMA IF NOT EXISTS {schema} COMMENT {_sql_str(LAYER_COMMENTS[layer])}"
        )
        stmts.append(f"ALTER SCHEMA {schema} SET TAGS ({_tags({'medallion_layer': layer})})")

    raw = f"{cfg.catalog}.{cfg.schema('bronze')}.raw"
    stmts.append(
        f"CREATE VOLUME IF NOT EXISTS {raw} "
        f"COMMENT {_sql_str('Arquivos brutos baixados (ex.: extratos OSM .osm.pbf).')}"
    )

    stmts.extend(grant_statements(cfg))
    return stmts


def grant_statements(cfg: ObmConfig) -> list[str]:
    """Least-privilege grants: readers see gold/ref, writers manage all layers."""
    stmts: list[str] = []
    for group in cfg.reader_groups:
        stmts.append(f"GRANT USE CATALOG ON CATALOG {cfg.catalog} TO `{group}`")
        for layer in ("gold", "ref"):
            schema = f"{cfg.catalog}.{cfg.schema(layer)}"
            stmts.append(f"GRANT USE SCHEMA, SELECT ON SCHEMA {schema} TO `{group}`")
    for group in cfg.writer_groups:
        stmts.append(f"GRANT USE CATALOG ON CATALOG {cfg.catalog} TO `{group}`")
        for layer in LAYERS:
            schema = f"{cfg.catalog}.{cfg.schema(layer)}"
            stmts.append(
                "GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE, CREATE VOLUME "
                f"ON SCHEMA {schema} TO `{group}`"
            )
    return stmts


class SqlRunner(Protocol):
    def sql(self, query: str): ...  # pragma: no cover - SparkSession satisfies this


def apply(runner: SqlRunner, statements: Iterable[str]) -> int:
    """Execute statements with ``runner.sql`` (e.g. a SparkSession). Returns the count."""
    count = 0
    for stmt in statements:
        runner.sql(stmt)
        count += 1
    return count
