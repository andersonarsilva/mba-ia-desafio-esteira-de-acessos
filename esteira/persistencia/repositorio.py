import sqlite3
from typing import Any

from esteira.persistencia import db
from esteira.sistemas.execucao import ACAO_CONCEDER, ACAO_REVOGAR

STATUS_CONCLUIDA = "concluida"


class RepositorioPedido:
    """Acesso ao banco escopado em um pedido: trilha de auditoria e ledger de operações."""

    def __init__(self, conexao: sqlite3.Connection, pedido_id: str) -> None:
        self._conexao = conexao
        self.pedido_id = pedido_id

    def registrar(self, etapa: str, detalhe: dict[str, Any]) -> None:
        db.adicionar_trilha(self._conexao, self.pedido_id, etapa, detalhe)

    def registrar_chamada(self, detalhe: dict[str, Any]) -> None:
        self.registrar("chamada_sistema", detalhe)

    def ja_concluida(self, sistema: str, recurso: str, acao: str) -> bool:
        operacao = db.obter_operacao(self._conexao, self.pedido_id, sistema, recurso, acao)
        return operacao is not None and operacao.status == STATUS_CONCLUIDA

    def marcar_concluida(self, sistema: str, recurso: str, acao: str, resultado: str) -> None:
        db.registrar_operacao(
            self._conexao, self.pedido_id, sistema, recurso, acao, STATUS_CONCLUIDA, {"resultado": resultado}
        )
        self.registrar(
            "acesso_concedido" if acao == ACAO_CONCEDER else "acesso_revogado",
            {"sistema": sistema, "recurso": recurso, "resultado": resultado},
        )

    def obter(self) -> db.RegistroPedido:
        registro = db.obter_pedido(self._conexao, self.pedido_id)
        if registro is None:
            raise LookupError(f"pedido {self.pedido_id} não encontrado")
        return registro

    def atualizar(self, **campos: Any) -> db.RegistroPedido:
        atualizado = self.obter().model_copy(update={**campos, "atualizado_em": db.agora_iso()})
        db.salvar_pedido(self._conexao, atualizado)
        return atualizado

    def acessos(self) -> dict[str, list[dict[str, str]]]:
        operacoes = db.listar_operacoes(self._conexao, self.pedido_id)
        return {
            "criados": [_item(o) for o in operacoes if o.acao == ACAO_CONCEDER],
            "revogados": [_item(o) for o in operacoes if o.acao == ACAO_REVOGAR],
        }


def _item(operacao: db.Operacao) -> dict[str, str]:
    recurso = operacao.recurso.split("#", 1)[0]
    return {"sistema": operacao.sistema, "recurso": recurso}
