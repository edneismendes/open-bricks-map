"""Map layers served by the app and the SQL that reads them (pure Python, easy to test).

Polygon layers come from the ``ref`` tables, which keep the original GeoJSON text, so no geometry
function is needed. Points of interest come from ``gold.osm_poi`` and are filtered by the map's
bounding box with ``ST_X``/``ST_Y``, which behave the same on Databricks and Apache Sedona.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

_IDENTIFIER = re.compile(r"^[A-Za-z0-9_]{1,255}$")

MAX_FEATURES = 5000


def _ident(name: str, kind: str) -> str:
    if not _IDENTIFIER.match(name or ""):
        raise ValueError(f"invalid {kind}: {name!r} (letters, digits and _ only)")
    return name


def quote(name: str) -> str:
    return f"`{name}`"


@dataclass(frozen=True)
class Location:
    """Where the tables live: one catalog per layer and an optional schema prefix (``dev_``)."""

    catalog_ref: str = "open_bricks_map"
    catalog_gold: str = "open_bricks_map"
    schema_prefix: str = ""

    def __post_init__(self) -> None:
        _ident(self.catalog_ref, "catalog")
        _ident(self.catalog_gold, "catalog")
        if self.schema_prefix:
            _ident(self.schema_prefix, "schema prefix")

    def table(self, layer: str, name: str) -> str:
        catalog = {"ref": self.catalog_ref, "gold": self.catalog_gold}[layer]
        schema = f"{self.schema_prefix}{layer}"
        return ".".join(quote(p) for p in (catalog, schema, _ident(name, "table")))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Location:
        env = os.environ if env is None else env
        default = env.get("OBM_CATALOG") or cls.catalog_ref
        return cls(
            catalog_ref=env.get("OBM_CATALOG_REF") or default,
            catalog_gold=env.get("OBM_CATALOG_GOLD") or default,
            schema_prefix=env.get("OBM_SCHEMA_PREFIX", ""),
        )


@dataclass(frozen=True)
class Layer:
    id: str
    title: str
    layer: Literal["ref", "gold"]
    table: str
    kind: Literal["polygon", "point"]
    columns: tuple[str, ...]
    label: str
    color: str
    #: GeoJSON file in data/ref/sp_saude used in local mode (None = not available locally).
    local_file: str | None = None

    def public(self) -> dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.kind,
            "label": self.label,
            "color": self.color,
            "by_bbox": self.kind == "point",
        }


LAYERS: tuple[Layer, ...] = (
    Layer(
        "drs",
        "Departamentos Regionais de Saúde (DRS)",
        "ref",
        "drs",
        "polygon",
        ("drs_id", "drs_nome"),
        "drs_nome",
        "#7b3294",
        "geo_drs.geojson",
    ),
    Layer(
        "rras",
        "Redes Regionais de Atenção à Saúde (RRAS)",
        "ref",
        "rras",
        "polygon",
        ("rras_id", "rras_nome", "qtd_municipios"),
        "rras_nome",
        "#c2a5cf",
        "geo_rras.geojson",
    ),
    Layer(
        "regioes_saude",
        "Regiões de Saúde",
        "ref",
        "regioes_saude",
        "polygon",
        ("rs_id", "rs_nome", "rras_id", "rras_nome", "qtd_municipios"),
        "rs_nome",
        "#008837",
        "geo_rs.geojson",
    ),
    Layer(
        "municipios",
        "Municípios",
        "ref",
        "municipios",
        "polygon",
        ("cd_mun", "rs_nome", "rras_nome"),
        "cd_mun",
        "#5e5e5e",
        "geo_municipios.geojson",
    ),
    Layer(
        "osm_poi",
        "Pontos de interesse do OpenStreetMap",
        "gold",
        "osm_poi",
        "point",
        ("osm_type", "osm_id", "category", "subtype", "name", "rs_nome", "drs_nome"),
        "name",
        "#d7191c",
    ),
)

LAYERS_BY_ID: dict[str, Layer] = {layer.id: layer for layer in LAYERS}

BBox = tuple[float, float, float, float]


def parse_bbox(value: str | None) -> BBox | None:
    """``"minx,miny,maxx,maxy"`` in WGS 84 -> tuple, or ``None`` when empty."""
    if not value:
        return None
    try:
        minx, miny, maxx, maxy = (float(v) for v in value.split(","))
    except ValueError as exc:
        raise ValueError("bbox must be minx,miny,maxx,maxy") from exc
    if not (-180 <= minx < maxx <= 180 and -90 <= miny < maxy <= 90):
        raise ValueError("bbox out of range or empty")
    return minx, miny, maxx, maxy


def features_sql(
    loc: Location,
    layer: Layer,
    bbox: BBox | None = None,
    limit: int = MAX_FEATURES,
    category: str | None = None,
) -> tuple[str, dict[str, object]]:
    """SQL (with named parameters) returning the layer's columns plus ``geojson`` text."""
    if not 1 <= limit <= MAX_FEATURES:
        raise ValueError(f"limit must be between 1 and {MAX_FEATURES}")
    cols = ", ".join(quote(c) for c in layer.columns)
    params: dict[str, object] = {}
    where: list[str] = []
    if layer.kind == "polygon":
        geojson = "geometry_geojson"
    else:
        geojson = "ST_AsGeoJSON(geometry)"
        if bbox is None:
            raise ValueError("point layers need a bbox")
        where.append(
            "ST_X(geometry) BETWEEN :minx AND :maxx AND ST_Y(geometry) BETWEEN :miny AND :maxy"
        )
        params.update(dict(zip(("minx", "miny", "maxx", "maxy"), bbox, strict=True)))
        if category:
            where.append("category = :category")
            params["category"] = category
    sql = f"SELECT {cols}, {geojson} AS geojson FROM {loc.table(layer.layer, layer.table)}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" LIMIT {int(limit)}"
    return sql, params
