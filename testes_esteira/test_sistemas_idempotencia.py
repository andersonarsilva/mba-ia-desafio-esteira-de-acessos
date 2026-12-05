import asyncio
from typing import Any

import httpx
import pytest

from esteira.sistemas.adaptadores import AdaptadorChat, AdaptadorEmail, AdaptadorGithub, AdaptadorNuvem
from esteira.sistemas.cliente import ClienteSistemas, FalhaDefinitiva, FalhaTransitoria
from esteira.sistemas.execucao import conceder_no_sistema, revogar_no_sistema
from testes_esteira.sistemas_falsos import SistemasFalsos

EMAIL = "renata.duarte@nimbus.dev"
URL = "http://sistemas.teste"


class LedgerEmMemoria:
    def __init__(self) -> None:
        self.concluidas: dict[tuple[str, str, str], str] = {}

    def ja_concluida(self, sistema: str, recurso: str, acao: str) -> bool:
        return (sistema, recurso, acao) in self.concluidas

    def marcar_concluida(self, sistema: str, recurso: str, acao: str, resultado: str) -> None:
        self.concluidas[(sistema, recurso, acao)] = resultado


async def _repetir_ate_concluir(operacao: Any, tentativas: int = 6) -> int:
    for tentativa in range(1, tentativas + 1):
        try:
            await operacao()
            return tentativa
        except FalhaTransitoria:
            continue
    raise AssertionError("não concluiu")


def _cenario() -> tuple[SistemasFalsos, ClienteSistemas, list[dict[str, Any]]]:
    sistemas = SistemasFalsos()
    chamadas: list[dict[str, Any]] = []
    http = httpx.AsyncClient(transport=httpx.MockTransport(sistemas.tratar))
    return sistemas, ClienteSistemas(http, URL, chamadas.append), chamadas


def test_nuvem_que_grava_e_falha_nao_duplica_na_repeticao() -> None:
    sistemas, cliente, _ = _cenario()
    sistemas.falhar("nuvem", "grava_e_falha")
    ledger = LedgerEmMemoria()
    adaptador = AdaptadorNuvem(cliente)

    tentativas = asyncio.run(
        _repetir_ate_concluir(lambda: conceder_no_sistema(adaptador, EMAIL, ["leitura-basica", "deploy-homolog"], ledger))
    )

    assert tentativas == 2
    assert sorted(a["papel"] for a in sistemas.papeis) == ["deploy-homolog", "leitura-basica"]
    assert sistemas.duplicados == 0


def test_chat_indisponivel_repete_com_a_mesma_chave_sem_duplicar() -> None:
    sistemas, cliente, chamadas = _cenario()
    sistemas.falhar("chat", "indisponivel", "grava_e_falha", "transporte")
    ledger = LedgerEmMemoria()
    adaptador = AdaptadorChat(cliente, "pedido-1")

    asyncio.run(_repetir_ate_concluir(lambda: conceder_no_sistema(adaptador, EMAIL, ["geral", "avisos"], ledger)))

    assert {c: len(r) for c, r in sistemas.canais.items()} == {"geral": 1, "avisos": 1}
    assert sistemas.duplicados == 0
    assert any(c["resultado"].startswith("erro_de_transporte") for c in chamadas)


def test_email_que_grava_e_falha_reconhece_o_409_como_sucesso() -> None:
    sistemas, cliente, _ = _cenario()
    sistemas.falhar("email", "grava_e_falha")
    ledger = LedgerEmMemoria()

    asyncio.run(_repetir_ate_concluir(lambda: conceder_no_sistema(AdaptadorEmail(cliente), EMAIL, ["conta"], ledger)))

    assert sistemas.contas == {EMAIL}
    assert ledger.concluidas[("email", "conta", "conceder")] == "ja_existia"


def test_operacao_concluida_no_ledger_nao_e_repetida() -> None:
    sistemas, cliente, chamadas = _cenario()
    ledger = LedgerEmMemoria()
    ledger.marcar_concluida("github", "dados", "conceder", "criado")

    asyncio.run(conceder_no_sistema(AdaptadorGithub(cliente), EMAIL, ["dados"], ledger))

    assert chamadas == []


def test_revogacao_remove_tudo_da_pessoa_e_preserva_os_outros() -> None:
    sistemas, cliente, _ = _cenario()
    outra = "priscila.alencar@nimbus.dev"
    sistemas.contas = {EMAIL, outra}
    sistemas.times = {"dados": {EMAIL, outra}, "risco": {EMAIL}}
    sistemas.canais = {"geral": [{"email": EMAIL}, {"email": EMAIL}, {"email": outra}]}
    sistemas.papeis = [
        {"id": "atr-1", "email": EMAIL, "papel": "dados-leitura"},
        {"id": "atr-2", "email": outra, "papel": "dados-leitura"},
    ]
    sistemas.falhar("email", "indisponivel", "indisponivel")
    ledger = LedgerEmMemoria()

    async def revogar_tudo() -> None:
        await revogar_no_sistema(AdaptadorEmail(cliente), EMAIL, ["conta"], ledger)
        await revogar_no_sistema(AdaptadorGithub(cliente), EMAIL, ["dados", "risco", "plataforma"], ledger)
        await revogar_no_sistema(AdaptadorChat(cliente, "p"), EMAIL, ["geral", "avisos"], ledger)
        await revogar_no_sistema(AdaptadorNuvem(cliente), EMAIL, [], ledger)

    asyncio.run(_repetir_ate_concluir(revogar_tudo))

    assert sistemas.contas == {outra}
    assert sistemas.times == {"dados": {outra}, "risco": set(), "plataforma": set()}
    assert sistemas.canais["geral"] == [{"email": outra}]
    assert sistemas.papeis == [{"id": "atr-2", "email": outra, "papel": "dados-leitura"}]


def test_resposta_inesperada_e_falha_definitiva() -> None:
    def responder_400(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400)

    cliente = ClienteSistemas(httpx.AsyncClient(transport=httpx.MockTransport(responder_400)), URL, lambda _: None)

    with pytest.raises(FalhaDefinitiva):
        asyncio.run(conceder_no_sistema(AdaptadorEmail(cliente), EMAIL, ["conta"], LedgerEmMemoria()))
