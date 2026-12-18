"""Etapa 2 - TRANSFORMAÇÃO.

Limpa os dados brutos e calcula os KPIs. Saídas em data/processed/ (prontas para o Power BI):
  dim_ativos.csv, cotacoes_processadas.csv, indicadores_macro.csv,
  comparativo_retorno.csv, kpis_ativos.csv
"""
import re
import sys
import unicodedata

import numpy as np
import pandas as pd

import config

COL_MAP = {"date": "data", "open": "abertura", "high": "maxima", "low": "minima",
           "close": "fechamento", "volume": "volume", "ticker": "ticker"}
PRECOS = ["abertura", "maxima", "minima", "fechamento"]


def snake_case(nome):
    nome = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode()
    return re.sub(r"[^0-9a-zA-Z]+", "_", nome).strip("_").lower()


def arredondar(df, casas):
    """Arredonda só as colunas numéricas (evita aviso do pandas com colunas de data)."""
    num = df.select_dtypes("number").columns
    df[num] = df[num].round(casas)
    return df


def transformar_cotacoes():
    df = pd.read_csv(config.RAW_DIR / "cotacoes_raw.csv")
    n_bruto = len(df)
    df = df.rename(columns=snake_case).rename(columns=COL_MAP)

    df["data"] = pd.to_datetime(df["data"], errors="coerce")
    for col in PRECOS + ["volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["data", "ticker"])

    n_dup = int(df.duplicated(["ticker", "data"], keep="last").sum())
    df = (df.drop_duplicates(["ticker", "data"], keep="last")
            .sort_values(["ticker", "data"]).reset_index(drop=True))

    # Nulos: repete o último preço por até 3 pregões (feriado/falha pontual); o que sobrar é descartado
    n_nulos = int(df[PRECOS].isna().sum().sum())
    df[PRECOS] = df.groupby("ticker")[PRECOS].ffill(limit=3)
    antes = len(df)
    df = df.dropna(subset=["fechamento"])
    df = df[df["fechamento"] > 0].copy()
    n_descartadas = antes - len(df)
    for col in ["abertura", "maxima", "minima"]:
        df[col] = df[col].fillna(df["fechamento"])
    df["volume"] = df["volume"].fillna(0).astype("int64")

    # KPIs por ativo
    df["retorno_diario_pct"] = df.groupby("ticker")["fechamento"].pct_change() * 100
    df["retorno_acumulado_pct"] = (df["fechamento"] / df.groupby("ticker")["fechamento"].transform("first") - 1) * 100
    df["media_movel_30d"] = df.groupby("ticker")["fechamento"].transform(
        lambda s: s.rolling(config.JANELA_MM, min_periods=config.JANELA_MM).mean())
    # Volatilidade: desvio-padrão dos retornos diários em 30 pregões, anualizado (x raiz de 252)
    df["volatilidade_30d"] = df.groupby("ticker")["retorno_diario_pct"].transform(
        lambda s: s.rolling(config.JANELA_MM, min_periods=config.JANELA_MM).std()) * np.sqrt(config.DIAS_UTEIS_ANO)

    num = PRECOS + ["retorno_diario_pct", "retorno_acumulado_pct", "media_movel_30d", "volatilidade_30d"]
    df[num] = df[num].round(6)
    print(f"  cotações: {n_bruto} linhas brutas | {n_dup} duplicadas removidas | "
          f"{n_nulos} preços nulos tratados | {n_descartadas} linhas sem fechamento descartadas | {len(df)} finais")
    return df


def ler_bcb(arquivo):
    df = pd.read_csv(config.RAW_DIR / arquivo).rename(columns=snake_case)
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y", errors="coerce")
    df["valor"] = pd.to_numeric(df["valor"].astype(str).str.replace(",", ".", regex=False), errors="coerce")
    df = df.dropna(subset=["data", "valor"]).drop_duplicates("data", keep="last")
    return df.sort_values("data").reset_index(drop=True)


def transformar_macro(data_inicio):
    # --- Selic diária (% ao dia). Usada como proxy do CDI.
    selic = ler_bcb("bcb_selic_raw.csv")
    log_s = np.log1p(selic["valor"] / 100)
    # acumulado de 12 meses calculado ANTES de cortar a janela (usa os meses extras coletados)
    r12 = log_s.set_axis(selic["data"]).rolling("365D").sum()
    r12[r12.index < r12.index[0] + pd.Timedelta(days=364)] = np.nan
    selic["acumulado_12m_pct"] = np.expm1(r12.to_numpy()) * 100
    selic = selic[selic["data"] >= data_inicio].copy()
    c = np.log1p(selic["valor"] / 100).cumsum()
    selic["acumulado_pct"] = np.expm1(c - c.iloc[0]) * 100  # base 0 na 1ª data de cotação
    selic.insert(0, "indicador", "SELIC")

    # --- IPCA mensal (% ao mês)
    ipca = ler_bcb("bcb_ipca_raw.csv")
    ipca["acumulado_12m_pct"] = np.expm1(np.log1p(ipca["valor"] / 100).rolling(12, min_periods=12).sum()) * 100
    ipca = ipca[ipca["data"] >= data_inicio.replace(day=1)].copy()
    ipca["acumulado_pct"] = np.expm1(np.log1p(ipca["valor"] / 100).cumsum()) * 100
    ipca.insert(0, "indicador", "IPCA")

    cols = ["indicador", "data", "valor", "acumulado_pct", "acumulado_12m_pct"]
    macro = arredondar(pd.concat([selic[cols], ipca[cols]], ignore_index=True), 6)
    print(f"  macro: Selic {len(selic)} dias | IPCA {len(ipca)} meses")
    return macro


def montar_comparativo(cot, macro):
    selic = (macro[macro["indicador"] == "SELIC"][["data", "acumulado_pct"]]
             .rename(columns={"acumulado_pct": "selic_acumulada_pct"}).sort_values("data"))
    base = cot[["ticker", "data", "retorno_acumulado_pct"]].sort_values("data")
    comp = pd.merge_asof(base, selic, on="data", direction="backward")
    comp["selic_acumulada_pct"] = comp["selic_acumulada_pct"].fillna(0)
    comp["excesso_sobre_selic_pp"] = comp["retorno_acumulado_pct"] - comp["selic_acumulada_pct"]
    return arredondar(comp.sort_values(["ticker", "data"]).reset_index(drop=True), 6)


def calcular_kpis(cot, comp, dim):
    linhas = []
    for ticker, d in cot.groupby("ticker"):
        r = d["retorno_diario_pct"].dropna()
        ult = comp[comp["ticker"] == ticker].iloc[-1]
        linhas.append({
            "ticker": ticker,
            "data_inicio": d["data"].min(), "data_fim": d["data"].max(), "pregoes": len(d),
            "retorno_periodo_pct": d["retorno_acumulado_pct"].iloc[-1],
            "selic_periodo_pct": ult["selic_acumulada_pct"],
            "excesso_sobre_selic_pp": ult["excesso_sobre_selic_pp"],
            "volatilidade_anualizada_pct": r.std() * np.sqrt(config.DIAS_UTEIS_ANO),
            "max_drawdown_pct": ((d["fechamento"] / d["fechamento"].cummax() - 1).min()) * 100,
            "melhor_dia_pct": r.max(), "pior_dia_pct": r.min(),
        })
    kpis = pd.DataFrame(linhas).merge(dim[["ticker", "nome", "tipo"]], on="ticker", how="left")
    ordem = ["ticker", "nome", "tipo"] + [c for c in kpis.columns if c not in ("ticker", "nome", "tipo")]
    return arredondar(kpis[ordem].copy(), 4)


def main():
    config.aviso_demo()
    config.garantir_pastas()
    arquivos = ["cotacoes_raw.csv", "bcb_selic_raw.csv", "bcb_ipca_raw.csv"]
    faltando = [a for a in arquivos if not (config.RAW_DIR / a).exists()]
    if faltando:
        print(f"[ERRO NA TRANSFORMAÇÃO] Arquivos brutos ausentes: {faltando}. Rode a etapa 01_extract.py antes.")
        sys.exit(1)

    print("[1/4] Limpando e calculando KPIs das cotações...")
    cot = transformar_cotacoes()
    print("[2/4] Tratando Selic e IPCA...")
    macro = transformar_macro(cot["data"].min())
    print("[3/4] Montando comparativo com a Selic e KPIs por ativo...")
    dim = pd.DataFrame(config.ATIVOS)
    dim = dim[dim["ticker"].isin(cot["ticker"].unique())]
    comp = montar_comparativo(cot, macro)
    kpis = calcular_kpis(cot, comp, dim)

    print("[4/4] Salvando CSVs em", config.PROC_DIR)
    for df in (cot, macro, comp, kpis):
        for col in ("data", "data_inicio", "data_fim"):
            if col in df.columns:
                df[col] = pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d")  # ISO 8601
    saidas = {"dim_ativos.csv": dim, "cotacoes_processadas.csv": cot, "indicadores_macro.csv": macro,
              "comparativo_retorno.csv": comp, "kpis_ativos.csv": kpis}
    for nome, df in saidas.items():
        df.to_csv(config.PROC_DIR / nome, index=False, encoding="utf-8-sig")  # BOM: acentos corretos no Excel/Power BI
        print(f"      {nome}: {len(df)} linhas")


if __name__ == "__main__":
    main()
