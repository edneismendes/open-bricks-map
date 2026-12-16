# Governança / Governance

## Projeto / Project

- **Mantenedores (maintainers):** revisam e mesclam PRs, publicam versões e definem o roteiro.
  Mantenedor inicial: @edneismendes.
- **Contribuidores:** qualquer pessoa que abre issues ou PRs. Contribuidores ativos podem ser
  convidados a mantenedores.
- **Decisões:** por consenso nas issues/PRs; mudanças de arquitetura entram como ADR em `docs/adr/`.
- **Módulos de parceiros:** vivem em repositórios próprios e se integram pelo contrato de plugin
  (fase 4). Parceiros mantêm seus módulos; o núcleo permanece Apache-2.0.

## Dados / Data

A governança de dados usa o Unity Catalog:

| Camada | Conteúdo | Acesso padrão |
|--------|----------|---------------|
| `bronze` | arquivos brutos | escrita: engenharia |
| `silver` | elementos OSM limpos | escrita: engenharia |
| `gold` | tabelas analíticas | leitura: analistas, Genie |
| `ref` | camadas de referência | leitura: analistas, Genie |

Todas as camadas recebem tags (`project`, `medallion_layer`) para rastreio, custos e políticas.
Dados sensíveis nunca entram no catálogo público do projeto; integrações com dados restritos
(ex.: saúde) devem usar catálogos próprios da instituição com suas políticas de acesso.
