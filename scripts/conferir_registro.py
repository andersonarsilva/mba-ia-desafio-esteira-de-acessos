"""Confere no registro dos sistemas simulados se houve escrita sobreposta entre sistemas e efeito duplicado."""

import sys
from datetime import datetime
from itertools import combinations

import httpx

URL = "http://localhost:8100"
OPERACOES_DE_LEITURA = {"listar_contas", "listar_membros", "listar_atribuicoes"}


def main() -> None:
    registro = httpx.get(f"{URL}/admin/registro", timeout=10).json()
    escritas = [c for c in registro if c["operacao"] not in OPERACOES_DE_LEITURA]
    duplicados = [c for c in registro if c["efeito"] == "duplicado"]
    sobrepostos = {
        tuple(sorted((a["sistema"], b["sistema"])))
        for a, b in combinations(escritas, 2)
        if a["sistema"] != b["sistema"] and _sobrepoe(a, b)
    }
    print(f"chamadas: {len(registro)}, escritas: {len(escritas)}")
    print(f"pares de sistemas com escritas sobrepostas: {sorted(sobrepostos)}")
    print(f"efeitos duplicados: {len(duplicados)}")
    for chamada in duplicados:
        print(f"  {chamada}")
    sys.exit(1 if duplicados else 0)


def _sobrepoe(a: dict, b: dict) -> bool:
    inicio_a, fim_a = datetime.fromisoformat(a["inicio"]), datetime.fromisoformat(a["fim"])
    inicio_b, fim_b = datetime.fromisoformat(b["inicio"]), datetime.fromisoformat(b["fim"])
    return inicio_a < fim_b and inicio_b < fim_a


if __name__ == "__main__":
    main()
