# ADR 0002: Editor colaborativo de mapas (estilo OpenStreetMap)

- **Status:** aceito (2026-12-17)
- **Complementa:** [ADR 0001](0001-apache-stack-on-databricks.md). A frase "sem servidor GIS
  próprio" continua valendo para análise; a edição ganha um banco transacional próprio.

## Contexto
O OPEN BRICKS MAP já traz o OpenStreetMap e as camadas da SES-SP para tabelas Delta. Falta o lado
colaborativo: desenhar polígonos, importar e converter mapas, carregar imagens de satélite e revisar
edições de várias pessoas, como no OSM. Delta Lake é ótimo para análise, mas não para gravar um
vértice por clique com controle de versão por elemento e respostas em milissegundos.

## Decisão
1. **Editor próprio** em React + MapLibre GL JS + Terra Draw, servido por uma Databricks App
   (FastAPI). Não embutimos iD nem Rapid agora: eles exigem a API 0.6 do OSM inteira. Uma API
   compatível pode vir depois para JOSM e iD.
2. **Banco de edição em Postgres + PostGIS:** Lakebase no Databricks, PostGIS comum fora dele
   (Docker). Esquema `obm_edit`, migrações SQL versionadas no pacote (`obm-edit-migrate`).
3. **Modelo de dados do OSM:** nós, vias e relações com tags, versão por elemento, histórico
   completo e changesets (comentário, fonte, autor, bbox). Um polígono simples é uma via fechada
   com tags de área; um polígono com buracos é uma relação `type=multipolygon`.
4. **Concorrência otimista:** alterar ou apagar exige a versão atual do elemento; versão diferente
   é conflito (como o HTTP 409 da API do OSM). Um upload de changeset é uma transação: tudo ou nada.
5. **IDs:** elementos novos recebem IDs a partir de 10^15 (sequências próprias), longe dos IDs do
   OSM (hoje na casa de 10^10). Elementos importados do OSM mantêm o ID original. No upload, IDs
   negativos são provisórios e a resposta devolve o ID definitivo de cada um.
6. **Delta continua sendo a fonte da análise:** edições aprovadas são publicadas no `gold` por job
   (etapa 5); dashboards, Genie e Alerts não leem o Postgres.
7. **Identidade e permissão:** a App usa autorização em nome do usuário; o Unity Catalog decide o
   que cada pessoa lê. Papéis de edição (mapeador, revisor, administrador) vêm de grupos (etapa 7).

## Consequências
- Nova dependência opcional: `psycopg` (extra `edit`). O núcleo Spark segue sem ela.
- O Lakebase precisa estar habilitado no workspace; sem ele, a App aponta para um PostGIS externo.
- Validação topológica básica já no banco: polígono inválido (ex.: autointerseção) é recusado.
- Dados derivados do OSM seguem a ODbL; cada camada terá sua licença registrada (etapa 7).

## Plano
Oito etapas, um PR cada: (1) modelo de edição, (2) visualizador como Databricks App, (3) editor de
desenho, (4) importar, converter e exportar, (5) publicação no Delta, (6) imagens de satélite,
(7) colaboração e governança, (8) GeoAI como módulo de parceiro.
