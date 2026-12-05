import asyncio
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

TIMEOUT_PADRAO_SEGUNDOS = 10.0


class ErroDiretorio(Exception):
    pass


class ClienteDiretorio:
    def __init__(self, url: str, timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS) -> None:
        self._url = url
        self._timeout_segundos = timeout_segundos

    async def listar_times(self) -> dict[str, Any]:
        return await self._chamar("listar_times", {})

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any]:
        return await self._chamar("consultar_time", {"nome_ou_id": nome_ou_id})

    async def listar_cargos(self) -> dict[str, Any]:
        return await self._chamar("listar_cargos", {})

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any]:
        return await self._chamar("consultar_colaborador", {"nome_ou_email": nome_ou_email})

    async def _chamar(self, ferramenta: str, argumentos: dict[str, str]) -> dict[str, Any]:
        try:
            async with asyncio.timeout(self._timeout_segundos):
                resultado = await self._executar(ferramenta, argumentos)
        except TimeoutError as erro:
            raise ErroDiretorio(f"tempo esgotado ao chamar {ferramenta}") from erro
        except ErroDiretorio:
            raise
        except Exception as erro:
            raise ErroDiretorio(f"falha ao chamar {ferramenta}: {erro}") from erro
        return _conteudo_estruturado(ferramenta, resultado)

    async def _executar(self, ferramenta: str, argumentos: dict[str, str]) -> Any:
        async with streamablehttp_client(self._url, timeout=self._timeout_segundos) as (leitura, escrita, _):
            async with ClientSession(leitura, escrita) as sessao:
                await sessao.initialize()
                return await sessao.call_tool(ferramenta, argumentos)


def _conteudo_estruturado(ferramenta: str, resultado: Any) -> dict[str, Any]:
    if resultado.isError:
        raise ErroDiretorio(f"o diretório respondeu erro para {ferramenta}")
    if not isinstance(resultado.structuredContent, dict):
        raise ErroDiretorio(f"resposta sem conteúdo estruturado para {ferramenta}")
    return resultado.structuredContent
