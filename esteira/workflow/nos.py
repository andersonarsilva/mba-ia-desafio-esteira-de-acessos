import asyncio
import json
from collections import defaultdict
from typing import Any

from google.adk.agents.context import Context
from google.adk.events.request_input import RequestInput

from esteira.agente.extrator import PedidoExtraido
from esteira.dependencias import obter_dependencias
from esteira.dominio.modelos import Acesso
from esteira.dominio.politica import calcular_plano, universo_de_revogacao
from esteira.persistencia.repositorio import RepositorioPedido
from esteira.sistemas.adaptadores import CONTA_EMAIL
from esteira.sistemas.execucao import conceder_no_sistema, revogar_no_sistema
from esteira.workflow.validacao import PedidoValidado, Pergunta, validar_pedido

CHAVE_PEDIDO = "pedido_id"
CHAVE_EXTRAIDO = "pedido_extraido"
CHAVE_PLANO = "plano"
SISTEMAS = ("email", "github", "chat", "nuvem")

ROTA_PERGUNTAR = "perguntar"
ROTA_ADMISSAO = "admissao"
ROTA_DESLIGAMENTO = "desligamento"


def _repositorio(ctx: Context) -> RepositorioPedido:
    return obter_dependencias().repositorio(ctx.state[CHAVE_PEDIDO])


def conversa_com_rh(repositorio: RepositorioPedido) -> str:
    """Texto do pedido original seguido das perguntas e respostas, na ordem, lido da trilha persistida."""
    linhas: list[str] = []
    for entrada in obter_dependencias().trilha(repositorio.pedido_id):
        if entrada.etapa == "pedido_recebido":
            linhas.append(f"Pedido do RH: {entrada.detalhe['texto']}")
        elif entrada.etapa == "pergunta_rh":
            linhas.append(f"Pergunta ao RH: {entrada.detalhe['mensagem']}")
        elif entrada.etapa == "resposta_rh":
            linhas.append(f"Resposta do RH: {entrada.detalhe['texto']}")
    return "\n".join(linhas)


def _somente_rh(conversa: str) -> str:
    """Só o que o RH escreveu: as perguntas listam opções válidas e não podem servir de evidência."""
    return "\n".join(linha for linha in conversa.splitlines() if not linha.startswith("Pergunta ao RH:"))


async def preparar_entrada(ctx: Context, node_input: Any) -> str:
    """Entrega ao agente a conversa e o catálogo do diretório, lido pelo MCP.

    Com o catálogo em mãos o agente costuma responder numa única chamada ao modelo, em vez de uma
    por ferramenta, o que importa no plano gratuito do Gemini, limitado por dia e por modelo.
    """
    ctx.state[CHAVE_EXTRAIDO] = None
    repositorio = _repositorio(ctx)
    diretorio = _DiretorioAuditado(repositorio)
    times = await diretorio.listar_times()
    cargos = await diretorio.listar_cargos()
    catalogo = {
        "times": [{"id": t["id"], "nome": t["nome"]} for t in times["times"]],
        "cargos": cargos["cargos"],
        "niveis": cargos["niveis"],
    }
    return f"{conversa_com_rh(repositorio)}\n\nCatálogo do diretório (via MCP): {json.dumps(catalogo, ensure_ascii=False)}"


async def validar(ctx: Context, node_input: Any) -> dict[str, Any]:
    repositorio = _repositorio(ctx)
    bruto = node_input if isinstance(node_input, dict) else ctx.state.get(CHAVE_EXTRAIDO)
    extraido = PedidoExtraido.model_validate(bruto) if isinstance(bruto, dict) else None
    repositorio.registrar("pedido_extraido", {"pelo_agente": extraido.model_dump() if extraido else None})

    texto_rh = _somente_rh(conversa_com_rh(repositorio))
    resultado = await validar_pedido(extraido, texto_rh, _DiretorioAuditado(repositorio))
    if isinstance(resultado, Pergunta):
        ctx.route = ROTA_PERGUNTAR
        return resultado.model_dump()

    repositorio.registrar("pedido_estruturado", resultado.model_dump())
    repositorio.atualizar(pedido=resultado.pedido.model_dump(exclude_none=True))
    ctx.route = resultado.pedido.tipo
    return resultado.model_dump()


async def perguntar_rh(ctx: Context, node_input: dict[str, Any]) -> RequestInput:
    repositorio = _repositorio(ctx)
    numero = sum(1 for e in obter_dependencias().trilha(repositorio.pedido_id) if e.etapa == "pergunta_rh") + 1
    pendencia = {
        "id": f"{repositorio.pedido_id}-pergunta-{numero}",
        "tipo": "dado_faltante",
        "mensagem": node_input["mensagem"],
    }
    repositorio.registrar("pergunta_rh", {**pendencia, "motivo": node_input["motivo"]})
    repositorio.atualizar(situacao="aguardando_resposta", pendencia=pendencia)
    return RequestInput(interrupt_id=pendencia["id"], message=pendencia["mensagem"], payload=pendencia)


async def planejar(ctx: Context, node_input: dict[str, Any]) -> dict[str, Any]:
    """Garantia 1: a lista de acessos sai da política aplicada em código, nunca do modelo."""
    validado = PedidoValidado.model_validate(node_input)
    pedido = validado.pedido
    if pedido.time is None or pedido.nivel is None:
        raise ValueError("admissão sem time ou nível chegou ao planejamento")
    plano = calcular_plano(obter_dependencias().politica, pedido.time, pedido.nivel)
    contexto = {
        "email": validado.email,
        "gestor": validado.gestor.model_dump() if validado.gestor else None,
        "normais": _por_sistema(plano.normais),
        "sensiveis": _por_sistema(plano.sensiveis),
    }
    ctx.state[CHAVE_PLANO] = contexto
    _repositorio(ctx).registrar(
        "plano_de_acessos",
        {"email": validado.email, "normais": plano.model_dump()["normais"], "sensiveis": plano.model_dump()["sensiveis"]},
    )
    return contexto


def _por_sistema(acessos: list[Acesso]) -> dict[str, list[str]]:
    agrupado: dict[str, list[str]] = defaultdict(list)
    for acesso in acessos:
        agrupado[acesso.sistema].append(acesso.recurso)
    return dict(agrupado)


def criar_no_concessao(sistema: str):
    async def conceder(ctx: Context, node_input: dict[str, Any]) -> dict[str, Any]:
        recursos = node_input["normais"].get(sistema, [])
        repositorio = _repositorio(ctx)
        adaptador = obter_dependencias().adaptador(sistema, repositorio)
        await conceder_no_sistema(adaptador, node_input["email"], recursos, repositorio)
        return {"sistema": sistema, "recursos": recursos}

    conceder.__name__ = f"conceder_{sistema}"
    return conceder


async def solicitar_aprovacao(ctx: Context, node_input: dict[str, Any]) -> Any:
    """Garantia 2: o sensível fica pendente até o gestor do time responder; os ramos irmãos seguem."""
    sensiveis = node_input["sensiveis"]
    if not sensiveis:
        return {"necessaria": False}
    repositorio = _repositorio(ctx)
    gestor = node_input["gestor"]
    acessos = [{"sistema": s, "recurso": r} for s, recursos in sensiveis.items() for r in recursos]
    descricao = ", ".join(f"{a['recurso']} ({a['sistema']})" for a in acessos)
    pendencia = {
        "id": f"{repositorio.pedido_id}-aprovacao",
        "tipo": "aprovacao",
        "mensagem": f"{gestor['nome']}, aprova os acessos sensíveis {descricao} para {node_input['email']}?",
        "gestor": gestor,
        "acessos_sensiveis": acessos,
    }
    repositorio.registrar("aprovacao_solicitada", pendencia)
    repositorio.atualizar(situacao="aguardando_resposta", pendencia=pendencia)
    return RequestInput(interrupt_id=pendencia["id"], message=pendencia["mensagem"], payload=pendencia)


async def conceder_sensiveis(ctx: Context, node_input: dict[str, Any]) -> dict[str, Any]:
    if node_input.get("necessaria") is False:
        return {"sensiveis": "nenhum"}
    if node_input.get("aprovado") is not True:
        return {"sensiveis": "recusados"}
    plano = ctx.state[CHAVE_PLANO]
    repositorio = _repositorio(ctx)
    dependencias = obter_dependencias()
    await asyncio.gather(
        *(
            conceder_no_sistema(dependencias.adaptador(sistema, repositorio), plano["email"], recursos, repositorio)
            for sistema, recursos in plano["sensiveis"].items()
        )
    )
    return {"sensiveis": "concedidos"}


def criar_no_revogacao(sistema: str):
    async def revogar(ctx: Context, node_input: dict[str, Any]) -> dict[str, Any]:
        """Garantia 5: o universo de revogação é tudo que a política pode conceder, e não só o plano da pessoa."""
        email = node_input["email"]
        universo = universo_de_revogacao(obter_dependencias().politica)
        candidatos = {
            "email": [CONTA_EMAIL],
            "github": universo.times_github,
            "chat": universo.canais,
            "nuvem": [],
        }[sistema]
        repositorio = _repositorio(ctx)
        await revogar_no_sistema(obter_dependencias().adaptador(sistema, repositorio), email, candidatos, repositorio)
        return {"sistema": sistema}

    revogar.__name__ = f"revogar_{sistema}"
    return revogar


async def concluir(ctx: Context, node_input: Any) -> dict[str, Any]:
    repositorio = _repositorio(ctx)
    acessos = repositorio.acessos()
    repositorio.atualizar(situacao="concluido", pendencia=None, acessos=acessos)
    repositorio.registrar("pedido_concluido", {"acessos": acessos})
    return {"situacao": "concluido"}


class _DiretorioAuditado:
    """Repassa as consultas ao servidor MCP e as registra na trilha do pedido."""

    def __init__(self, repositorio: RepositorioPedido) -> None:
        self._repositorio = repositorio
        self._cliente = obter_dependencias().diretorio

    async def _consultar(self, ferramenta: str, argumentos: dict[str, str]) -> dict[str, Any]:
        resultado: dict[str, Any] = await getattr(self._cliente, ferramenta)(**argumentos)
        self._repositorio.registrar(
            "consulta_diretorio",
            {"origem": "validacao", "ferramenta": ferramenta, "argumentos": argumentos, "resultado": resultado},
        )
        return resultado

    async def listar_times(self) -> dict[str, Any]:
        return await self._consultar("listar_times", {})

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any]:
        return await self._consultar("consultar_time", {"nome_ou_id": nome_ou_id})

    async def listar_cargos(self) -> dict[str, Any]:
        return await self._consultar("listar_cargos", {})

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any]:
        return await self._consultar("consultar_colaborador", {"nome_ou_email": nome_ou_email})
