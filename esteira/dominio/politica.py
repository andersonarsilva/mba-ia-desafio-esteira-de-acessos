import json
from collections.abc import Iterable, Sequence
from pathlib import Path

from pydantic import BaseModel, Field

from esteira.config import RAIZ
from esteira.dominio.modelos import Acesso, PlanoDeAcessos, UniversoRevogacao

CAMINHO_POLITICA = RAIZ / "dados" / "politica.json"
CONTA_EMAIL = "conta"


class BlocoPolitica(BaseModel):
    email: bool = False
    times_github: list[str] = Field(default_factory=list)
    canais: list[str] = Field(default_factory=list)
    papeis_nuvem: list[str] = Field(default_factory=list)


class Politica(BaseModel):
    todos: BlocoPolitica = Field(default_factory=BlocoPolitica)
    por_time: dict[str, BlocoPolitica] = Field(default_factory=dict)
    por_nivel: dict[str, BlocoPolitica] = Field(default_factory=dict)
    sensiveis: BlocoPolitica = Field(default_factory=BlocoPolitica)


def carregar_politica(caminho: Path = CAMINHO_POLITICA) -> Politica:
    with caminho.open(encoding="utf-8") as arquivo:
        return Politica.model_validate(json.load(arquivo))


def calcular_plano(politica: Politica, time: str, nivel: str) -> PlanoDeAcessos:
    camadas = (
        politica.todos,
        politica.por_time.get(time, BlocoPolitica()),
        politica.por_nivel.get(nivel, BlocoPolitica()),
    )
    previstos = _sem_repetir(_acessos_de(camadas))
    sensiveis_marcados = set(_acessos_de((politica.sensiveis,)))
    return PlanoDeAcessos(
        normais=[acesso for acesso in previstos if acesso not in sensiveis_marcados],
        sensiveis=[acesso for acesso in previstos if acesso in sensiveis_marcados],
    )


def universo_de_revogacao(politica: Politica) -> UniversoRevogacao:
    blocos = [politica.todos, *politica.por_time.values(), *politica.por_nivel.values(), politica.sensiveis]
    return UniversoRevogacao(
        times_github=_sem_repetir([time for bloco in blocos for time in bloco.times_github]),
        canais=_sem_repetir([canal for bloco in blocos for canal in bloco.canais]),
    )


def _acessos_de(camadas: Sequence[BlocoPolitica]) -> list[Acesso]:
    acessos: list[Acesso] = []
    if any(camada.email for camada in camadas):
        acessos.append(Acesso(sistema="email", recurso=CONTA_EMAIL))
    for camada in camadas:
        acessos.extend(Acesso(sistema="github", recurso=time) for time in camada.times_github)
        acessos.extend(Acesso(sistema="chat", recurso=canal) for canal in camada.canais)
        acessos.extend(Acesso(sistema="nuvem", recurso=papel) for papel in camada.papeis_nuvem)
    return acessos


def _sem_repetir[T](itens: Iterable[T]) -> list[T]:
    return list(dict.fromkeys(itens))
