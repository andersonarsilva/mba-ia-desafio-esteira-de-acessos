import asyncio
from collections.abc import Awaitable, Sequence
from typing import Protocol

from esteira.sistemas.adaptadores import Adaptador
from esteira.sistemas.cliente import FalhaDefinitiva, FalhaTransitoria

ACAO_CONCEDER = "conceder"
ACAO_REVOGAR = "revogar"


class Ledger(Protocol):
    def ja_concluida(self, sistema: str, recurso: str, acao: str) -> bool: ...

    def marcar_concluida(self, sistema: str, recurso: str, acao: str, resultado: str) -> None: ...


async def conceder_no_sistema(adaptador: Adaptador, email: str, recursos: Sequence[str], ledger: Ledger) -> None:
    pendentes = [r for r in recursos if not ledger.ja_concluida(adaptador.sistema, r, ACAO_CONCEDER)]

    async def conceder(recurso: str) -> None:
        resultado = await adaptador.conceder(email, recurso)
        ledger.marcar_concluida(adaptador.sistema, recurso, ACAO_CONCEDER, resultado)

    await _aguardar_todos(adaptador.sistema, [conceder(r) for r in pendentes])


async def revogar_no_sistema(adaptador: Adaptador, email: str, candidatos: Sequence[str], ledger: Ledger) -> None:
    async def revogar(recurso: str) -> None:
        resultado = await adaptador.revogar(email, recurso)
        ledger.marcar_concluida(adaptador.sistema, recurso, ACAO_REVOGAR, resultado)

    presentes = await adaptador.listar_concedidos(email, list(candidatos))
    await _aguardar_todos(adaptador.sistema, [revogar(r) for r in presentes])

    restantes = await adaptador.listar_concedidos(email, list(candidatos))
    if restantes:
        raise FalhaTransitoria(f"{adaptador.sistema}: acessos ainda presentes após a revogação: {restantes}")


async def _aguardar_todos(sistema: str, operacoes: list[Awaitable[None]]) -> None:
    """Deixa todas as operações em voo terminarem antes de propagar a falha, para a próxima tentativa partir de um estado conhecido."""
    resultados = await asyncio.gather(*operacoes, return_exceptions=True)
    falhas = [r for r in resultados if isinstance(r, BaseException)]
    definitivas = [f for f in falhas if not isinstance(f, FalhaTransitoria)]
    if definitivas:
        raise FalhaDefinitiva(f"{sistema}: {definitivas[0]}") from definitivas[0]
    if falhas:
        raise FalhaTransitoria(f"{sistema}: {len(falhas)} operação(ões) com falha transitória: {falhas[0]}")
