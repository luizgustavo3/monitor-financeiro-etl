# Monitor de Indicadores Financeiros (ETL)

Pipeline ETL em Python que coleta dados financeiros reais (Banco Central e Yahoo Finance), limpa e trata os dados, armazena tudo em um banco relacional e entrega arquivos prontos para um dashboard no Power BI, além de gráficos para divulgação.

> **Projeto de portfólio** para estágio em Análise de Dados. Não é recomendação de investimento.

---

## 1. Problema de negócio

Quem investe em ações e fundos imobiliários (FIIs) costuma fazer uma pergunta simples: **"vale a pena correr o risco da renda variável, ou a Selic já paga mais?"**

Responder isso exige juntar fontes diferentes (cotações de mercado e indicadores macroeconômicos), colocá-las na mesma base de tempo e calcular métricas comparáveis. Este projeto automatiza esse trabalho e responde, com dados dos últimos 24 meses:

1. Qual ativo teve o maior e o menor retorno? Algum superou a Selic (proxy do CDI)?
2. Quanto de risco (volatilidade) cada tipo de ativo carrega?
3. Qual foi o melhor mês de cada ativo?
4. Os preços estão acima ou abaixo da tendência (média móvel de 30 dias)?
5. O juro real (Selic descontada a inflação) está positivo ou negativo?

**Ativos monitorados:** PETR4, BBAS3 (ações), HGLG11, MXRF11 (FIIs) e Ibovespa (referência de mercado).

---

## 2. Arquitetura do pipeline

```
  FONTES                 EXTRACT              TRANSFORM               LOAD                  SAÍDAS
┌───────────────┐    ┌──────────────┐    ┌────────────────┐    ┌───────────────┐    ┌────────────────────┐
│ API BCB (SGS) │───▶│ 01_extract   │───▶│ 02_transform   │───▶│ 03_load       │───▶│ SQLite             │
│  Selic (11)   │    │ requests     │    │ pandas / numpy │    │ sqlite3       │    │ data/financeiro.db │
│  IPCA (433)   │    │ + retries    │    │ limpeza + KPIs │    │ upsert        │    └─────────┬──────────┘
├───────────────┤    │              │    │                │    │ (sem duplicar)│              │
│ Yahoo Finance │───▶│ yfinance     │    │                │    └───────────────┘              ▼
│  cotações 24m │    └──────┬───────┘    └───────┬────────┘                          ┌────────────────────┐
└───────────────┘           ▼                    ▼                                   │ 04_visualize       │
                     data/raw/*.csv      data/processed/*.csv ──────────────────────▶│ images/*.png       │
                     (backup bruto)      (prontos p/ Power BI)                       └────────────────────┘
```

| Etapa | Script | O que faz |
|---|---|---|
| Extração | `scripts/01_extract.py` | Busca Selic diária e IPCA mensal na API do BCB e 24 meses de cotações no yfinance. Tem timeout, 3 tentativas e mensagens de erro claras. Salva o bruto em `data/raw/`. |
| Transformação | `scripts/02_transform.py` | Padroniza colunas em snake_case, datas em ISO (`YYYY-MM-DD`), remove duplicatas, trata nulos e calcula os KPIs. Salva em `data/processed/`. |
| Carga | `scripts/03_load.py` | Cria as tabelas e faz upsert no SQLite. Rodar várias vezes **não duplica** registros. |
| Visualização | `scripts/04_visualize.py` | Lê o banco e gera 2 gráficos PNG em `images/`. |
| Orquestração | `main.py` | Roda 01 → 02 → 03 → 04 em sequência, para na primeira falha e imprime um resumo do banco. |

### KPIs calculados

| KPI | Definição |
|---|---|
| `retorno_diario_pct` | Variação percentual do fechamento em relação ao pregão anterior. |
| `retorno_acumulado_pct` | Variação desde o 1º pregão da janela (base 0%). |
| `media_movel_30d` | Média do fechamento nos últimos 30 pregões. |
| `volatilidade_30d` | Desvio-padrão dos retornos diários em 30 pregões, anualizado (× √252). |
| `max_drawdown_pct` | Maior queda do preço a partir de um topo anterior (em `kpis_ativos.csv`). |
| `selic_acumulada_pct` | Selic diária composta, com base 0 na 1ª data de cotação (proxy do CDI). |
| `acumulado_12m_pct` | Selic e IPCA acumulados em 12 meses (juros compostos). |

### Modelo de dados

```
dim_ativos (1) ────────< (N) fato_cotacoes          fato_indicadores_macro
 id_ativo  PK               id_ativo  PK/FK          indicador PK  ('SELIC' | 'IPCA')
 ticker    UNIQUE           data      PK             data      PK
 nome                       abertura, maxima,        valor              (% ao dia | % ao mês)
 tipo                       minima, fechamento       acumulado_pct
                            volume                   acumulado_12m_pct
                            retorno_diario_pct
                            retorno_acumulado_pct
                            media_movel_30d
                            volatilidade_30d
```

O schema usa só tipos e construções comuns a SQLite e MySQL 8 (`VARCHAR`, `DOUBLE`, `DATE`, `BIGINT`, IDs explícitos, chaves primárias compostas). Para migrar para MySQL, o único ajuste no `03_load.py` é o upsert: `ON CONFLICT ... DO UPDATE` vira `ON DUPLICATE KEY UPDATE col = VALUES(col)`. Nas consultas, `strftime('%Y-%m', data)` vira `DATE_FORMAT(data, '%Y-%m')`.

---

## 3. Como rodar localmente

Pré-requisito: Python 3.10 ou superior.

```bash
# 1. Entre na pasta e crie um ambiente virtual
cd monitor-financeiro-etl
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 2. Instale as dependências
pip install -r requirements.txt

# 3. Rode o pipeline completo
python main.py
```

Ao final, você terá:

- `data/financeiro.db`: banco SQLite com as 3 tabelas;
- `data/processed/*.csv`: arquivos para o Power BI;
- `images/*.png`: gráficos para o README e o LinkedIn.

Para rodar uma etapa isolada: `python scripts/02_transform.py` (cada etapa lê o que a anterior gravou).

**Rodar as consultas SQL:**

```bash
sqlite3 data/financeiro.db < sql/analises.sql
```

Sem o CLI do sqlite3, use o DB Browser for SQLite ou o Python (`pandas.read_sql`).

**Modo demonstração (sem internet):** `python main.py --demo` gera dados **sintéticos** em `data_demo/` e `images_demo/` (pastas ignoradas pelo Git) e marca os gráficos com a marca d'água "DADOS SINTÉTICOS". Serve só para testar o pipeline; nunca publique esses números.

---

## 4. Principais insights

Período analisado: `18/12/2024` a `18/12/2026`.

1. **Maior e menor retorno** (consulta 1): `PETR4.SA` liderou o período com **+38,07%**, superando levemente o Ibovespa (**+36,67%**). Na outra ponta, `BBAS3.SA` registrou o pior desempenho (**-31,65%**).
2. **Risco por tipo de ativo** (consulta 2): a volatilidade média anualizada das ações foi de **29,99%** (classificada como moderada, com pico de **103,96%**), contra **18,74%** do Ibovespa e **9,05%** dos FIIs (baixa).
3. **Melhor mês de cada ativo** (consulta 3): `PETR4.SA` teve sua maior alta em **03/2026 (+23,75%)**; `BBAS3.SA` em **01/2026 (+15,05%)**; `^BVSP` em **01/2026 (+12,56%)**; `HGLG11.SA` em **04/2025 (+6,03%)**; e `MXRF11.SA` em **02/2026 (+4,94%)**.
4. **Tendência atual** (consulta 4): apenas **1 dos 5 ativos** (`HGLG11.SA`) fechou o último pregão acima da média móvel de 30 dias. No acumulado dos 469 pregões, `MXRF11.SA` operou acima da MM30 em **71,9%** do tempo, seguido por Ibovespa (**62,9%**) e `PETR4.SA` (**57,1%**).
5. **Renda variável vs. renda fixa** (consulta 5): a Selic acumulou **+30,32%** e o IPCA **+9,49%** no período. Apenas **2 ativos** superaram a Selic (`PETR4.SA` com **+7,75 p.p.** e Ibovespa com **+6,35 p.p.**). `MXRF11.SA` (**+21,65%**) e `HGLG11.SA` (**+17,51%**) bateram a inflação, mas perderam da Selic; já `BBAS3.SA` perdeu para a inflação.
---

## 5. Resultados visuais

Os prints abaixo aparecem depois que você rodar o pipeline (os arquivos são gerados em `images/`).

**Retorno acumulado dos ativos vs. Selic**

![Retorno acumulado](images/retorno_acumulado.png)

**Selic vs. IPCA (acumulado em 12 meses)**

![Selic vs IPCA](images/selic_vs_ipca.png)

**Dashboard no Power BI** _(adicione aqui o print do seu dashboard, por exemplo `images/dashboard_powerbi.png`)_

---

## 6. Usando os CSVs no Power BI

Em **Obter dados > Texto/CSV**, importe os arquivos de `data/processed/`:

| Arquivo | Granularidade | Uso sugerido |
|---|---|---|
| `dim_ativos.csv` | 1 linha por ativo | Tabela de dimensão (filtros por tipo e nome). |
| `cotacoes_processadas.csv` | ativo × dia | Linhas de preço, média móvel e volatilidade. |
| `comparativo_retorno.csv` | ativo × dia | Retorno acumulado vs. Selic acumulada (gráfico de linhas). |
| `indicadores_macro.csv` | indicador × dia/mês | Selic vs. IPCA. |
| `kpis_ativos.csv` | 1 linha por ativo | Cartões e tabela-resumo (retorno, volatilidade, drawdown). |

Relacionamento: `dim_ativos[ticker]` (1) → (N) `cotacoes_processadas[ticker]`, `comparativo_retorno[ticker]` e `kpis_ativos[ticker]`.

**Atenção ao formato:** os CSVs usam ponto como separador decimal e vírgula como separador de colunas. Se o Power BI estiver em português, ao importar escolha a localidade **Inglês (Estados Unidos)** em *Transformar dados > Localidade* para os números não virarem texto.

Visuais sugeridos: linhas (retorno acumulado × data, por ativo, com a Selic), cartões (maior retorno, volatilidade média), barras (volatilidade por tipo) e segmentador por tipo de ativo.

---

## 7. Decisões técnicas e limitações

- **Preços ajustados:** o yfinance é usado com `auto_adjust=True`, ou seja, os preços já consideram dividendos e desdobramentos. Isso é importante para FIIs, que pagam rendimentos mensais; sem o ajuste, o retorno ficaria subestimado.
- **Selic como proxy do CDI:** a Selic diária (SGS 11) é usada como referência de renda fixa. O CDI real é ligeiramente menor, mas a diferença é pequena.
- **Defasagem do IPCA:** o IPCA é divulgado com cerca de um mês de atraso, então o último mês pode não estar disponível. Por isso a coleta traz 12 meses extras de Selic e IPCA, necessários para calcular o acumulado de 12 meses desde o primeiro mês da janela.
- **Nulos:** preços ausentes são repetidos por até 3 pregões (feriados e falhas pontuais); o que sobrar sem fechamento é descartado e contabilizado no log da etapa 02.
- **Idempotência:** a chave primária composta (`id_ativo + data` e `indicador + data`) e o upsert garantem que reexecutar o pipeline atualiza os dados sem duplicá-los.
- **Rede:** a API do BCB e o Yahoo Finance precisam de acesso à internet. O yfinance usa uma API não oficial do Yahoo, que pode mudar ou limitar requisições; se falhar, atualize com `pip install -U yfinance` e rode de novo.

## 8. Próximos passos

- Agendar a execução diária (Agendador de Tarefas do Windows ou `cron`).
- Incluir mais ativos e outros indicadores do SGS (câmbio, CDI).
- Migrar a carga para MySQL.
- Adicionar testes automatizados para as funções de transformação.

---

## Estrutura do repositório

```
monitor-financeiro-etl/
├── data/
│   ├── raw/          # backups brutos em CSV
│   └── processed/    # CSVs finais prontos para o Power BI
├── scripts/
│   ├── config.py         # configurações compartilhadas (ativos, séries, pastas)
│   ├── 01_extract.py
│   ├── 02_transform.py
│   ├── 03_load.py
│   └── 04_visualize.py
├── sql/analises.sql  # 5 consultas de negócio
├── images/           # gráficos gerados
├── main.py           # orquestrador
├── requirements.txt
└── README.md
```

**Tecnologias:** Python 3 · pandas · numpy · requests · yfinance · SQLite · matplotlib · seaborn · SQL · Power BI

**Fontes de dados:** [API SGS do Banco Central do Brasil](https://dadosabertos.bcb.gov.br/) · Yahoo Finance (via yfinance)
