"""Configurações compartilhadas por todas as etapas do pipeline."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Modo demonstração: dados SINTÉTICOS, gravados em pastas separadas (data_demo/, images_demo/)
# para nunca se misturarem com os dados reais. Ativado por `python main.py --demo`.
DEMO = os.environ.get("MONITOR_DEMO") == "1"

DATA_DIR = ROOT / ("data_demo" if DEMO else "data")
RAW_DIR = DATA_DIR / "raw"
PROC_DIR = DATA_DIR / "processed"
IMAGES_DIR = ROOT / ("images_demo" if DEMO else "images")
DB_PATH = DATA_DIR / "financeiro.db"

# Janela de coleta
MESES_COTACOES = 24
# Meses extras só para macro, necessários para calcular acumulados de 12 meses desde o 1º mês
MESES_EXTRA_MACRO = 12

# Códigos das séries do SGS/Banco Central
BCB_SERIES = {"SELIC": 11, "IPCA": 433}  # Selic diária (% a.d.) e IPCA mensal (% a.m.)

# IDs fixos (em vez de AUTO_INCREMENT) para o schema funcionar igual em SQLite e MySQL
ATIVOS = [
    {"id_ativo": 1, "ticker": "PETR4.SA", "nome": "Petrobras PN", "tipo": "Ação"},
    {"id_ativo": 2, "ticker": "BBAS3.SA", "nome": "Banco do Brasil ON", "tipo": "Ação"},
    {"id_ativo": 3, "ticker": "HGLG11.SA", "nome": "CSHG Logística FII", "tipo": "FII"},
    {"id_ativo": 4, "ticker": "MXRF11.SA", "nome": "Maxi Renda FII", "tipo": "FII"},
    {"id_ativo": 5, "ticker": "^BVSP", "nome": "Ibovespa", "tipo": "Índice"},
]

DIAS_UTEIS_ANO = 252
JANELA_MM = 30  # janela da média móvel e da volatilidade (pregões)


def garantir_pastas():
    for pasta in (RAW_DIR, PROC_DIR, IMAGES_DIR):
        pasta.mkdir(parents=True, exist_ok=True)


def rotulo(ticker: str) -> str:
    """Nome curto para gráficos: PETR4.SA -> PETR4, ^BVSP -> Ibovespa."""
    return "Ibovespa" if ticker == "^BVSP" else ticker.replace(".SA", "")


def aviso_demo():
    if DEMO:
        print("=" * 70)
        print(" MODO DEMONSTRAÇÃO: os dados são SINTÉTICOS (gerados aleatoriamente).")
        print(" Não use estes números como análise real nem publique estes gráficos.")
        print("=" * 70)
