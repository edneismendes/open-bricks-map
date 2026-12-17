# Editor colaborativo / Collaborative editor

O editor segue o modelo do OpenStreetMap: **nós** (pontos), **vias** (linhas e polígonos) e
**relações** (polígonos com buracos e agrupamentos), cada um com tags, versão e histórico, sempre
editados dentro de um **changeset** (autor, comentário e fonte). A decisão está no
[ADR 0002](adr/0002-editor-colaborativo.md).

> **Status:** etapa 1 de 8, o banco de edição e as regras. A Databricks App com o mapa vem na etapa 2.

## Como um desenho vira dados

| Desenho no mapa | Vira no banco |
|---|---|
| Ponto | 1 nó com tags |
| Linha | nós + 1 via aberta com tags |
| Polígono | nós + 1 via fechada com tags de área (`area=yes` se nenhuma tag já indicar área) |
| Polígono com buracos ou multipolígono | nós + vias sem tags + 1 relação `type=multipolygon` (`outer`/`inner`) |

`open_bricks_map.edit.model.geometry_to_changes` faz essa conversão a partir de GeoJSON.

## Regras de edição

- Um envio é **tudo ou nada**: qualquer erro desfaz o envio inteiro.
- Elementos novos usam IDs negativos provisórios (`-1`, `-2`...); a resposta traz o ID definitivo.
  IDs novos começam em 10^15, longe dos IDs do OSM, para que dados importados do OSM mantenham o seu.
- Alterar ou apagar exige a **versão** que você editou; se outra pessoa salvou antes, é conflito.
- Não dá para apagar um nó usado por uma via, nem uma via ou relação usada por uma relação.
- Polígono inválido (ex.: autointerseção) é recusado com o motivo do PostGIS.
- Limites da API do OSM: 2.000 nós por via, tags até 255 caracteres, 10.000 mudanças por envio.

## Banco de edição

Tabelas no schema `obm_edit`: `changesets`, `nodes`, `ways`, `way_nodes`, `relations`,
`relation_members` (estado atual) e `node_history`, `way_history`, `relation_history` (todas as
versões). A geometria das vias é derivada dos nós (`obm_edit.way_geometry`).

### Localmente (Docker)

```bash
pip install -e ".[edit,dev]"
docker compose up -d postgis
export PGHOST=localhost PGPORT=5432 PGDATABASE=obm PGUSER=obm PGPASSWORD=obm
obm-edit-migrate                     # cria ou atualiza o schema obm_edit
OBM_TEST_PG_DSN="postgresql://obm:obm@localhost:5432/obm" pytest -m postgis
```

Os testes apagam e recriam o schema `obm_edit`: use só um banco de teste.

### No Databricks (Lakebase)

O Lakebase oferece as extensões `postgis`, `postgis_raster` e `pgrouting`. O arquivo
[`resources/optional/lakebase.yml`](../resources/optional/lakebase.yml) cria um projeto Lakebase
pelo Asset Bundle; ele não entra no deploy padrão porque o Lakebase é cobrado enquanto roda.
Depois de criado, rode `obm-edit-migrate` com os dados de conexão do diálogo "Connect" do
Lakebase (o token OAuth vai em `PGPASSWORD`).

## Exemplo em Python

```python
import psycopg
from open_bricks_map.edit.model import geometry_to_changes
from open_bricks_map.edit.store import EditStore

with psycopg.connect(autocommit=True) as conn:
    store = EditStore(conn)
    cs = store.open_changeset(
        "ana@example.org", comment="Território da UBS Vila X", source="desenho"
    )
    polygon = {
        "type": "Polygon",
        "coordinates": [[[-46.65, -23.55], [-46.64, -23.55], [-46.64, -23.54], [-46.65, -23.55]]],
    }
    diff = store.apply(
        cs, "ana@example.org", geometry_to_changes(polygon, {"name": "Território 1"})
    )
    store.close_changeset(cs, "ana@example.org")
```
