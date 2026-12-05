from typing import Any, Literal

from pydantic import BaseModel, Field

from esteira.persistencia.db import EntradaTrilha, RegistroPedido


class NovoPedido(BaseModel):
    texto: str = Field(min_length=1)


class NovaResposta(BaseModel):
    pendencia_id: str = Field(min_length=1)
    resposta: dict[str, Any]


class Acessos(BaseModel):
    criados: list[dict[str, str]]
    revogados: list[dict[str, str]]


class PedidoResposta(BaseModel):
    pedido_id: str
    situacao: Literal["aguardando_resposta", "concluido", "falhou"]
    pendencia: dict[str, Any] | None
    pedido: dict[str, Any] | None
    acessos: Acessos

    @classmethod
    def de_registro(cls, registro: RegistroPedido) -> "PedidoResposta":
        return cls(
            pedido_id=registro.pedido_id,
            situacao=registro.situacao,
            pendencia=registro.pendencia,
            pedido=registro.pedido,
            acessos=Acessos.model_validate(registro.acessos),
        )


class ItemTrilha(BaseModel):
    horario: str
    etapa: str
    detalhe: dict[str, Any]

    @classmethod
    def de_entrada(cls, entrada: EntradaTrilha) -> "ItemTrilha":
        return cls(horario=entrada.horario, etapa=entrada.etapa, detalhe=entrada.detalhe)
