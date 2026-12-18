"""Etapa 3 - CARGA.

Cria as tabelas no SQLite (data/financeiro.db) e carrega os CSVs processados.
É idempotente: rodar várias vezes não duplica registros (upsert pela chave primária).

O schema usa só tipos e construções comuns a SQLite e MySQL 8 (IDs explícitos, sem AUTOINCREMENT).
"""
import sqlite3
import sys

import pandas as pd

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS dim_ativos (
    id_ativo  INTEGER      NOT NULL PRIMARY KEY,
    ticker    VARCHAR(20)  NOT NULL UNIQUE,
    nome      VARCHAR(100) NOT NULL,
    tipo      VARCHAR(20)  NOT NULL
);

CREATE TABLE IF NOT EXISTS fato_cotacoes (
    id_ativo              INTEGER NOT NULL,
    data                  DATE    NOT NULL,
    abertura              DOUBLE,
    maxima                DOUBLE,
    minima                DOUBLE,
    fechamento            DOUBLE  NOT NULL,
    volume                BIGINT,
    retorno_diario_pct    DOUBLE,
    retorno_acumulado_pct DOUBLE,
    media_movel_30d       DOUBLE,
    volatilidade_30d      DOUBLE,
    PRIMARY KEY (id_ativo, data),
    FOREIGN KEY (id_ativo) REFERENCES dim_ativos (id_ativo)
);

CREATE TABLE IF NOT EXISTS fato_indicadores_macro (
    indicador         VARCHAR(10) NOT NULL,
    data              DATE        NOT NULL,
    valor             DOUBLE      NOT NULL,
    acumulado_pct     DOUBLE,
    acumulado_12m_pct DOUBLE,
    PRIMARY KEY (indicador, data)
);

CREATE INDEX IF NOT EXISTS idx_cotacoes_data ON fato_cotacoes (data);
"""

# Upsert: se a chave já existe, atualiza os valores (preços ajustados podem mudar com novos proventos).
# Equivalente no MySQL: INSERT ... ON DUPLICATE KEY UPDATE col = VALUES(col)
UPSERT_ATIVOS = """
INSERT OR IGNORE INTO dim_ativos (id_ativo, ticker, nome, tipo) VALUES (?, ?, ?, ?)
"""
UPSERT_COTACOES = """
INSERT INTO fato_cotacoes (id_ativo, data, abertura, maxima, minima, fechamento, volume,
                           retorno_diario_pct, retorno_acumulado_pct, media_movel_30d, volatilidade_30d)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (id_ativo, data) DO UPDATE SET
    abertura = excluded.abertura, maxima = excluded.maxima, minima = excluded.minima,
    fechamento = excluded.fechamento, volume = excluded.volume,
    retorno_diario_pct = excluded.retorno_diario_pct,
    retorno_acumulado_pct = excluded.retorno_acumulado_pct,
    media_movel_30d = excluded.media_movel_30d, volatilidade_30d = excluded.volatilidade_30d
"""
UPSERT_MACRO = """
INSERT INTO fato_indicadores_macro (indicador, data, valor, acumulado_pct, acumulado_12m_pct)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT (indicador, data) DO UPDATE SET
    valor = excluded.valor, acumulado_pct = excluded.acumulado_pct,
    acumulado_12m_pct = excluded.acumulado_12m_pct
"""


def registros(df):
    """DataFrame -> lista de tuplas com NaN convertido em NULL (None)."""
    return list(df.astype(object).where(df.notna(), None).itertuples(index=False, name=None))


def contar(con, tabela):
    return con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]


def carregar(con, tabela, sql, df):
    antes = contar(con, tabela)
    con.executemany(sql, registros(df))
    con.commit()
    depois = contar(con, tabela)
    print(f"  {tabela}: {len(df)} linhas lidas | {depois - antes} novas | {len(df) - (depois - antes)} já existiam (atualizadas) | total {depois}")


def main():
    config.aviso_demo()
    config.garantir_pastas()
    arquivos = ["dim_ativos.csv", "cotacoes_processadas.csv", "indicadores_macro.csv"]
    faltando = [a for a in arquivos if not (config.PROC_DIR / a).exists()]
    if faltando:
        print(f"[ERRO NA CARGA] CSVs processados ausentes: {faltando}. Rode a etapa 02_transform.py antes.")
        sys.exit(1)

    dim = pd.read_csv(config.PROC_DIR / "dim_ativos.csv")
    cot = pd.read_csv(config.PROC_DIR / "cotacoes_processadas.csv")
    macro = pd.read_csv(config.PROC_DIR / "indicadores_macro.csv")
    cot = cot.merge(dim[["id_ativo", "ticker"]], on="ticker", how="inner")
    cot = cot[["id_ativo", "data", "abertura", "maxima", "minima", "fechamento", "volume",
               "retorno_diario_pct", "retorno_acumulado_pct", "media_movel_30d", "volatilidade_30d"]]

    print(f"[1/3] Banco: {config.DB_PATH}")
    con = sqlite3.connect(config.DB_PATH)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.executescript(SCHEMA)
        print("[2/3] Tabelas criadas/verificadas. Carregando dados (upsert)...")
        carregar(con, "dim_ativos", UPSERT_ATIVOS, dim[["id_ativo", "ticker", "nome", "tipo"]])
        carregar(con, "fato_cotacoes", UPSERT_COTACOES, cot)
        carregar(con, "fato_indicadores_macro", UPSERT_MACRO,
                 macro[["indicador", "data", "valor", "acumulado_pct", "acumulado_12m_pct"]])
        print("[3/3] Carga concluída.")
    except sqlite3.Error as e:
        con.rollback()
        print(f"[ERRO NA CARGA] {e}")
        sys.exit(1)
    finally:
        con.close()


if __name__ == "__main__":
    main()
