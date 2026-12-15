# Arquitetura / Architecture

## Princípios

1. **Lakehouse primeiro:** tudo é tabela Delta governada pelo Unity Catalog; nada de servidor GIS separado.
2. **Spatial SQL padrão:** usamos funções `ST_` (nativas no Databricks, Apache Sedona fora dele),
   então análises são SQL portável e o Genie consegue gerá-las.
3. **Modelo OSM fiel:** Nós, Vias e Relações são preservados no silver (com tags, versões e membros);
   a geometria é derivada, não substitui o modelo.
4. **Lógica pura testável:** regras de negócio (classificação de tags, geração de SQL) sem dependência de Spark.
5. **Extensível por módulos:** parceiros adicionam fontes, análises e camadas sem tocar no núcleo.

## Camadas

| Camada | Tabelas (planejadas) | Observações |
|--------|----------------------|-------------|
| bronze | Volume `raw` com `.osm.pbf`, `.geojson` | Arquivos imutáveis, com data de captura |
| silver | `osm_nodes`, `osm_ways`, `osm_relations` | Esquemas em `open_bricks_map.osm.schema`; geometria em WKB |
| gold | `municipios_saude` (RS + RRAS + DRS por junção espacial), `poi`, `roads`, `areas`, agregações H3 | Tipo `GEOMETRY`, comentários de coluna para o Genie |
| ref | `municipios`, `regioes_saude`, `rras`, `drs` | Camadas da SES-SP carregadas de GeoJSON (`data/ref/sp_saude`) |

## Integração com Databricks

- **Unity Catalog:** catálogo, schemas, tags e grants via `obm-setup-catalog` (job do Asset Bundle).
- **AI/BI Dashboards:** mapas de pontos e coropléticos sobre tabelas gold.
- **Genie:** espaço com tabelas gold/ref e instruções em português.
- **Alerts:** consultas SQL sobre gold (ex.: região sem cobertura de serviço).
- **Visual Data Prep / Lakeflow:** pipelines declarativos para atualização incremental do OSM.

## Pacote Python

```
src/open_bricks_map/
├── config.py     # nomes de catálogo/schemas, validação de identificadores
├── catalog.py    # SQL de setup do Unity Catalog (schemas, tags, grants)
├── spark.py      # SparkSession no Databricks ou local com Sedona
├── cli.py        # entry points (jobs do Asset Bundle)
├── ref/
│   └── sp_saude.py # regiões de saúde de SP: validação, tabelas ref e gold
└── osm/
    ├── schema.py # esquemas Spark de nós, vias e relações
    └── tags.py   # classificação temática e heurística de áreas
```
