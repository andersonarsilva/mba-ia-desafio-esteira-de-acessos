import sqlite3
from dataclasses import dataclass
from functools import cached_property

import httpx

from esteira.config import Configuracoes, obter_configuracoes
from esteira.diretorio.cliente_mcp import ClienteDiretorio
from esteira.dominio.politica import Politica, carregar_politica
from esteira.persistencia import db
from esteira.persistencia.repositorio import RepositorioPedido
from esteira.sistemas.adaptadores import (
    Adaptador,
    AdaptadorChat,
    AdaptadorEmail,
    AdaptadorGithub,
    AdaptadorNuvem,
)
from esteira.sistemas.cliente import ClienteSistemas


@dataclass
class Dependencias:
    """Recursos compartilhados pelos nós do workflow e pela API, criados uma vez por processo."""

    configuracoes: Configuracoes

    @cached_property
    def conexao(self) -> sqlite3.Connection:
        return db.abrir_banco(self.configuracoes.caminho_banco)

    @cached_property
    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient()

    @cached_property
    def diretorio(self) -> ClienteDiretorio:
        return ClienteDiretorio(self.configuracoes.diretorio_mcp_url)

    @cached_property
    def politica(self) -> Politica:
        return carregar_politica()

    def repositorio(self, pedido_id: str) -> RepositorioPedido:
        return RepositorioPedido(self.conexao, pedido_id)

    def trilha(self, pedido_id: str) -> list[db.EntradaTrilha]:
        return db.listar_trilha(self.conexao, pedido_id)

    def adaptador(self, sistema: str, repositorio: RepositorioPedido) -> Adaptador:
        cliente = ClienteSistemas(self.http, self.configuracoes.sistemas_url, repositorio.registrar_chamada)
        match sistema:
            case "email":
                return AdaptadorEmail(cliente)
            case "github":
                return AdaptadorGithub(cliente)
            case "chat":
                return AdaptadorChat(cliente, repositorio.pedido_id)
            case "nuvem":
                return AdaptadorNuvem(cliente)
        raise ValueError(f"sistema desconhecido: {sistema}")

    async def fechar(self) -> None:
        if "http" in self.__dict__:
            await self.http.aclose()
        if "conexao" in self.__dict__:
            self.conexao.close()


_dependencias: Dependencias | None = None


def obter_dependencias() -> Dependencias:
    global _dependencias
    if _dependencias is None:
        _dependencias = Dependencias(obter_configuracoes())
    return _dependencias


def definir_dependencias(dependencias: Dependencias | None) -> None:
    global _dependencias
    _dependencias = dependencias
