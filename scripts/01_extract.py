"""Etapa 1 - EXTRAÇÃO.

Coleta:
  * Selic diária (série 11) e IPCA mensal (série 433) na API SGS do Banco Central;
  * cotações diárias dos últimos 24 meses via yfinance.

Os dados brutos são salvos em data/raw/ exatamente como vieram das fontes.
"""
import sys
import time
from datetime import date

import numpy as np
import pandas as pd
import requests

import config

BCB_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"


class ErroExtracao(Exception):
    """Falha de coleta com mensagem pronta para exibir no terminal."""


def janelas():
    fim = pd.Timestamp(date.today())
    inicio_cot = (fim - pd.DateOffset(months=config.MESES_COTACOES)).normalize()
    inicio_macro = (inicio_cot - pd.DateOffset(months=config.MESES_EXTRA_MACRO)).normalize()
    return inicio_cot, inicio_macro, fim


# ---------------------------------------------------------------- Banco Central
def buscar_serie_bcb(nome, codigo, inicio, fim, tentativas=3, timeout=30):
    url = BCB_URL.format(codigo=codigo)
    params = {
        "formato": "json",
        "dataInicial": inicio.strftime("%d/%m/%Y"),
        "dataFinal": fim.strftime("%d/%m/%Y"),
    }
    headers = {"User-Agent": "Mozilla/5.0 (monitor-financeiro-etl)"}
    motivo = ""
    for tentativa in range(1, tentativas + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            resp.raise_for_status()
            dados = resp.json()
        except requests.exceptions.Timeout:
            motivo = f"tempo esgotado (>{timeout}s) ao consultar o Banco Central"
        except requests.exceptions.ConnectionError:
            motivo = "sem conexão com api.bcb.gov.br (verifique internet, proxy ou firewall)"
        except requests.exceptions.HTTPError as e:
            motivo = f"API respondeu com erro HTTP {e.response.status_code}"
        except ValueError:
            motivo = "resposta da API não está em JSON válido"
        else:
            if not isinstance(dados, list) or not dados:
                raise ErroExtracao(f"Série {nome} ({codigo}) veio vazia para {params['dataInicial']} a {params['dataFinal']}.")
            return pd.DataFrame(dados)
        print(f"  [aviso] {nome}: tentativa {tentativa}/{tentativas} falhou: {motivo}")
        if tentativa < tentativas:
            time.sleep(2 * tentativa)
    raise ErroExtracao(f"Não foi possível obter a série {nome} (SGS {codigo}): {motivo}.")


# ---------------------------------------------------------------- yfinance
def buscar_cotacoes_yfinance(inicio, fim, tentativas=3):
    try:
        import yfinance as yf
    except ImportError:
        raise ErroExtracao("Biblioteca yfinance não encontrada. Rode: pip install -r requirements.txt")

    frames, falhas = [], []
    for ativo in config.ATIVOS:
        ticker = ativo["ticker"]
        hist = None
        for tentativa in range(1, tentativas + 1):
            try:
                hist = yf.Ticker(ticker).history(
                    start=inicio.strftime("%Y-%m-%d"),
                    end=(fim + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                    auto_adjust=True,  # preços ajustados por proventos/desdobramentos (importante p/ FIIs)
                    actions=False,
                )
            except Exception as e:  # yfinance levanta vários tipos de erro de rede/parsing
                print(f"  [aviso] {ticker}: tentativa {tentativa}/{tentativas} falhou: {type(e).__name__}: {e}")
                hist = None
            if hist is not None and not hist.empty:
                break
            if tentativa < tentativas:
                time.sleep(2 * tentativa)
        if hist is None or hist.empty:
            falhas.append(ticker)
            print(f"  [erro] {ticker}: nenhum dado retornado.")
            continue
        hist = hist.reset_index()
        hist["Date"] = pd.to_datetime(hist["Date"]).dt.tz_localize(None).dt.strftime("%Y-%m-%d")
        hist["Ticker"] = ticker
        frames.append(hist[["Date", "Ticker", "Open", "High", "Low", "Close", "Volume"]])
        print(f"  {ticker}: {len(hist)} pregões")
    if not frames:
        raise ErroExtracao("yfinance não retornou dados para nenhum ativo (verifique a conexão com o Yahoo Finance).")
    if falhas:
        print(f"  [aviso] ativos sem dados, seguindo sem eles: {', '.join(falhas)}")
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------- Demonstração
def gerar_dados_demo(inicio_cot, inicio_macro, fim):
    """Dados SINTÉTICOS só para testar o pipeline sem internet."""
    rng = np.random.default_rng(42)
    dias = pd.bdate_range(inicio_cot, fim)
    perfil = {  # ticker: (preço inicial, retorno diário médio, volatilidade diária)
        "PETR4.SA": (30.0, 0.0006, 0.018),
        "BBAS3.SA": (25.0, 0.0005, 0.016),
        "HGLG11.SA": (160.0, 0.0002, 0.006),
        "MXRF11.SA": (10.0, 0.0002, 0.005),
        "^BVSP": (120000.0, 0.0003, 0.011),
    }
    frames = []
    for ticker, (p0, mu, sigma) in perfil.items():
        ret = rng.normal(mu, sigma, len(dias))
        fech = p0 * np.exp(np.cumsum(ret))
        abre = fech * (1 + rng.normal(0, sigma / 4, len(dias)))
        frames.append(pd.DataFrame({
            "Date": dias.strftime("%Y-%m-%d"), "Ticker": ticker,
            "Open": abre, "High": np.maximum(abre, fech) * 1.004, "Low": np.minimum(abre, fech) * 0.996,
            "Close": fech, "Volume": rng.integers(100_000, 5_000_000, len(dias)),
        }))
    cot = pd.concat(frames, ignore_index=True)
    # sujeira proposital para exercitar a limpeza
    cot.loc[rng.choice(len(cot), 12, replace=False), "Close"] = np.nan
    cot = pd.concat([cot, cot.sample(6, random_state=1)], ignore_index=True)

    dias_macro = pd.bdate_range(inicio_macro, fim)
    selic = pd.DataFrame({"data": dias_macro.strftime("%d/%m/%Y"),
                          "valor": np.round(0.0545 + rng.normal(0, 0.0003, len(dias_macro)), 6).astype(str)})
    meses = pd.date_range(inicio_macro.replace(day=1), fim, freq="MS")
    ipca = pd.DataFrame({"data": meses.strftime("%d/%m/%Y"),
                         "valor": np.round(rng.uniform(0.05, 0.65, len(meses)), 2).astype(str)})
    return cot, selic, ipca


def main():
    config.aviso_demo()
    config.garantir_pastas()
    inicio_cot, inicio_macro, fim = janelas()
    print(f"[1/3] Janela de cotações: {inicio_cot:%Y-%m-%d} a {fim:%Y-%m-%d} ({config.MESES_COTACOES} meses)")

    try:
        if config.DEMO:
            cot, selic, ipca = gerar_dados_demo(inicio_cot, inicio_macro, fim)
        else:
            print("[1/3] Coletando Selic (SGS 11) e IPCA (SGS 433) no Banco Central...")
            selic = buscar_serie_bcb("SELIC", config.BCB_SERIES["SELIC"], inicio_macro, fim)
            ipca = buscar_serie_bcb("IPCA", config.BCB_SERIES["IPCA"], inicio_macro, fim)
            print("[2/3] Coletando cotações no Yahoo Finance (yfinance)...")
            cot = buscar_cotacoes_yfinance(inicio_cot, fim)
    except ErroExtracao as e:
        print(f"\n[ERRO NA EXTRAÇÃO] {e}")
        sys.exit(1)

    cot.to_csv(config.RAW_DIR / "cotacoes_raw.csv", index=False)
    selic.to_csv(config.RAW_DIR / "bcb_selic_raw.csv", index=False)
    ipca.to_csv(config.RAW_DIR / "bcb_ipca_raw.csv", index=False)
    print(f"[3/3] Backups brutos salvos em {config.RAW_DIR}")
    print(f"      cotações: {len(cot)} linhas | Selic: {len(selic)} | IPCA: {len(ipca)}")


if __name__ == "__main__":
    main()
