"""Orquestrador do pipeline: 01_extract -> 02_transform -> 03_load -> 04_visualize.

Uso:
    python main.py          # dados reais (BCB + Yahoo Finance)
    python main.py --demo   # dados SINTÉTICOS, para testar sem internet (pastas data_demo/ e images_demo/)
"""
import argparse
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ETAPAS = [
    ("Extração", "01_extract.py"),
    ("Transformação", "02_transform.py"),
    ("Carga", "03_load.py"),
    ("Visualização", "04_visualize.py"),
]


def resumo(db_path):
    con = sqlite3.connect(db_path)
    print("\n" + "=" * 70)
    print(" RESUMO DOS DADOS NO BANCO:", db_path)
    print("=" * 70)
    for t in ("dim_ativos", "fato_cotacoes", "fato_indicadores_macro"):
        print(f"  {t:<24} {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>7} linhas")
    print("\n  Cotações por ativo:")
    for linha in con.execute("""SELECT a.ticker, a.tipo, COUNT(*), MIN(f.data), MAX(f.data),
                                       ROUND(MAX(f.retorno_acumulado_pct), 2)
                                FROM fato_cotacoes f JOIN dim_ativos a USING (id_ativo)
                                GROUP BY a.ticker, a.tipo ORDER BY a.id_ativo"""):
        print(f"    {linha[0]:<10} {linha[1]:<7} {linha[2]:>4} pregões  {linha[3]} a {linha[4]}")
    print("\n  Indicadores macro:")
    for linha in con.execute("""SELECT indicador, COUNT(*), MIN(data), MAX(data) FROM fato_indicadores_macro
                                GROUP BY indicador"""):
        print(f"    {linha[0]:<6} {linha[1]:>4} registros  {linha[2]} a {linha[3]}")
    con.close()


def main():
    parser = argparse.ArgumentParser(description="Pipeline ETL - Monitor de Indicadores Financeiros")
    parser.add_argument("--demo", action="store_true", help="usa dados sintéticos (não acessa a internet)")
    args = parser.parse_args()

    env = os.environ.copy()
    if args.demo:
        env["MONITOR_DEMO"] = "1"
    db_path = ROOT / ("data_demo" if args.demo else "data") / "financeiro.db"

    inicio = time.time()
    for i, (nome, arquivo) in enumerate(ETAPAS, start=1):
        print(f"\n>>> Etapa {i}/{len(ETAPAS)}: {nome} ({arquivo})")
        resultado = subprocess.run([sys.executable, str(ROOT / "scripts" / arquivo)], cwd=ROOT, env=env)
        if resultado.returncode != 0:
            print(f"\nPipeline interrompido na etapa '{nome}' (código {resultado.returncode}).")
            sys.exit(resultado.returncode)

    resumo(db_path)
    print(f"\nPipeline concluído em {time.time() - inicio:.1f}s.")


if __name__ == "__main__":
    main()
