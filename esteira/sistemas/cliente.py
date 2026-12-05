import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

TIMEOUT_PADRAO_SEGUNDOS = 10.0
STATUS_TRANSITORIOS = frozenset({408, 425, 429, 500, 502, 503, 504})

RegistradorChamada = Callable[[dict[str, Any]], None]


class FalhaTransitoria(Exception):
    """Falha que pode ter sido aplicada ou não: o chamador precisa reconciliar antes de repetir."""


class FalhaDefinitiva(Exception):
    pass


class ClienteSistemas:
    def __init__(
        self,
        http: httpx.AsyncClient,
        url_base: str,
        registrar: RegistradorChamada,
        timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS,
    ) -> None:
        self._http = http
        self._url_base = url_base.rstrip("/")
        self._registrar = registrar
        self._timeout = timeout_segundos

    async def requisitar(
        self,
        sistema: str,
        metodo: str,
        caminho: str,
        *,
        corpo: Mapping[str, Any] | None = None,
        cabecalhos: Mapping[str, str] | None = None,
        parametros: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        inicio = time.monotonic()
        detalhe: dict[str, Any] = {"sistema": sistema, "metodo": metodo, "caminho": caminho}
        if corpo is not None:
            detalhe["corpo"] = dict(corpo)
        try:
            resposta = await self._http.request(
                metodo,
                f"{self._url_base}{caminho}",
                json=corpo,
                headers=cabecalhos,
                params=parametros,
                timeout=self._timeout,
            )
        except httpx.TransportError as erro:
            detalhe |= {"status": None, "resultado": f"erro_de_transporte: {type(erro).__name__}"}
            self._registrar(detalhe | {"duracao_ms": _milissegundos_desde(inicio)})
            raise FalhaTransitoria(f"{sistema} {metodo} {caminho}: {type(erro).__name__}") from erro

        detalhe |= {"status": resposta.status_code, "duracao_ms": _milissegundos_desde(inicio)}
        if resposta.status_code in STATUS_TRANSITORIOS:
            self._registrar(detalhe | {"resultado": "falha_transitoria"})
            raise FalhaTransitoria(f"{sistema} {metodo} {caminho}: HTTP {resposta.status_code}")
        self._registrar(detalhe | {"resultado": "respondido", "resposta": _corpo_resumido(resposta)})
        return resposta


def _corpo_resumido(resposta: httpx.Response) -> Any:
    if not resposta.content:
        return None
    try:
        return resposta.json()
    except ValueError:
        return resposta.text[:200]


def _milissegundos_desde(inicio: float) -> int:
    return round((time.monotonic() - inicio) * 1000)
