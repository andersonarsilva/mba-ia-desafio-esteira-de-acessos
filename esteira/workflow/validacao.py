import re
import unicodedata
from typing import Any, Protocol

from pydantic import BaseModel

from esteira.agente.extrator import PedidoExtraido
from esteira.dominio.email import gerar_email
from esteira.dominio.modelos import PedidoEstruturado


class Diretorio(Protocol):
    async def listar_times(self) -> dict[str, Any]: ...

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any]: ...

    async def listar_cargos(self) -> dict[str, Any]: ...

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any]: ...


class Gestor(BaseModel):
    nome: str
    email: str


class PedidoValidado(BaseModel):
    pedido: PedidoEstruturado
    email: str
    gestor: Gestor | None = None


class Pergunta(BaseModel):
    mensagem: str
    motivo: str


def normalizar(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def _radical(palavra: str) -> str:
    return re.escape(palavra[:-1]) + r"\w*" if len(palavra) > 3 else re.escape(palavra)


def citado_no_texto(nome_oficial: str, texto_rh: str) -> bool:
    """Confere se o valor aceito aparece no que o RH escreveu, aceitando flexão de gênero e número.

    É a trava contra o modelo trocar um valor inexistente (como "Jurídico") por um parecido que exista.
    """
    palavras = re.findall(r"\w+", normalizar(nome_oficial).replace("-", " "))
    if not palavras:
        return False
    padrao = r"\b" + r"\W+".join(_radical(p) for p in palavras) + r"\b"
    return re.search(padrao, normalizar(texto_rh)) is not None


async def validar_pedido(
    extraido: PedidoExtraido | None, texto_rh: str, diretorio: Diretorio
) -> PedidoValidado | Pergunta:
    if extraido is None or extraido.tipo is None:
        return Pergunta(
            mensagem="O pedido é de admissão ou de desligamento? Informe também o nome completo da pessoa.",
            motivo="tipo_ausente",
        )
    if not extraido.pessoa or len(extraido.pessoa.split()) < 2:
        return Pergunta(mensagem="Qual é o nome completo da pessoa (nome e sobrenome)?", motivo="pessoa_ausente")
    if extraido.tipo == "desligamento":
        return await _validar_desligamento(extraido.pessoa, diretorio)
    return await _validar_admissao(extraido, texto_rh, diretorio)


async def _validar_desligamento(pessoa: str, diretorio: Diretorio) -> PedidoValidado | Pergunta:
    colaborador = await diretorio.consultar_colaborador(pessoa)
    if not colaborador.get("encontrado") or colaborador.get("situacao") != "ativo":
        return Pergunta(
            mensagem=f"Não encontrei {pessoa} entre os colaboradores ativos do diretório. Qual é o nome completo ou o e-mail corporativo da pessoa?",
            motivo="colaborador_nao_encontrado",
        )
    return PedidoValidado(
        pedido=PedidoEstruturado(tipo="desligamento", pessoa=colaborador["nome"]),
        email=colaborador["email"],
    )


async def _validar_admissao(extraido: PedidoExtraido, texto_rh: str, diretorio: Diretorio) -> PedidoValidado | Pergunta:
    pessoa = extraido.pessoa or ""
    time = await _resolver_time(extraido.time, texto_rh, diretorio)
    if isinstance(time, Pergunta):
        return _personalizar(time, pessoa)

    catalogo = await diretorio.listar_cargos()
    cargo = _resolver_no_catalogo(
        extraido.cargo,
        texto_rh,
        {c["id"]: c["nome"] for c in catalogo["cargos"]},
        campo="cargo",
    )
    if isinstance(cargo, Pergunta):
        return _personalizar(cargo, pessoa)
    nivel = _resolver_no_catalogo(
        extraido.nivel,
        texto_rh,
        {n: n for n in catalogo["niveis"]},
        campo="nivel",
    )
    if isinstance(nivel, Pergunta):
        return _personalizar(nivel, pessoa)

    gestor = time["gestor"]
    return PedidoValidado(
        pedido=PedidoEstruturado(tipo="admissao", pessoa=pessoa, time=time["id"], cargo=cargo, nivel=nivel),
        email=gerar_email(pessoa),
        gestor=Gestor(nome=gestor["nome"], email=gestor["email"]),
    )


async def _resolver_time(valor: str | None, texto_rh: str, diretorio: Diretorio) -> dict[str, Any] | Pergunta:
    if not valor:
        return Pergunta(mensagem="Qual é o time de {pessoa}?", motivo="time_ausente")
    encontrado = await diretorio.consultar_time(valor)
    if encontrado.get("encontrado") and (
        citado_no_texto(encontrado["nome"], texto_rh) or citado_no_texto(encontrado["id"], texto_rh)
    ):
        return encontrado
    times = await diretorio.listar_times()
    validos = ", ".join(t["nome"] for t in times["times"])
    return Pergunta(
        mensagem=f"O time \"{valor}\" não existe no diretório. Qual é o time de {{pessoa}}? Times válidos: {validos}.",
        motivo="time_inexistente",
    )


def _resolver_no_catalogo(valor: str | None, texto_rh: str, catalogo: dict[str, str], campo: str) -> str | Pergunta:
    rotulo = {"cargo": "o cargo", "nivel": "o nível"}[campo]
    validos = ", ".join(catalogo.values())
    if not valor:
        return Pergunta(
            mensagem=f"Qual é {rotulo} de {{pessoa}}? Opções: {validos}.", motivo=f"{campo}_ausente"
        )
    procurado = normalizar(valor).replace(" ", "-")
    for identificador, nome in catalogo.items():
        if procurado in (normalizar(identificador), normalizar(nome).replace(" ", "-")):
            if citado_no_texto(nome, texto_rh) or citado_no_texto(identificador, texto_rh):
                return identificador
    return Pergunta(
        mensagem=f"{rotulo.capitalize()} \"{valor}\" não existe no diretório. Qual é {rotulo} de {{pessoa}}? Opções: {validos}.",
        motivo=f"{campo}_inexistente",
    )


def _personalizar(pergunta: Pergunta, pessoa: str) -> Pergunta:
    return pergunta.model_copy(update={"mensagem": pergunta.mensagem.replace("{pessoa}", pessoa)})
