# Espaço Genie: "Saúde SP no mapa"

O Genie responde em português a perguntas sobre a oferta de serviços de saúde em SP, usando as
tabelas gold do OPEN BRICKS MAP. Todas as tabelas e colunas já têm descrições em português no
Unity Catalog, que o Genie usa para entender os dados.

> A criação de espaços Genie pelo Asset Bundle ainda é experimental (exige o modo de deploy
> `direct`). Por isso, por enquanto o espaço é criado pela interface, em cerca de 5 minutos.

## 1. Criar o espaço

1. No workspace, abra **Genie › New**.
2. Em **Tables**, adicione (troque `<catalogo_gold>` e o prefixo, ex.: `dev_`):
   - `<catalogo_gold>.dev_gold.indicadores_saude_municipio`
   - `<catalogo_gold>.dev_gold.estabelecimentos_saude`
   - `<catalogo_gold>.dev_gold.saude_h3`
   - `<catalogo_gold>.dev_gold.municipios_saude`
3. Escolha o mesmo SQL warehouse do dashboard.
4. Título: **Saúde SP no mapa**. Descrição: *Oferta de serviços de saúde por município,
   Região de Saúde, RRAS e DRS do Estado de São Paulo (OpenStreetMap + SES-SP).*

## 2. Instruções gerais (cole em *Instructions*)

```
Responda sempre em português do Brasil.
Os dados vêm do OpenStreetMap (mapeamento colaborativo) e das regiões oficiais da SES-SP.
Ausência de um estabelecimento no mapa não significa que ele não exista; mencione isso quando
a pergunta for sobre falta de serviços.
Hierarquia regional: município -> Região de Saúde (rs_nome, 63) -> RRAS (rras_nome, 19);
o DRS (drs_nome, 17) é outra divisão administrativa da SES-SP.
"UBS", "posto de saúde" e "clínica" correspondem a tipo = 'UBS / Clínica'.
"Hospital" corresponde a tipo = 'Hospital'; "farmácia" e "drogaria" a tipo = 'Farmácia'.
Para densidade use servicos_por_1000km2. Para nomes de municípios use nome_municipio e,
se estiver nulo, cd_mun (código IBGE).
Quando o usuário pedir mapa, inclua as colunas latitude e longitude.
```

## 3. Perguntas de exemplo (cole em *Sample questions*)

- Quantos hospitais existem em cada DRS?
- Quais municípios da Região de Saúde de Sorocaba não têm hospital mapeado?
- Quais são os 10 municípios com menor oferta de serviços de saúde por área?
- Mostre no mapa as UBS e clínicas da RRAS 06.
- Quantas farmácias há em Campinas?
- Qual DRS tem mais estabelecimentos de saúde por 1.000 km²?

## 4. Consultas confiáveis (opcional, em *SQL queries*)

Municípios sem hospital mapeado numa Região de Saúde:

```sql
SELECT coalesce(nome_municipio, cd_mun) AS municipio, area_km2, qtd_servicos
FROM indicadores_saude_municipio
WHERE sem_hospital_mapeado AND rs_nome = :regiao_de_saude
ORDER BY area_km2 DESC;
```

Hospitais por DRS:

```sql
SELECT drs_nome, count(*) AS hospitais
FROM estabelecimentos_saude
WHERE tipo = 'Hospital'
GROUP BY drs_nome
ORDER BY hospitais DESC;
```
