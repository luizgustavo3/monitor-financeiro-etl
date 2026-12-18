"""Etapa 4 - VISUALIZAÇÃO.

Lê o banco SQLite e gera 2 gráficos PNG em images/:
  (a) retorno_acumulado.png  - retorno acumulado dos ativos vs. Selic (proxy do CDI)
  (b) selic_vs_ipca.png      - Selic acumulada em 12 meses vs. IPCA acumulado em 12 meses
"""
import sqlite3
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

import config

FONTE = "Fonte: Yahoo Finance (yfinance, preços ajustados) e Banco Central do Brasil (SGS)."


def estilo():
    sns.set_theme(style="whitegrid", context="notebook")
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "axes.titlesize": 15, "axes.titleweight": "bold",
        "axes.labelsize": 11, "axes.spines.top": False, "axes.spines.right": False,
        "figure.dpi": 100, "savefig.dpi": 160,
    })


def finalizar(fig, ax, titulo, subtitulo, arquivo):
    ax.set_title(titulo, loc="left", pad=28)
    ax.text(0, 1.02, subtitulo, transform=ax.transAxes, fontsize=10, color="#555555", va="bottom")
    fig.text(0.01, 0.01, FONTE, fontsize=8, color="#777777")
    if config.DEMO:
        fig.text(0.5, 0.5, "DADOS SINTÉTICOS (DEMO)", fontsize=44, color="red", alpha=0.13,
                 ha="center", va="center", rotation=20)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    destino = config.IMAGES_DIR / arquivo
    fig.savefig(destino, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"  salvo: {destino}")


def espalhar_rotulos(valores, minimo):
    """Evita sobreposição dos rótulos no fim das linhas: mantém distância mínima entre eles."""
    ordem = sorted(range(len(valores)), key=lambda i: valores[i])
    pos = list(valores)
    for k in range(1, len(ordem)):
        a, b = ordem[k - 1], ordem[k]
        if pos[b] - pos[a] < minimo:
            pos[b] = pos[a] + minimo
    return pos


def grafico_retorno_acumulado(con):
    cot = pd.read_sql("""SELECT a.ticker, f.data, f.retorno_acumulado_pct
                         FROM fato_cotacoes f JOIN dim_ativos a ON a.id_ativo = f.id_ativo
                         ORDER BY a.ticker, f.data""", con, parse_dates=["data"])
    selic = pd.read_sql("""SELECT data, acumulado_pct FROM fato_indicadores_macro
                           WHERE indicador = 'SELIC' ORDER BY data""", con, parse_dates=["data"])
    inicio = cot["data"].min()
    selic = selic[selic["data"] >= inicio]

    fig, ax = plt.subplots(figsize=(12, 6.5))
    cores = sns.color_palette("tab10", cot["ticker"].nunique())
    finais = []
    for cor, (ticker, d) in zip(cores, cot.groupby("ticker")):
        destaque = ticker == "^BVSP"
        ax.plot(d["data"], d["retorno_acumulado_pct"], color="#7f7f7f" if destaque else cor,
                lw=2.4 if destaque else 1.8, ls="--" if destaque else "-", label=config.rotulo(ticker))
        finais.append((config.rotulo(ticker), d["retorno_acumulado_pct"].iloc[-1], "#7f7f7f" if destaque else cor))
    if not selic.empty:
        ax.plot(selic["data"], selic["acumulado_pct"], color="black", lw=2.2, ls=":", label="Selic (proxy CDI)")
        finais.append(("Selic", selic["acumulado_pct"].iloc[-1], "black"))

    ax.axhline(0, color="#444444", lw=0.8)
    faixa = ax.get_ylim()[1] - ax.get_ylim()[0]
    ajust = espalhar_rotulos([f[1] for f in finais], faixa * 0.04)
    x_fim = cot["data"].max() + pd.Timedelta(days=6)
    for (nome, valor, cor), y in zip(finais, ajust):
        ax.text(x_fim, y, f"{nome} {valor:+.1f}%", color=cor, fontsize=9.5, fontweight="bold", va="center")
    ax.set_xlim(inicio, cot["data"].max() + pd.Timedelta(days=75))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b/%y"))
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("")
    ax.set_ylabel("Retorno acumulado no período")
    ax.legend(loc="upper left", frameon=False, ncol=3)
    finalizar(fig, ax, "Retorno acumulado: ativos vs. Selic",
              f"Base 0% em {inicio:%d/%m/%Y}. Quem fica acima da linha preta da Selic superou a renda fixa.",
              "retorno_acumulado.png")


def grafico_selic_vs_ipca(con):
    macro = pd.read_sql("""SELECT indicador, data, acumulado_12m_pct FROM fato_indicadores_macro
                           WHERE acumulado_12m_pct IS NOT NULL ORDER BY data""", con, parse_dates=["data"])
    selic = (macro[macro["indicador"] == "SELIC"].set_index("data")["acumulado_12m_pct"].resample("MS").last())
    ipca = macro[macro["indicador"] == "IPCA"].set_index("data")["acumulado_12m_pct"]
    df = pd.concat({"selic": selic, "ipca": ipca}, axis=1).dropna()
    if df.empty:
        print("  [aviso] sem dados de 12 meses suficientes para o gráfico Selic vs IPCA; pulando.")
        return

    fig, ax = plt.subplots(figsize=(12, 6))
    ax.plot(df.index, df["selic"], color="#1f4e79", lw=2.6, marker="o", ms=5, label="Selic acumulada 12m")
    ax.plot(df.index, df["ipca"], color="#c0504d", lw=2.6, marker="s", ms=5, label="IPCA acumulado 12m")
    ax.fill_between(df.index, df["selic"], df["ipca"], where=df["selic"] >= df["ipca"], color="#1f4e79",
                    alpha=0.12, interpolate=True, label="Juro real positivo")
    ax.fill_between(df.index, df["selic"], df["ipca"], where=df["selic"] < df["ipca"], color="#c0504d",
                    alpha=0.12, interpolate=True, label="Juro real negativo")
    ultimo = df.iloc[-1]
    real = ((1 + ultimo["selic"] / 100) / (1 + ultimo["ipca"] / 100) - 1) * 100
    ax.annotate(f"Selic {ultimo['selic']:.1f}%", (df.index[-1], ultimo["selic"]), xytext=(8, 4),
                textcoords="offset points", color="#1f4e79", fontweight="bold")
    ax.annotate(f"IPCA {ultimo['ipca']:.1f}%", (df.index[-1], ultimo["ipca"]), xytext=(8, -12),
                textcoords="offset points", color="#c0504d", fontweight="bold")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b/%y"))
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlim(df.index[0], df.index[-1] + pd.Timedelta(days=60))
    ax.set_xlabel("")
    ax.set_ylabel("Acumulado em 12 meses")
    ax.legend(loc="best", frameon=False)
    finalizar(fig, ax, "Selic vs. IPCA (acumulado em 12 meses)",
              f"Juro real aproximado no último mês ({df.index[-1]:%m/%Y}): {real:+.1f}% em 12 meses.",
              "selic_vs_ipca.png")


def main():
    config.aviso_demo()
    config.garantir_pastas()
    if not config.DB_PATH.exists():
        print(f"[ERRO NA VISUALIZAÇÃO] Banco não encontrado em {config.DB_PATH}. Rode a etapa 03_load.py antes.")
        sys.exit(1)
    estilo()
    con = sqlite3.connect(config.DB_PATH)
    try:
        print("[1/2] Gráfico de retorno acumulado vs. Selic")
        grafico_retorno_acumulado(con)
        print("[2/2] Gráfico Selic vs. IPCA")
        grafico_selic_vs_ipca(con)
    finally:
        con.close()


if __name__ == "__main__":
    main()
