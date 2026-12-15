# Regiões de saúde do Estado de São Paulo

Camadas de referência da Secretaria de Estado da Saúde de São Paulo (SES-SP), em WGS84.

| Arquivo | Conteúdo | Feições |
|---------|----------|---------|
| `geo_municipios.geojson` | Limites municipais (`CD_MUN`, código IBGE com 7 dígitos) | 645 |
| `geo_rs.geojson` | Regiões de Saúde (`RS_ID`, `RS_NOME`) | 63 |
| `geo_rras.geojson` | Redes Regionais de Atenção à Saúde (`RRAS_ID`, `RRAS_NOME`) | 19 |
| `geo_drs.geojson` | Departamentos Regionais de Saúde (`DRS_ID`, `DRS_NOME`) | 17 |
| `geo_rs_mun_rs.json` | Código IBGE de 6 dígitos → Região de Saúde | 645 |
| `geo_rras_mun_rras.json` | Código IBGE de 6 dígitos → RRAS | 645 |
| `geo_rs_rs_nomes.json`, `geo_rras_rras_nomes.json` | Nomes de exibição | |

Carregados por `obm-load-ref-sp-saude` nas tabelas `ref.municipios`, `ref.regioes_saude`,
`ref.rras`, `ref.drs` e `gold.municipios_saude` (DRS obtido por junção espacial).

Fonte: SES-SP, sobre a malha municipal do IBGE. Dados públicos de limites administrativos.
