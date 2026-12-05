from typing import Literal

from pydantic import BaseModel, ConfigDict


class PedidoEstruturado(BaseModel):
    tipo: Literal["admissao", "desligamento"]
    pessoa: str
    time: str | None = None
    cargo: str | None = None
    nivel: str | None = None


class Acesso(BaseModel):
    model_config = ConfigDict(frozen=True)

    sistema: Literal["email", "github", "chat", "nuvem"]
    recurso: str


class PlanoDeAcessos(BaseModel):
    normais: list[Acesso]
    sensiveis: list[Acesso]


class UniversoRevogacao(BaseModel):
    times_github: list[str]
    canais: list[str]
