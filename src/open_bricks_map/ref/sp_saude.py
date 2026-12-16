"""Health regions of the State of São Paulo (SES-SP) as reference layers.

Input files (``data/ref/sp_saude``):

* ``geo_municipios.geojson``  645 municipalities, property ``CD_MUN`` (IBGE, 7 digits)
* ``geo_rs.geojson``          63 Regiões de Saúde (``RS_ID``, ``RS_NOME``)
* ``geo_rras.geojson``        19 Redes Regionais de Atenção à Saúde (``RRAS_ID``, ``RRAS_NOME``)
* ``geo_drs.geojson``         17 Departamentos Regionais de Saúde (``DRS_ID``, ``DRS_NOME``)
* ``geo_rs_mun_rs.json``      IBGE 6-digit code -> RS id
* ``geo_rras_mun_rras.json``  IBGE 6-digit code -> RRAS id
* ``geo_*_nomes.json``        id -> display name

The ``ref`` tables keep the original GeoJSON plus a ``geometry`` column built
with ``ST_GeomFromGeoJSON`` (native on Databricks, Apache Sedona elsewhere).
The municipality -> DRS link has no lookup file, so it is derived with a
spatial join in ``gold.municipios_saude``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from open_bricks_map.config import ObmConfig
from open_bricks_map.geodesy import geojson_area_km2

Row = dict[str, Any]

TABLES: dict[str, dict[str, Any]] = {
    "municipios": {
        "comment": (
            "Municípios do Estado de São Paulo com Região de Saúde (RS) e RRAS. Fonte: SES-SP."
        ),
        "columns": {
            "cd_mun": "Código IBGE do município com 7 dígitos.",
            "cd_mun6": "Código IBGE com 6 dígitos (sem dígito verificador), usado pelo DATASUS.",
            "rs_id": "Identificador da Região de Saúde.",
            "rs_nome": "Nome da Região de Saúde.",
            "rras_id": "Número da Rede Regional de Atenção à Saúde (1 a 19).",
            "rras_nome": "Nome da RRAS.",
            "area_km2": "Área aproximada em km² (cálculo geodésico sobre WGS84).",
            "geometry_geojson": "Limite do município em GeoJSON (WGS84).",
        },
    },
    "regioes_saude": {
        "comment": "As 63 Regiões de Saúde do Estado de São Paulo. Fonte: SES-SP.",
        "columns": {
            "rs_id": "Identificador da Região de Saúde.",
            "rs_nome": "Nome da Região de Saúde.",
            "rras_id": "RRAS a que a Região de Saúde pertence.",
            "rras_nome": "Nome da RRAS.",
            "qtd_municipios": "Quantidade de municípios na Região de Saúde.",
            "area_km2": "Área aproximada em km² (cálculo geodésico sobre WGS84).",
            "geometry_geojson": "Limite da Região de Saúde em GeoJSON (WGS84).",
        },
    },
    "rras": {
        "comment": "As 19 Redes Regionais de Atenção à Saúde (RRAS) de SP. Fonte: SES-SP.",
        "columns": {
            "rras_id": "Número da RRAS (1 a 19).",
            "rras_nome": "Nome da RRAS.",
            "qtd_municipios": "Quantidade de municípios na RRAS.",
            "area_km2": "Área aproximada em km² (cálculo geodésico sobre WGS84).",
            "geometry_geojson": "Limite da RRAS em GeoJSON (WGS84).",
        },
    },
    "drs": {
        "comment": "Os 17 Departamentos Regionais de Saúde (DRS) de SP. Fonte: SES-SP.",
        "columns": {
            "drs_id": "Número do DRS (1 a 17).",
            "drs_nome": "Nome do DRS.",
            "area_km2": "Área aproximada em km² (cálculo geodésico sobre WGS84).",
            "geometry_geojson": "Limite do DRS em GeoJSON (WGS84).",
        },
    },
}

GEOMETRY_COMMENT = "Geometria (GEOMETRY, SRID 4326) gerada com ST_GeomFromGeoJSON."

GOLD_MUNICIPIOS_COLUMNS: dict[str, str] = {
    **{k: v for k, v in TABLES["municipios"]["columns"].items() if k != "geometry_geojson"},
    "drs_id": "Número do DRS (1 a 17), obtido por junção espacial.",
    "drs_nome": "Nome do Departamento Regional de Saúde (DRS).",
    "geometry": GEOMETRY_COMMENT,
}


class DataQualityError(ValueError):
    """Raised when the input files are inconsistent with each other."""


def _read(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _features(path: Path) -> list[Mapping[str, Any]]:
    data = _read(path)
    if data.get("type") != "FeatureCollection":
        raise DataQualityError(f"{path.name}: expected a GeoJSON FeatureCollection")
    return data["features"]


def _geojson(feature: Mapping[str, Any]) -> str:
    return json.dumps(feature["geometry"], separators=(",", ":"))


def _area(feature: Mapping[str, Any]) -> float:
    return round(geojson_area_km2(feature["geometry"]), 3)


def load_layers(data_dir: str | Path) -> dict[str, list[Row]]:
    """Read and cross-check the SES-SP files. Returns rows per ``ref`` table."""
    d = Path(data_dir)
    rs_by_mun: dict[str, str] = _read(d / "geo_rs_mun_rs.json")
    rras_by_mun: dict[str, str] = _read(d / "geo_rras_mun_rras.json")
    rs_names: dict[str, str] = _read(d / "geo_rs_rs_nomes.json")
    rras_names: dict[str, str] = _read(d / "geo_rras_rras_nomes.json")

    municipios: list[Row] = []
    problems: list[str] = []
    for f in _features(d / "geo_municipios.geojson"):
        cd_mun = str(f["properties"]["CD_MUN"])
        cd6 = cd_mun[:6]
        rs_id, rras_id = rs_by_mun.get(cd6), rras_by_mun.get(cd6)
        if rs_id is None or rras_id is None:
            problems.append(f"município {cd_mun} sem RS/RRAS")
            continue
        municipios.append(
            {
                "cd_mun": cd_mun,
                "cd_mun6": cd6,
                "rs_id": rs_id,
                "rs_nome": rs_names.get(rs_id, rs_id),
                "rras_id": int(rras_id),
                "rras_nome": rras_names.get(str(int(rras_id)), f"RRAS {int(rras_id):02d}"),
                "area_km2": _area(f),
                "geometry_geojson": _geojson(f),
            }
        )

    # Each Região de Saúde must belong to exactly one RRAS.
    rras_of_rs: dict[str, set[int]] = {}
    count_rs: dict[str, int] = {}
    count_rras: dict[int, int] = {}
    for m in municipios:
        rras_of_rs.setdefault(m["rs_id"], set()).add(m["rras_id"])
        count_rs[m["rs_id"]] = count_rs.get(m["rs_id"], 0) + 1
        count_rras[m["rras_id"]] = count_rras.get(m["rras_id"], 0) + 1
    for rs_id, rras in rras_of_rs.items():
        if len(rras) > 1:
            problems.append(f"RS {rs_id} aparece em mais de uma RRAS: {sorted(rras)}")

    regioes: list[Row] = []
    for f in _features(d / "geo_rs.geojson"):
        rs_id = str(f["properties"]["RS_ID"])
        if rs_id not in rras_of_rs:
            problems.append(f"RS {rs_id} sem municípios")
            continue
        (rras_id,) = rras_of_rs[rs_id]
        regioes.append(
            {
                "rs_id": rs_id,
                "rs_nome": f["properties"].get("RS_NOME") or rs_names.get(rs_id, rs_id),
                "rras_id": rras_id,
                "rras_nome": rras_names.get(str(rras_id), f"RRAS {rras_id:02d}"),
                "qtd_municipios": count_rs[rs_id],
                "area_km2": _area(f),
                "geometry_geojson": _geojson(f),
            }
        )

    rras_rows: list[Row] = []
    for f in _features(d / "geo_rras.geojson"):
        rras_id = int(f["properties"]["RRAS_ID"])
        rras_rows.append(
            {
                "rras_id": rras_id,
                "rras_nome": f["properties"].get("RRAS_NOME") or f"RRAS {rras_id:02d}",
                "qtd_municipios": count_rras.get(rras_id, 0),
                "area_km2": _area(f),
                "geometry_geojson": _geojson(f),
            }
        )

    drs_rows = [
        {
            "drs_id": int(f["properties"]["DRS_ID"]),
            "drs_nome": f["properties"]["DRS_NOME"],
            "area_km2": _area(f),
            "geometry_geojson": _geojson(f),
        }
        for f in _features(d / "geo_drs.geojson")
    ]

    if problems:
        raise DataQualityError("; ".join(problems))
    return {
        "municipios": sorted(municipios, key=lambda r: r["cd_mun"]),
        "regioes_saude": sorted(regioes, key=lambda r: r["rs_id"]),
        "rras": sorted(rras_rows, key=lambda r: r["rras_id"]),
        "drs": sorted(drs_rows, key=lambda r: r["drs_id"]),
    }


def _sql_str(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def ref_table_sql(cfg: ObmConfig, name: str, source_view: str) -> list[str]:
    """CTAS + column comments for one ``ref`` table built from a temp view."""
    meta = TABLES[name]
    fq = cfg.table("ref", name)
    stmts = [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA COMMENT {_sql_str(meta['comment'])} AS "
        f"SELECT *, ST_SetSRID(ST_GeomFromGeoJSON(geometry_geojson), 4326) AS geometry "
        f"FROM {source_view}"
    ]
    for col, text in {**meta["columns"], "geometry": GEOMETRY_COMMENT}.items():
        stmts.append(f"ALTER TABLE {fq} ALTER COLUMN {col} COMMENT {_sql_str(text)}")
    return stmts


def gold_municipios_saude_sql(
    cfg: ObmConfig, interior_point: str = "ST_PointOnSurface"
) -> list[str]:
    """Municipalities enriched with DRS via spatial join (interior point within DRS)."""
    if interior_point not in ("ST_PointOnSurface", "ST_Centroid"):
        raise ValueError(f"Unsupported interior point function: {interior_point!r}")
    fq = cfg.table("gold", "municipios_saude")
    mun, drs = cfg.table("ref", "municipios"), cfg.table("ref", "drs")
    comment = (
        "Municípios de SP com Região de Saúde, RRAS e DRS. O DRS é obtido por junção "
        "espacial (ponto interno do município contido no polígono do DRS)."
    )
    return [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA COMMENT {_sql_str(comment)} AS "
        "SELECT m.cd_mun, m.cd_mun6, m.rs_id, m.rs_nome, m.rras_id, m.rras_nome, m.area_km2, "
        "d.drs_id, d.drs_nome, m.geometry "
        f"FROM {mun} m LEFT JOIN {drs} d "
        f"ON ST_Contains(d.geometry, {interior_point}(m.geometry))",
    ] + [
        f"ALTER TABLE {fq} ALTER COLUMN {col} COMMENT {_sql_str(text)}"
        for col, text in GOLD_MUNICIPIOS_COLUMNS.items()
    ]


def write_tables(spark, cfg: ObmConfig, layers: Mapping[str, list[Row]]) -> list[str]:
    """Create the ``ref`` tables and ``gold.municipios_saude``. Returns table names."""
    from pyspark.sql.types import (
        DoubleType,
        IntegerType,
        StringType,
        StructField,
        StructType,
    )

    int_cols = {"rras_id", "drs_id", "qtd_municipios"}
    types = {c: IntegerType() for c in int_cols} | {"area_km2": DoubleType()}
    created = []
    for name, rows in layers.items():
        cols = list(TABLES[name]["columns"])
        schema = StructType([StructField(c, types.get(c, StringType())) for c in cols])
        view = f"_obm_src_{name}"
        spark.createDataFrame([[r[c] for c in cols] for r in rows], schema).createOrReplaceTempView(
            view
        )
        for stmt in ref_table_sql(cfg, name, view):
            spark.sql(stmt)
        created.append(cfg.table("ref", name))
    from open_bricks_map.spatial import interior_point_function

    for stmt in gold_municipios_saude_sql(cfg, interior_point_function(spark)):
        spark.sql(stmt)
    created.append(cfg.table("gold", "municipios_saude"))
    return created
