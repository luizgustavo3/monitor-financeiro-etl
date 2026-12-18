-- =====================================================================
-- Monitor de Indicadores Financeiros (ETL) - Consultas de negócio
-- Banco: data/financeiro.db (SQLite). Rode com:
--   sqlite3 data/financeiro.db < sql/analises.sql
-- Compatível com MySQL 8; as únicas adaptações estão indicadas nos comentários.
-- Convenção: retornos e volatilidade em %; volatilidade anualizada (x raiz de 252).
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1) Qual ativo teve o MAIOR e o MENOR retorno no período?
--    Usa o retorno acumulado do último pregão de cada ativo.
--    Técnicas: CTE, JOIN, subconsulta, CASE WHEN.
-- ---------------------------------------------------------------------
WITH periodo AS (
    SELECT id_ativo, MIN(data) AS data_ini, MAX(data) AS data_fim
    FROM fato_cotacoes
    GROUP BY id_ativo
),
retorno AS (
    SELECT a.ticker, a.nome, a.tipo, p.data_ini, p.data_fim,
           f.retorno_acumulado_pct AS retorno_pct
    FROM periodo p
    JOIN fato_cotacoes f ON f.id_ativo = p.id_ativo AND f.data = p.data_fim
    JOIN dim_ativos   a ON a.id_ativo = p.id_ativo
)
SELECT ticker, nome, tipo, data_ini, data_fim,
       ROUND(retorno_pct, 2) AS retorno_periodo_pct,
       CASE WHEN retorno_pct = (SELECT MAX(retorno_pct) FROM retorno) THEN 'MAIOR retorno'
            WHEN retorno_pct = (SELECT MIN(retorno_pct) FROM retorno) THEN 'MENOR retorno'
            ELSE '-' END AS destaque
FROM retorno
ORDER BY retorno_pct DESC;


-- ---------------------------------------------------------------------
-- 2) Qual o risco (volatilidade) por tipo de ativo?
--    Média e pico da volatilidade de 30 pregões, com classificação de perfil.
--    Técnicas: JOIN, GROUP BY, agregações, CASE WHEN.
-- ---------------------------------------------------------------------
SELECT a.tipo,
       COUNT(DISTINCT a.id_ativo)         AS qtd_ativos,
       ROUND(AVG(f.volatilidade_30d), 2)  AS vol_media_anualizada_pct,
       ROUND(MAX(f.volatilidade_30d), 2)  AS vol_pico_pct,
       CASE WHEN AVG(f.volatilidade_30d) < 15 THEN 'Baixa'
            WHEN AVG(f.volatilidade_30d) < 30 THEN 'Moderada'
            ELSE 'Alta' END               AS perfil_risco
FROM fato_cotacoes f
JOIN dim_ativos a ON a.id_ativo = f.id_ativo
WHERE f.volatilidade_30d IS NOT NULL
GROUP BY a.tipo
ORDER BY vol_media_anualizada_pct DESC;


-- ---------------------------------------------------------------------
-- 3) Em que mês cada ativo teve sua maior alta?
--    Retorno mensal = fechamento do último pregão do mês / fechamento do mês anterior - 1.
--    O 1º mês da janela fica de fora (não há mês anterior para comparar).
--    Técnicas: CTEs encadeadas, funções de janela (LAG, ROW_NUMBER), GROUP BY.
--    MySQL 8: troque strftime('%Y-%m', data) por DATE_FORMAT(data, '%Y-%m').
-- ---------------------------------------------------------------------
WITH fim_mes AS (
    SELECT id_ativo, strftime('%Y-%m', data) AS mes, MAX(data) AS ultimo_pregao
    FROM fato_cotacoes
    GROUP BY id_ativo, strftime('%Y-%m', data)
),
fechamento_mes AS (
    SELECT m.id_ativo, m.mes, f.fechamento
    FROM fim_mes m
    JOIN fato_cotacoes f ON f.id_ativo = m.id_ativo AND f.data = m.ultimo_pregao
),
mensal AS (
    SELECT id_ativo, mes,
           (fechamento / LAG(fechamento) OVER (PARTITION BY id_ativo ORDER BY mes) - 1) * 100 AS retorno_mensal_pct
    FROM fechamento_mes
),
ranking AS (
    SELECT id_ativo, mes, retorno_mensal_pct,
           ROW_NUMBER() OVER (PARTITION BY id_ativo ORDER BY retorno_mensal_pct DESC) AS posicao
    FROM mensal
    WHERE retorno_mensal_pct IS NOT NULL
)
SELECT a.ticker, a.tipo, r.mes AS mes_maior_alta, ROUND(r.retorno_mensal_pct, 2) AS alta_mensal_pct
FROM ranking r
JOIN dim_ativos a ON a.id_ativo = r.id_ativo
WHERE r.posicao = 1
ORDER BY r.retorno_mensal_pct DESC;


-- ---------------------------------------------------------------------
-- 4) Comparação com a média móvel de 30 dias (sinal de tendência).
--    Em quantos % dos pregões o preço ficou ACIMA da média móvel e qual a situação hoje?
--    Técnicas: JOIN, GROUP BY, SUM(CASE WHEN ...), subconsulta correlacionada.
-- ---------------------------------------------------------------------
SELECT a.ticker, a.tipo,
       COUNT(*)                                                         AS pregoes_com_mm30,
       SUM(CASE WHEN f.fechamento > f.media_movel_30d THEN 1 ELSE 0 END) AS pregoes_acima_mm30,
       ROUND(100.0 * SUM(CASE WHEN f.fechamento > f.media_movel_30d THEN 1 ELSE 0 END) / COUNT(*), 1)
                                                                        AS pct_pregoes_acima_mm30,
       (SELECT CASE WHEN u.fechamento > u.media_movel_30d THEN 'Acima da MM30 (tendência de alta)'
                    ELSE 'Abaixo da MM30 (tendência de baixa)' END
        FROM fato_cotacoes u
        WHERE u.id_ativo = a.id_ativo AND u.media_movel_30d IS NOT NULL
        ORDER BY u.data DESC LIMIT 1)                                   AS situacao_atual
FROM fato_cotacoes f
JOIN dim_ativos a ON a.id_ativo = f.id_ativo
WHERE f.media_movel_30d IS NOT NULL
GROUP BY a.id_ativo, a.ticker, a.tipo
ORDER BY pct_pregoes_acima_mm30 DESC;


-- ---------------------------------------------------------------------
-- 5) Quem valeu mais a pena que a renda fixa? Ativos vs. Selic e IPCA no período.
--    Selic acumulada tem base 0 na 1ª data de cotação; o IPCA é o acumulado dos meses da janela.
--    Atenção: a Selic/IPCA usados são os últimos publicados pelo BCB (podem ter 1-2 dias/1 mês de atraso).
--    Técnicas: CTEs, JOIN com tabela de fatos macro, CASE WHEN, aritmética entre agregados.
-- ---------------------------------------------------------------------
WITH ultimo_selic AS (
    SELECT acumulado_pct FROM fato_indicadores_macro
    WHERE indicador = 'SELIC' ORDER BY data DESC LIMIT 1
),
ultimo_ipca AS (
    SELECT acumulado_pct FROM fato_indicadores_macro
    WHERE indicador = 'IPCA' ORDER BY data DESC LIMIT 1
),
retorno AS (
    SELECT f.id_ativo, f.retorno_acumulado_pct AS retorno_pct
    FROM fato_cotacoes f
    WHERE f.data = (SELECT MAX(data) FROM fato_cotacoes WHERE id_ativo = f.id_ativo)
)
SELECT a.ticker, a.tipo,
       ROUND(r.retorno_pct, 2)                         AS retorno_ativo_pct,
       ROUND(s.acumulado_pct, 2)                       AS selic_periodo_pct,
       ROUND(i.acumulado_pct, 2)                       AS ipca_periodo_pct,
       ROUND(r.retorno_pct - s.acumulado_pct, 2)       AS excesso_sobre_selic_pp,
       CASE WHEN r.retorno_pct > s.acumulado_pct THEN 'Superou a Selic'
            WHEN r.retorno_pct > i.acumulado_pct THEN 'Bateu a inflação, mas perdeu da Selic'
            ELSE 'Perdeu para a inflação' END          AS veredito
FROM retorno r
JOIN dim_ativos a ON a.id_ativo = r.id_ativo
CROSS JOIN ultimo_selic s
CROSS JOIN ultimo_ipca i
ORDER BY excesso_sobre_selic_pp DESC;
