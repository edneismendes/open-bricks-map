# ADR 0001: Ecossistema Apache em Python sobre Databricks

- **Status:** aceito (2026-12-15)

## Contexto
A ideia inicial considerava C. O público-alvo (comunidade Databricks) e a meta de virar módulo do
workspace Databricks pedem integração direta com Spark, Delta Lake e Unity Catalog.

## Decisão
Usar Python (PySpark) com Apache Sedona e Delta/Parquet; Scala apenas se houver necessidade de
desempenho em UDFs. Usar o Spatial SQL nativo do Databricks quando disponível e Sedona fora dele.

## Consequências
- Instalação via Databricks Asset Bundle e wheel Python.
- Sem servidor GIS próprio: visualização via AI/BI Dashboards e bibliotecas web abertas.
