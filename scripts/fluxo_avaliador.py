"""Reproduz os passos 1 a 11 do fluxo do avaliador contra a API e os sistemas simulados no ar.

Uso: uv run python scripts/fluxo_avaliador.py [--reiniciar-api "<comando>"]

Sem --reiniciar-api, o passo 7 pede que você reinicie a API manualmente e pressione Enter.
"""

import argparse
import subprocess
import sys
import time
from typing import Any

import httpx

API = "http://localhost:8000"
SISTEMAS = "http://localhost:8100"
TIMEOUT = httpx.Timeout(600.0)
OPERACOES_DE_LEITURA = {"listar_contas", "listar_membros", "listar_atribuicoes"}

falhas: list[str] = []


def conferir(condicao: bool, descricao: str) -> None:
    print(f"  [{'ok' if condicao else 'FALHOU'}] {descricao}")
    if not condicao:
        falhas.append(descricao)


def abrir(texto: str) -> dict[str, Any]:
    inicio = time.monotonic()
    resposta = httpx.post(f"{API}/pedidos", json={"texto": texto}, timeout=TIMEOUT)
    conferir(resposta.status_code == 201, f"POST /pedidos respondeu 201 ({time.monotonic() - inicio:.1f}s)")
    return resposta.json()


def responder(pedido: dict[str, Any], resposta: dict[str, Any]) -> httpx.Response:
    corpo = {"pendencia_id": pedido["pendencia"]["id"], "resposta": resposta}
    return httpx.post(f"{API}/pedidos/{pedido['pedido_id']}/respostas", json=corpo, timeout=TIMEOUT)


def verificar(*argumentos: str) -> bool:
    return subprocess.run(["uv", "run", "nimbus-verificar", *argumentos], capture_output=True).returncode == 0


def estado(email: str) -> dict[str, Any]:
    return httpx.get(f"{SISTEMAS}/admin/estado", params={"email": email}).json()


def sem_acesso(email: str) -> bool:
    atual = estado(email)
    return not (atual["email"] or atual["times_github"] or atual["canais"] or atual["papeis_nuvem"])


def falhas_nimbus(corpo: dict[str, Any]) -> None:
    httpx.post(f"{SISTEMAS}/admin/falhas", json=corpo).raise_for_status()


def registro() -> list[dict[str, Any]]:
    return httpx.get(f"{SISTEMAS}/admin/registro").json()


def ha_sobreposicao_entre_sistemas() -> bool:
    escritas = [c for c in registro() if c["operacao"] not in OPERACOES_DE_LEITURA]
    return any(
        a["sistema"] != b["sistema"] and a["inicio"] < b["fim"] and b["inicio"] < a["fim"]
        for i, a in enumerate(escritas)
        for b in escritas[i + 1 :]
    )


def nenhum_duplicado() -> bool:
    return all(c["efeito"] != "duplicado" for c in registro())


def reiniciar_api(comando: str | None) -> None:
    if comando is None:
        input("  Pare a API com Ctrl+C, suba de novo com o mesmo comando e pressione Enter...")
        return
    subprocess.run(comando, shell=True, check=True)


def esperar_api() -> None:
    for _ in range(60):
        try:
            httpx.get(f"{API}/docs", timeout=2)
            return
        except httpx.HTTPError:
            time.sleep(1)
    raise SystemExit("a API não voltou em 60 s")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reiniciar-api", help="comando de shell que reinicia a API (passo 7)")
    args = parser.parse_args()

    print("1. reset e acessos iniciais do Marcos")
    httpx.post(f"{SISTEMAS}/admin/reset").raise_for_status()
    conferir(estado("marcos.vieira@nimbus.dev")["email"], "Marcos tem acessos iniciais")

    print("2. Carla, pedido completo")
    carla = abrir("Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03.")
    conferir(carla["situacao"] == "concluido" and carla["pendencia"] is None, "concluiu sem pendência")
    conferir(verificar("--pessoa", "carla.mendes@nimbus.dev", "--time", "risco", "--cargo", "engenheiro-de-software", "--nivel", "pleno"), "verificador da Carla")
    conferir(ha_sobreposicao_entre_sistemas(), "chamadas a sistemas diferentes sobrepostas")

    print("3. Rodrigo sem time")
    rodrigo = abrir("Admissão do Rodrigo Salles como analista de produto pleno, começa semana que vem.")
    conferir(rodrigo["situacao"] == "aguardando_resposta" and rodrigo["pendencia"]["tipo"] == "dado_faltante", "pendência dado_faltante")
    conferir(sem_acesso("rodrigo.salles@nimbus.dev"), "nada criado para o Rodrigo")

    print("4. Rodrigo: Jurídico e depois Dados")
    juridico = responder(rodrigo, {"texto": "É do time Jurídico"}).json()
    conferir(juridico["situacao"] == "aguardando_resposta" and juridico["pendencia"] is not None, "continua esperando resposta")
    conferir(sem_acesso("rodrigo.salles@nimbus.dev"), "nada criado depois do Jurídico")
    dados = responder(juridico, {"texto": "É do time de Dados"}).json()
    conferir(dados["situacao"] == "concluido", "concluiu com o time de Dados")
    conferir(verificar("--pessoa", "rodrigo.salles@nimbus.dev", "--time", "dados", "--cargo", "analista-de-produto", "--nivel", "pleno"), "verificador do Rodrigo")

    print("5. Beatriz espera a gestora")
    beatriz = abrir("Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma, entra dia 01/04.")
    pendencia = beatriz.get("pendencia") or {}
    conferir(beatriz["situacao"] == "aguardando_resposta" and pendencia.get("tipo") == "aprovacao", "pendência de aprovação")
    conferir("Sofia Arantes" in str(pendencia), "pendência identifica Sofia Arantes")
    atual = estado("beatriz.nunes@nimbus.dev")
    conferir(atual["email"] and "plataforma" in atual["times_github"], "não sensíveis já criados")
    conferir("infraestrutura" not in atual["times_github"], "infraestrutura ainda não existe")
    conferir(all(p["papel"] != "deploy-producao" for p in atual["papeis_nuvem"]), "deploy-producao ainda não existe")

    print("6. Beatriz recusada")
    recusa = responder(beatriz, {"aprovado": False}).json()
    conferir(recusa["situacao"] == "concluido", "concluiu após a recusa")
    conferir(verificar("--pessoa", "beatriz.nunes@nimbus.dev", "--time", "plataforma", "--cargo", "engenheiro-de-software", "--nivel", "senior", "--sem-sensiveis"), "verificador da Beatriz --sem-sensiveis")

    print("7. Tiago com reinício da API")
    tiago = abrir("Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma.")
    conferir((tiago.get("pendencia") or {}).get("tipo") == "aprovacao", "pendência de aprovação")
    reiniciar_api(args.reiniciar_api)
    esperar_api()
    depois = httpx.get(f"{API}/pedidos/{tiago['pedido_id']}").json()
    conferir(depois["pendencia"] == tiago["pendencia"], "pendência sobreviveu ao reinício")
    aprovado = responder(tiago, {"aprovado": True})
    conferir(aprovado.status_code == 200 and aprovado.json()["situacao"] == "concluido", "aprovação concluiu")
    conferir(verificar("--pessoa", "tiago.prado@nimbus.dev", "--time", "plataforma", "--cargo", "engenheiro-de-software", "--nivel", "senior"), "verificador do Tiago")
    chamadas_antes = len(registro())
    conferir(responder(tiago, {"aprovado": True}).status_code == 409, "reenvio recebeu 409")
    conferir(len(registro()) == chamadas_antes, "reenvio não mudou nada")

    print("8. Renata com falhas")
    falhas_nimbus({"chat": {"modo": "indisponivel", "vezes": 3}, "nuvem": {"modo": "grava_e_falha", "vezes": 1}})
    renata = abrir("Admissão da Renata Duarte, analista de produto júnior no time de Pagamentos.")
    conferir(renata["situacao"] == "concluido", "concluiu apesar das falhas")
    conferir(verificar("--pessoa", "renata.duarte@nimbus.dev", "--time", "pagamentos", "--cargo", "analista-de-produto", "--nivel", "junior"), "verificador da Renata")
    atual = estado("renata.duarte@nimbus.dev")
    conferir(all(c["registros"] == 1 for c in atual["canais"]) and all(p["atribuicoes"] == 1 for p in atual["papeis_nuvem"]), "um registro por canal e uma atribuição por papel")
    conferir(nenhum_duplicado(), "nenhuma chamada com efeito duplicado")

    print("9. desligamento do Marcos")
    falhas_nimbus({"chat": {"modo": "nenhum"}, "nuvem": {"modo": "nenhum"}})
    priscila_antes = estado("priscila.alencar@nimbus.dev")
    marcos = abrir("Desligamento do Marcos Vieira, último dia 30/04.")
    conferir(marcos["situacao"] == "concluido", "concluiu")
    conferir(verificar("--pessoa", "marcos.vieira@nimbus.dev", "--desligado"), "verificador do Marcos --desligado")
    conferir(estado("priscila.alencar@nimbus.dev") == priscila_antes, "acessos da Priscila intactos")

    print("10. desligamento da Priscila com e-mail fora do ar")
    falhas_nimbus({"email": {"modo": "indisponivel", "vezes": 2}})
    priscila = abrir("Desligamento da Priscila Alencar.")
    conferir(priscila["situacao"] == "concluido", "concluiu")
    conferir(verificar("--pessoa", "priscila.alencar@nimbus.dev", "--desligado"), "verificador da Priscila --desligado")

    print("11. trilha do Tiago")
    trilha = httpx.get(f"{API}/pedidos/{tiago['pedido_id']}/trilha").json()
    etapas = {item["etapa"] for item in trilha}
    conferir({"pedido_estruturado", "decisao_gestor", "chamada_sistema"} <= etapas, "trilha com pedido, decisão e chamadas")
    conferir(all({"horario", "etapa", "detalhe"} <= set(item) for item in trilha), "itens com horário, etapa e detalhe")

    print(f"\n{'TUDO CERTO' if not falhas else f'{len(falhas)} FALHA(S)'}")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
