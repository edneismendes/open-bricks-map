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
| bronze | Volume `raw` (`.osm.pbf`), `osm_elements` | Leitura do PBF com o Apache Sedona (`osmpbf`), com `source` e `ingested_at` |
| silver | `osm_nodes`, `osm_ways`, `osm_relations` | Esquemas em `open_bricks_map.osm.schema`; nós viram pontos, vias viram linhas ou polígonos (`missing_nodes` > 0 quando o recorte cortou nós) |
| gold | `municipios_saude`, `osm_poi`, `estabelecimentos_saude` (tipo padronizado, só SP), `indicadores_saude_municipio` (nome, área, contagens, densidade), `saude_h3` (resolução 7), `status_ingestao` | Tipo `GEOMETRY`, comentários em português; consumidas pelo dashboard, alerta e Genie |
| ref | `municipios`, `regioes_saude`, `rras`, `drs` | Camadas da SES-SP carregadas de GeoJSON (`data/ref/sp_saude`) |

## Integração com Databricks

- **Unity Catalog:** catálogo, schemas, tags e grants via `obm-setup-catalog` (job do Asset Bundle).
- **AI/BI Dashboards:** mapas de pontos e coropléticos sobre tabelas gold.
- **Genie:** espaço com tabelas gold e instruções em português ([guia](genie.md)).
- **Alerts:** `obm_osm_desatualizado` avisa quando a última ingestão do OSM passa de 35 dias.
- **Dashboard:** `dashboards/saude_sp.lvdash.json`, publicado pelo bundle.
- **Visual Data Prep / Lakeflow:** pipelines declarativos para atualização incremental do OSM.

## Pacote Python

```
src/open_bricks_map/
├── config.py     # nomes de catálogo/schemas, validação de identificadores
├── catalog.py    # SQL de setup do Unity Catalog (schemas, tags, grants)
├── spark.py      # SparkSession no Databricks ou local com Sedona
├── cli.py        # entry points (jobs do Asset Bundle)
├── analytics/
│   └── saude.py  # indicadores de saúde, H3 e status (gold)
├── geodesy.py    # área geodésica em km² sem dependências
├── spatial.py    # compatibilidade de funções ST_/H3 (Databricks x Sedona)
├── ref/
│   └── sp_saude.py # regiões de saúde de SP: validação, tabelas ref e gold
└── osm/
    ├── schema.py # esquemas Spark de nós, vias e relações
    ├── pipeline.py # PBF -> bronze -> silver -> gold (SQL ST_ portável)
    └── tags.py   # classificação temática e heurística de áreas
```

## Limitações conhecidas

- Geometria de relações (multipolígonos) ainda não é montada; as relações ficam com membros e papéis.
- A leitura do PBF exige o jar do Sedona, então o job de ingestão usa cluster clássico (não serverless).
