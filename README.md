# OPEN BRICKS MAP

**GIS open source sobre o Databricks Lakehouse.** Transforma dados geográficos em inteligência
estratégica para governos, empresas e instituições de ensino, usando OpenStreetMap, Apache Sedona,
Delta Lake e Unity Catalog, sem licenças proprietárias de GIS.

> 🇬🇧 English summary below.

> **Status:** pré-alfa (v0.1.0.dev0). Fundação, regiões de saúde de SP e ingestão do OpenStreetMap prontas; análises e dashboards vêm a seguir.

## Por que existe

Plataformas como ArcGIS são poderosas mas caras, e a comunidade Databricks trabalha com Apache e
open source. O Databricks já oferece Spatial SQL nativo (tipos `GEOMETRY`/`GEOGRAPHY` e funções
`ST_`) e mapas nos dashboards AI/BI. O OPEN BRICKS MAP é a camada aberta que faltava:

- **Dados abertos do mundo:** OpenStreetMap (Nós, Vias e Relações) pronto para análise em Delta Lake.
- **Governança desde o início:** catálogo, schemas, tags e permissões no Unity Catalog.
- **Nativo Databricks:** tabelas pensadas para AI/BI Dashboards, Genie, Alerts e preparação visual de dados.
- **Portável:** o mesmo SQL `ST_` roda fora do Databricks com Apache Sedona.
- **Extensível:** módulos de parceiros (fontes de dados, análises, camadas) via contrato de plugin.

## Arquitetura

```
 Fontes                Bronze            Silver                    Gold / Ref                 Consumo
 ─────────             ──────            ──────                    ──────────                 ───────
 OSM PBF        ──►    arquivos   ──►    osm_nodes          ──►    camadas temáticas   ──►    AI/BI Dashboards (mapas)
 GeoJSON (ex.:         brutos            osm_ways                  (saúde, educação…)         Genie (perguntas em PT)
 regiões de saúde)     (Volumes)         osm_relations             regiões de referência      Alerts
 CSV / APIs                              (WKB → GEOMETRY)          agregações H3              Módulos de parceiros
                       └──────────── governado pelo Unity Catalog (tags, grants, linhagem) ────────────┘
```

Detalhes em [docs/architecture.md](docs/architecture.md).

## Começando

### No Databricks (recomendado)

Requer um workspace com Unity Catalog e a [Databricks CLI](https://docs.databricks.com/dev-tools/cli/).

```bash
git clone https://github.com/edneismendes/open-bricks-map.git
cd open-bricks-map
databricks bundle deploy -t dev
databricks bundle run obm_setup_catalog -t dev
databricks bundle run obm_load_ref_sp_saude -t dev   # regiões de saúde de SP
databricks bundle run obm_ingest_osm -t dev          # OpenStreetMap (Sudeste, Geofabrik)
```

O segundo job carrega as camadas da SES-SP (645 municípios, 63 Regiões de Saúde, 19 RRAS e 17 DRS)
em `ref` e cria `gold.municipios_saude`, onde o DRS de cada município vem de uma junção espacial.
Requer as funções `ST_` nativas (Databricks Runtime 17.1+ ou serverless).

O terceiro baixa o extrato OSM do Sudeste para o Volume `bronze.raw`, lê o PBF com o Apache Sedona e
monta `silver.osm_nodes`, `silver.osm_ways` (linhas e polígonos), `silver.osm_relations` e
`gold.osm_poi`: hospitais, clínicas, farmácias, escolas, estações etc., cada um com município,
Região de Saúde, RRAS e DRS. Ele usa um cluster de job (Databricks Runtime 17.3) com o jar do
Sedona; troque o extrato com `--var osm_pbf_url=...` e a VM com `--var node_type_id=...`.

O primeiro cria o catálogo `open_bricks_map` com os schemas `dev_bronze`, `dev_silver`, `dev_gold` e `dev_ref`.
Variáveis úteis: `--var catalog=meu_catalogo`, `--var reader_groups=analistas`,
`--var writer_groups=engenharia_dados`.

### Dentro de um lakehouse corporativo (catálogos existentes)

Se sua organização já tem catálogos por camada (ex.: `empresa_raw`, `empresa_staging`,
`empresa_curated`), mapeie cada camada para um deles e não crie catálogos. As variáveis entram
no `deploy`:

```bash
databricks bundle deploy -t dev \
  --var="create_catalog=false" \
  --var="catalog_bronze=empresa_raw" --var="catalog_silver=empresa_staging" \
  --var="catalog_gold=empresa_curated" --var="catalog_ref=empresa_curated"
```

Os schemas ficam como `empresa_raw.dev_bronze`, `empresa_staging.dev_silver`,
`empresa_curated.dev_gold` e `empresa_curated.dev_ref` (no alvo `prod`, sem o prefixo `dev_`).
Nomes que começam com dígito são aceitos (o SQL gerado usa crases).

Sem permissão de `CREATE CATALOG`? Use um catálogo existente e veja o SQL antes de aplicar:

```bash
pip install -e .
obm-setup-catalog --catalog meu_catalogo --skip-create-catalog --dry-run
```

### Localmente (Spark + Sedona)

Requer Python 3.10+ e Java 17+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[local,dev]"
./scripts/ci.sh          # lint + testes + wheel (o mesmo que o CI)
./scripts/ci.sh --full   # inclui integração com Delta Lake + Sedona (baixa os jars uma vez)
```

### Editor colaborativo (em construção)

Um editor web no estilo OpenStreetMap para desenhar polígonos, importar e converter mapas e usar
imagens de satélite, com edições versionadas e revisadas. A base já existe: o banco de edição em
PostGIS (Lakebase no Databricks), com changesets, versões e histórico. Veja
[docs/editor.md](docs/editor.md) e o [ADR 0002](docs/adr/0002-editor-colaborativo.md).

O mapa já roda como Databricks App (`databricks bundle deploy -t dev --var="warehouse_id=<id>"`
e `databricks bundle run obm_map_app -t dev`) ou localmente com os GeoJSON da SES-SP.

```bash
pip install -e ".[edit]" && docker compose up -d postgis
PGHOST=localhost PGDATABASE=obm PGUSER=obm PGPASSWORD=obm obm-edit-migrate
```

## Roteiro

| Fase | Entrega | Status |
|------|---------|--------|
| 1 | Fundação: pacote Python, Unity Catalog, Asset Bundle, CI | ✅ |
| 2a | Camada de referência: regiões de saúde de SP (municípios, RS, RRAS, DRS) | ✅ |
| 2b | Ingestão OSM (PBF → Delta: nós, vias, relações, pontos de interesse por região de saúde) | ✅ |
| 3 | Análises (H3, proximidade, cobertura), dashboard AI/BI, espaço Genie, Alerts | 🔜 |
| 4 | Contrato de módulos de parceiros e proposta de integração ao workspace Databricks | ⏳ |
| E1 | Editor colaborativo: banco de edição (nós, vias, relações, changesets, histórico) em PostGIS/Lakebase | ✅ |
| E2 | Editor: Databricks App com o mapa das camadas da SES-SP e dos pontos do OSM, como o usuário logado | ✅ |
| E3–E8 | Editor: desenho de polígonos, importar/converter/exportar, publicação no Delta, imagens de satélite, revisão e governança, GeoAI | ⏳ |

## Contribuindo

Contribuições são bem-vindas! Leia [CONTRIBUTING.md](CONTRIBUTING.md) e [GOVERNANCE.md](GOVERNANCE.md).

## Licenças

- Código: [Apache License 2.0](LICENSE).
- Dados OpenStreetMap: © colaboradores do OpenStreetMap, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/).
  Quem publicar mapas derivados deve exibir a atribuição "© OpenStreetMap contributors".

Databricks, Delta Lake e Apache Sedona são marcas de seus respectivos titulares. Este é um projeto
comunitário, sem afiliação oficial com a Databricks.

---

## 🇬🇧 English

**OPEN BRICKS MAP** is an open source GIS platform on the Databricks Lakehouse. It brings
OpenStreetMap (nodes, ways, relations) into Delta Lake with Apache Sedona, governs it with Unity
Catalog, and shapes it for AI/BI Dashboards, Genie and Alerts, as an open alternative to
proprietary GIS stacks. Partner modules can plug in new data sources, analyses and map layers.

Quick start on Databricks: `databricks bundle deploy -t dev && databricks bundle run obm_setup_catalog -t dev`.
Local development: `pip install -e ".[local,dev]" && pytest` (Python 3.10+, Java 17+).

Code is Apache-2.0; OpenStreetMap data is © OpenStreetMap contributors under the ODbL.
