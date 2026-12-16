"""OpenStreetMap medallion pipeline: PBF -> bronze -> silver -> gold.

* **bronze.osm_elements**: rows exactly as read by Apache Sedona's ``osmpbf``
  data source, plus ``source`` and ``ingested_at``.
* **silver.osm_nodes / osm_ways / osm_relations**: one table per OSM element
  type. Nodes get a point geometry; ways get a line or polygon geometry
  assembled from their nodes (``missing_nodes`` > 0 when the extract cut them).
* **gold.osm_poi**: points of interest with a thematic ``category`` (from
  :mod:`open_bricks_map.osm.tags`), linked to município, Região de Saúde, RRAS
  and DRS by a spatial join with ``gold.municipios_saude`` when it exists.

All geometries are WGS84 (SRID 4326), the same as the ``ref`` layers, because
Databricks refuses spatial predicates between different SRIDs.

Only portable functions are used (``ST_Point``, ``ST_GeomFromWKT``, ``ST_SetSRID``,
``ST_PointOnSurface``, ``ST_Contains``), so the same code runs on Databricks
(native Spatial SQL) and on any Spark with Apache Sedona.

Reading PBF needs the Sedona jar on the cluster (the ``osmpbf`` data source is
registered by the jar alone; no Sedona SQL registration is needed on Databricks).
"""

from __future__ import annotations

from open_bricks_map.config import ObmConfig
from open_bricks_map.osm.tags import AREA_KEYS, CATEGORY_RULES

_COMMON = "id, version, timestamp, changeset, uid, user, tags"


def _sql_str(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def category_sql(tags: str = "tags") -> str:
    """SQL ``CASE`` equivalent to :func:`open_bricks_map.osm.tags.classify`."""
    whens = []
    for category, key, values in CATEGORY_RULES:
        val = f"{tags}[{_sql_str(key)}]"
        cond = f"{val} IS NOT NULL AND {val} <> 'no'"
        if values is not None:
            cond += f" AND {val} IN ({', '.join(_sql_str(v) for v in sorted(values))})"
        whens.append(f"WHEN {cond} THEN {_sql_str(category)}")
    return "CASE " + " ".join(whens) + " END"


def subtype_sql(tags: str = "tags") -> str:
    """The tag value that decided the category (e.g. ``hospital``, ``pharmacy``)."""
    whens = []
    for _category, key, values in CATEGORY_RULES:
        val = f"{tags}[{_sql_str(key)}]"
        cond = f"{val} IS NOT NULL AND {val} <> 'no'"
        if values is not None:
            cond += f" AND {val} IN ({', '.join(_sql_str(v) for v in sorted(values))})"
        whens.append(f"WHEN {cond} THEN {val}")
    return "CASE " + " ".join(whens) + " END"


def is_area_sql(tags: str = "tags", closed: str = "is_closed") -> str:
    """SQL equivalent to :func:`open_bricks_map.osm.tags.is_area`."""
    any_key = " OR ".join(f"{tags}[{_sql_str(k)}] IS NOT NULL" for k in sorted(AREA_KEYS))
    return (
        f"CASE WHEN NOT coalesce({closed}, false) OR {tags} IS NULL THEN false "
        f"WHEN {tags}['area'] = 'no' THEN false "
        f"WHEN {tags}['area'] = 'yes' THEN true "
        f"WHEN {tags}['highway'] IS NOT NULL OR {tags}['barrier'] IS NOT NULL THEN false "
        f"ELSE ({any_key}) END"
    )


def bronze_sql(cfg: ObmConfig, source_view: str, source: str) -> list[str]:
    fq = cfg.table("bronze", "osm_elements")
    return [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA "
        f"COMMENT {_sql_str('Elementos OSM brutos lidos do PBF (Apache Sedona osmpbf).')} AS "
        f"SELECT *, {_sql_str(source)} AS source, current_timestamp() AS ingested_at "
        f"FROM {source_view}"
    ]


def silver_sql(cfg: ObmConfig) -> list[str]:
    bronze = cfg.table("bronze", "osm_elements")
    nodes, ways = cfg.table("silver", "osm_nodes"), cfg.table("silver", "osm_ways")
    relations = cfg.table("silver", "osm_relations")
    return [
        f"CREATE OR REPLACE TABLE {nodes} USING DELTA "
        f"COMMENT {_sql_str('Nós OSM: pontos com coordenadas e tags.')} AS "
        f"SELECT {_COMMON}, location.latitude AS lat, location.longitude AS lon, "
        "ST_SetSRID(ST_Point(location.longitude, location.latitude), 4326) AS geometry "
        f"FROM {bronze} WHERE kind = 'node'",
        # Ways: order node coordinates by position and build WKT, then geometry.
        f"CREATE OR REPLACE TABLE {ways} USING DELTA "
        f"COMMENT {_sql_str('Vias OSM: linhas ou polígonos montados a partir dos nós.')} AS "
        "WITH w AS ("
        f"  SELECT {_COMMON}, refs AS node_refs, "
        "  size(refs) > 3 AND refs[0] = element_at(refs, -1) AS is_closed "
        f"  FROM {bronze} WHERE kind = 'way'"
        "), wr AS ("
        "  SELECT w.id, p.pos, p.ref FROM w LATERAL VIEW posexplode(w.node_refs) p AS pos, ref"
        "), pts AS ("
        f"  SELECT wr.id, wr.pos, n.lon, n.lat FROM wr LEFT JOIN {nodes} n ON n.id = wr.ref"
        "), agg AS ("
        "  SELECT id, count_if(lon IS NULL) AS missing_nodes, "
        "  array_join(transform(array_sort(collect_list(struct(pos, lon, lat))), "
        "    x -> concat(CAST(CAST(x.lon AS DECIMAL(10, 7)) AS STRING), ' ', "
        "CAST(CAST(x.lat AS DECIMAL(10, 7)) AS STRING))), ', ') AS coords "
        "  FROM pts GROUP BY id"
        "), typed AS ("
        f"  SELECT w.*, {is_area_sql('w.tags', 'w.is_closed')} AS is_area, "
        "  agg.missing_nodes, agg.coords FROM w JOIN agg ON agg.id = w.id"
        ") "
        f"SELECT {_COMMON}, node_refs, is_closed, is_area, CAST(missing_nodes AS INT) "
        "AS missing_nodes, "
        "CASE WHEN missing_nodes > 0 OR size(node_refs) < 2 THEN NULL "
        "WHEN is_area THEN ST_GeomFromWKT(concat('POLYGON((', coords, '))'), 4326) "
        "ELSE ST_GeomFromWKT(concat('LINESTRING(', coords, ')'), 4326) END AS geometry "
        "FROM typed",
        f"CREATE OR REPLACE TABLE {relations} USING DELTA "
        f"COMMENT {_sql_str('Relações OSM: membros (nós, vias, relações) com papéis.')} AS "
        f"SELECT {_COMMON}, "
        "transform(arrays_zip(refs, ref_types, ref_roles), "
        "  m -> named_struct('type', lower(m.ref_types), 'ref', m.refs, 'role', m.ref_roles)) "
        f"AS members FROM {bronze} WHERE kind = 'relation'",
    ]


def gold_poi_sql(
    cfg: ObmConfig, with_regions: bool = True, interior_point: str = "ST_PointOnSurface"
) -> list[str]:
    """Points of interest (tagged nodes and areas) with category and health regions.

    Areas become points with ``interior_point`` (see :mod:`open_bricks_map.spatial`).
    """
    if interior_point not in ("ST_PointOnSurface", "ST_Centroid"):
        raise ValueError(f"Unsupported interior point function: {interior_point!r}")
    nodes, ways = cfg.table("silver", "osm_nodes"), cfg.table("silver", "osm_ways")
    poi = cfg.table("gold", "osm_poi")
    base = (
        f"SELECT 'node' AS osm_type, id AS osm_id, tags, ST_SetSRID(geometry, 4326) AS geometry "
        f"FROM {nodes} "
        f"WHERE size(tags) > 0 AND ({category_sql()}) IS NOT NULL "
        "UNION ALL "
        "SELECT 'way' AS osm_type, id AS osm_id, tags, "
        f"ST_SetSRID({interior_point}(geometry), 4326) AS geometry "
        f"FROM {ways} WHERE is_area AND geometry IS NOT NULL "
        f"AND ({category_sql()}) IS NOT NULL AND ({category_sql()}) NOT IN ('building', 'landuse')"
    )
    cols = (
        f"p.osm_type, p.osm_id, {category_sql('p.tags')} AS category, "
        f"{subtype_sql('p.tags')} AS subtype, p.tags['name'] AS name, p.tags, p.geometry"
    )
    if with_regions:
        mun = cfg.table("gold", "municipios_saude")
        select = (
            f"SELECT {cols}, m.cd_mun, m.rs_id, m.rs_nome, m.rras_id, m.rras_nome, "
            f"m.drs_id, m.drs_nome FROM ({base}) p LEFT JOIN {mun} m "
            "ON ST_Contains(m.geometry, p.geometry)"
        )
    else:
        select = f"SELECT {cols} FROM ({base}) p"
    comment = (
        "Pontos de interesse do OpenStreetMap (saúde, educação, transporte, segurança...) "
        "com município, Região de Saúde, RRAS e DRS."
    )
    stmts = [f"CREATE OR REPLACE TABLE {poi} USING DELTA COMMENT {_sql_str(comment)} AS {select}"]
    col_comments = {
        "osm_type": "Tipo do elemento OSM de origem: node ou way.",
        "osm_id": "Identificador do elemento no OpenStreetMap.",
        "category": "Categoria temática: health, education, public_safety, transport, "
        "road, water, boundary.",
        "subtype": "Valor da tag que definiu a categoria, ex.: hospital, clinic, pharmacy, school.",
        "name": "Nome do lugar (tag name do OSM).",
        "geometry": "Ponto do lugar (GEOMETRY, SRID 4326).",
    }
    if with_regions:
        col_comments.update(
            {
                "cd_mun": "Código IBGE (7 dígitos) do município onde o ponto está.",
                "rs_nome": "Região de Saúde onde o ponto está.",
                "rras_nome": "RRAS onde o ponto está.",
                "drs_nome": "DRS onde o ponto está.",
            }
        )
    for col, text in col_comments.items():
        stmts.append(f"ALTER TABLE {poi} ALTER COLUMN {col} COMMENT {_sql_str(text)}")
    return stmts


def read_pbf(spark, path: str):
    """Read an ``.osm.pbf`` file with Apache Sedona's ``osmpbf`` data source."""
    return spark.read.format("osmpbf").load(path)


STAGES = ("bronze", "silver", "gold")


def run(
    spark,
    cfg: ObmConfig,
    pbf_path: str | None,
    source: str | None = None,
    start_at: str = "bronze",
) -> list[str]:
    """Run bronze -> silver -> gold for one PBF extract. Returns created tables.

    ``start_at="silver"`` or ``"gold"`` reuses the tables already built by an
    earlier run (e.g. to retry only the last stage after a failure).
    """
    from open_bricks_map.spatial import interior_point_function

    if start_at not in STAGES:
        raise ValueError(f"start_at must be one of {STAGES}, got {start_at!r}")
    if start_at == "bronze":
        if not pbf_path:
            raise ValueError("pbf_path is required when starting at bronze")
        view = "_obm_osm_pbf"
        read_pbf(spark, pbf_path).createOrReplaceTempView(view)
        for stmt in bronze_sql(cfg, view, source or pbf_path.rsplit("/", 1)[-1]):
            spark.sql(stmt)
    if start_at in ("bronze", "silver"):
        for stmt in silver_sql(cfg):
            spark.sql(stmt)
    with_regions = spark.catalog.tableExists(cfg.table("gold", "municipios_saude"))
    for stmt in gold_poi_sql(cfg, with_regions, interior_point_function(spark)):
        spark.sql(stmt)
    return [
        cfg.table("bronze", "osm_elements"),
        cfg.table("silver", "osm_nodes"),
        cfg.table("silver", "osm_ways"),
        cfg.table("silver", "osm_relations"),
        cfg.table("gold", "osm_poi"),
    ]
