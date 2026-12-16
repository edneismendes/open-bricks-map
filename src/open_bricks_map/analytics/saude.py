"""Health services analytics for the State of São Paulo.

Builds, from ``gold.osm_poi`` and ``gold.municipios_saude``:

* ``gold.estabelecimentos_saude``: health facilities inside SP with a
  standardised ``tipo`` (Portuguese), coordinates and H3 cell.
* ``gold.indicadores_saude_municipio``: one row per município with name, area,
  counts per ``tipo`` and density, ready for choropleths and Genie.
* ``gold.saude_h3``: counts per H3 cell (resolution 7, ~5 km²) for heat maps.
* ``gold.status_ingestao``: when the OSM data was last ingested (for alerts).

Every table and column gets a Portuguese comment so Genie understands it.
"""

from __future__ import annotations

from open_bricks_map.config import ObmConfig

H3_RESOLUTION = 7

#: (tipo, SQL LIKE patterns over lower(subtype)). Order matters: first match wins.
TIPOS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Hospital", ("%hospital%",)),
    ("Farmácia", ("pharmacy%", "%farm_cia%", "drogaria%")),
    ("Odontologia", ("dentist%", "%odonto%")),
    (
        "Laboratório / Diagnóstico",
        ("laboratory%", "sample_collection%", "medical_imaging%", "%laborat%", "radiology%"),
    ),
    ("Consultório médico", ("doctor%", "%consult_rio%")),
    ("Hemoterapia", ("blood_%", "%hemo%")),
    (
        "UBS / Clínica",
        ("clinic%", "centre%", "polyclinic%", "%b_sica_de_sa_de%", "%ubs%", "%posto%"),
    ),
)
OUTROS = "Outros serviços de saúde"


def _sql_str(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def tipo_sql(subtype: str = "subtype") -> str:
    """SQL ``CASE`` that maps the raw OSM value to a standard ``tipo``."""
    expr = f"lower(trim({subtype}))"
    whens = []
    for tipo, patterns in TIPOS:
        cond = " OR ".join(f"{expr} LIKE {_sql_str(p)}" for p in patterns)
        whens.append(f"WHEN {cond} THEN {_sql_str(tipo)}")
    return "CASE " + " ".join(whens) + f" ELSE {_sql_str(OUTROS)} END"


def tipo_python(subtype: str | None) -> str:
    """Python twin of :func:`tipo_sql` (used in tests and docs)."""
    import fnmatch

    value = (subtype or "").strip().lower()
    for tipo, patterns in TIPOS:
        for p in patterns:
            glob = p.replace("%", "*").replace("_", "?")
            if fnmatch.fnmatchcase(value, glob):
                return tipo
    return OUTROS


# healthcare=yes says nothing; fall back to amenity / speciality in that case.
_RAW_TYPE = (
    "CASE WHEN lower(subtype) = 'yes' "
    "THEN coalesce(tags['amenity'], tags['healthcare:speciality'], subtype) ELSE subtype END"
)


def _is_veterinary(tags: str = "tags") -> str:
    return (
        f"(lower(coalesce({tags}['amenity'], '')) = 'veterinary' "
        f"OR lower(coalesce({tags}['name'], '')) LIKE '%veterin%' "
        f"OR lower(coalesce({tags}['healthcare'], '')) LIKE '%veterin%' "
        f"OR lower(coalesce({tags}['healthcare:speciality'], '')) LIKE '%veterin%')"
    )


def _comments(fq: str, comments: dict[str, str]) -> list[str]:
    return [
        f"ALTER TABLE {fq} ALTER COLUMN {col} COMMENT {_sql_str(text)}"
        for col, text in comments.items()
    ]


def estabelecimentos_sql(cfg: ObmConfig, h3_expr: str) -> list[str]:
    poi = cfg.table("gold", "osm_poi")
    fq = cfg.table("gold", "estabelecimentos_saude")
    comment = (
        "Estabelecimentos de saúde do OpenStreetMap dentro do Estado de São Paulo, com tipo "
        "padronizado, município, Região de Saúde, RRAS, DRS, coordenadas e célula H3. "
        "Dados colaborativos: podem estar incompletos."
    )
    return [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA COMMENT {_sql_str(comment)} AS "
        "SELECT osm_type, osm_id, name AS nome, "
        f"{tipo_sql(_RAW_TYPE)} AS tipo, {_RAW_TYPE} AS tipo_osm, "
        "cd_mun, rs_id, rs_nome, rras_id, rras_nome, drs_id, drs_nome, "
        "ST_Y(geometry) AS latitude, ST_X(geometry) AS longitude, "
        f"{h3_expr} AS h3_r{H3_RESOLUTION}, geometry "
        f"FROM {poi} WHERE category = 'health' AND cd_mun IS NOT NULL "
        f"AND NOT {_is_veterinary()}",
        *_comments(
            fq,
            {
                "nome": "Nome do estabelecimento (tag name do OSM); pode ser nulo.",
                "tipo": "Tipo padronizado: Hospital, UBS / Clínica, Farmácia, Odontologia, "
                "Laboratório / Diagnóstico, Consultório médico, Hemoterapia ou "
                "Outros serviços de saúde.",
                "tipo_osm": "Valor original da tag OSM (amenity ou healthcare).",
                "cd_mun": "Código IBGE (7 dígitos) do município.",
                "rs_nome": "Região de Saúde.",
                "rras_nome": "Rede Regional de Atenção à Saúde (RRAS).",
                "drs_nome": "Departamento Regional de Saúde (DRS).",
                "latitude": "Latitude (WGS84).",
                "longitude": "Longitude (WGS84).",
                f"h3_r{H3_RESOLUTION}": f"Célula H3 de resolução {H3_RESOLUTION} (~5 km²).",
            },
        ),
    ]


def nomes_municipios_sql(cfg: ObmConfig) -> str:
    """Município names from OSM boundaries (admin_level 8 with IBGE code)."""
    rel = cfg.table("silver", "osm_relations")
    return (
        "SELECT tags['IBGE:GEOCODIGO'] AS cd_mun, max(tags['name']) AS nome_municipio "
        f"FROM {rel} WHERE tags['admin_level'] = '8' AND tags['IBGE:GEOCODIGO'] IS NOT NULL "
        "GROUP BY tags['IBGE:GEOCODIGO']"
    )


def indicadores_sql(cfg: ObmConfig, interior_point: str) -> list[str]:
    mun = cfg.table("gold", "municipios_saude")
    est = cfg.table("gold", "estabelecimentos_saude")
    fq = cfg.table("gold", "indicadores_saude_municipio")
    counts = ", ".join(
        f"count_if(tipo = {_sql_str(t)}) AS {col}"
        for t, col in (
            ("Hospital", "qtd_hospitais"),
            ("UBS / Clínica", "qtd_ubs_clinicas"),
            ("Farmácia", "qtd_farmacias"),
            ("Odontologia", "qtd_odontologia"),
            ("Laboratório / Diagnóstico", "qtd_laboratorios"),
        )
    )
    comment = (
        "Indicadores de oferta de serviços de saúde por município de SP (OpenStreetMap): "
        "quantidades por tipo, densidade por 1.000 km² e município sem hospital mapeado."
    )
    return [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA COMMENT {_sql_str(comment)} AS "
        f"WITH e AS (SELECT cd_mun, count(*) AS qtd_servicos, {counts} "
        f"FROM {est} GROUP BY cd_mun), n AS ({nomes_municipios_sql(cfg)}) "
        "SELECT m.cd_mun, n.nome_municipio, m.rs_nome, m.rras_nome, m.drs_nome, "
        "round(m.area_km2, 1) AS area_km2, "
        "coalesce(e.qtd_servicos, 0) AS qtd_servicos, "
        "coalesce(e.qtd_hospitais, 0) AS qtd_hospitais, "
        "coalesce(e.qtd_ubs_clinicas, 0) AS qtd_ubs_clinicas, "
        "coalesce(e.qtd_farmacias, 0) AS qtd_farmacias, "
        "coalesce(e.qtd_odontologia, 0) AS qtd_odontologia, "
        "coalesce(e.qtd_laboratorios, 0) AS qtd_laboratorios, "
        "round(coalesce(e.qtd_servicos, 0) * 1000.0 / m.area_km2, 2) AS servicos_por_1000km2, "
        "coalesce(e.qtd_hospitais, 0) = 0 AS sem_hospital_mapeado, "
        f"ST_Y(ST_SetSRID({interior_point}(m.geometry), 4326)) AS latitude, "
        f"ST_X(ST_SetSRID({interior_point}(m.geometry), 4326)) AS longitude, "
        "m.geometry "
        f"FROM {mun} m LEFT JOIN e ON e.cd_mun = m.cd_mun "
        "LEFT JOIN n ON n.cd_mun = m.cd_mun",
        *_comments(
            fq,
            {
                "cd_mun": "Código IBGE (7 dígitos) do município.",
                "nome_municipio": "Nome do município (limite administrativo do OSM).",
                "area_km2": "Área do município em km².",
                "qtd_servicos": "Total de estabelecimentos de saúde mapeados no OSM.",
                "qtd_hospitais": "Hospitais mapeados no OSM.",
                "qtd_ubs_clinicas": "UBS, postos e clínicas mapeados no OSM.",
                "qtd_farmacias": "Farmácias e drogarias mapeadas no OSM.",
                "servicos_por_1000km2": "Estabelecimentos de saúde por 1.000 km² de área.",
                "sem_hospital_mapeado": "Verdadeiro quando não há hospital mapeado no OSM "
                "(pode ser lacuna do mapeamento, não necessariamente ausência real).",
                "latitude": "Latitude de um ponto interno do município.",
                "longitude": "Longitude de um ponto interno do município.",
            },
        ),
    ]


def saude_h3_sql(cfg: ObmConfig) -> list[str]:
    est = cfg.table("gold", "estabelecimentos_saude")
    fq = cfg.table("gold", "saude_h3")
    h3 = f"h3_r{H3_RESOLUTION}"
    comment = (
        f"Estabelecimentos de saúde agregados em células H3 de resolução {H3_RESOLUTION} "
        "(~5 km²), para mapas de calor de oferta de serviços."
    )
    return [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA COMMENT {_sql_str(comment)} AS "
        f"SELECT {h3}, any_value(drs_nome) AS drs_nome, any_value(rs_nome) AS rs_nome, "
        "round(avg(latitude), 5) AS latitude, round(avg(longitude), 5) AS longitude, "
        "count(*) AS qtd_servicos, count_if(tipo = 'Hospital') AS qtd_hospitais, "
        "count_if(tipo = 'UBS / Clínica') AS qtd_ubs_clinicas "
        f"FROM {est} WHERE {h3} IS NOT NULL GROUP BY {h3}",
        *_comments(
            fq,
            {
                h3: f"Identificador da célula H3 (resolução {H3_RESOLUTION}).",
                "qtd_servicos": "Estabelecimentos de saúde na célula.",
                "qtd_hospitais": "Hospitais na célula.",
            },
        ),
    ]


def status_ingestao_sql(cfg: ObmConfig) -> list[str]:
    bronze = cfg.table("bronze", "osm_elements")
    fq = cfg.table("gold", "status_ingestao")
    comment = "Data da última ingestão do OpenStreetMap (usada no alerta de dados desatualizados)."
    return [
        f"CREATE OR REPLACE TABLE {fq} USING DELTA COMMENT {_sql_str(comment)} AS "
        "SELECT 'osm' AS fonte, max(source) AS arquivo, max(ingested_at) AS ultima_ingestao, "
        f"count(*) AS qtd_elementos FROM {bronze}"
    ]


def build(spark, cfg: ObmConfig) -> list[str]:
    """Create every analytics table. Returns their names."""
    from open_bricks_map.spatial import h3_cell_expression, interior_point_function

    statements = [
        *estabelecimentos_sql(cfg, h3_cell_expression(spark, "geometry", H3_RESOLUTION)),
        *indicadores_sql(cfg, interior_point_function(spark)),
        *saude_h3_sql(cfg),
        *status_ingestao_sql(cfg),
    ]
    for stmt in statements:
        spark.sql(stmt)
    return [
        cfg.table("gold", name)
        for name in (
            "estabelecimentos_saude",
            "indicadores_saude_municipio",
            "saude_h3",
            "status_ingestao",
        )
    ]
