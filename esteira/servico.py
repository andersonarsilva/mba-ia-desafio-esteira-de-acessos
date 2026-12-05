import asyncio
import logging
import uuid
from typing import Any

from google.adk.apps import App
from google.adk.apps.app import ResumabilityConfig
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService
from google.adk.workflow import BaseNode
from google.adk.workflow.utils._workflow_hitl_utils import create_request_input_response
from google.genai import types

from esteira.agente.extrator import construir_extrator
from esteira.auditoria.plugin import PluginAuditoria
from esteira.dependencias import Dependencias
from esteira.persistencia import db
from esteira.persistencia.repositorio import RepositorioPedido
from esteira.workflow.grafo import NOME_WORKFLOW, construir_workflow
from esteira.workflow.nos import CHAVE_PEDIDO

USUARIO_RH = "rh"
logger = logging.getLogger(__name__)


class PedidoNaoEncontrado(Exception):
    pass


class PendenciaInexistente(Exception):
    pass


class RespostaInvalida(Exception):
    pass


class Esteira:
    """Executa o workflow pelo Runner do ADK: abre pedidos, retoma pausas e mantém o estado no banco.

    Sessões do ADK e pedidos ficam em SQLite, então uma pausa sobrevive ao reinício do processo:
    a resposta seguinte retoma a sessão do ponto em que parou.
    """

    def __init__(self, dependencias: Dependencias, extrator: BaseNode | None = None) -> None:
        configuracoes = dependencias.configuracoes
        if extrator is None:
            configuracoes.exportar_credenciais_gemini()
            extrator = construir_extrator(configuracoes.modelos_extrator, configuracoes.diretorio_mcp_url)
        self._dependencias = dependencias
        caminho_sessoes = configuracoes.caminho_banco.with_name("adk-sessoes.db")
        caminho_sessoes.parent.mkdir(parents=True, exist_ok=True)
        self._sessoes = DatabaseSessionService(db_url=f"sqlite+aiosqlite:///{caminho_sessoes}")
        self._runner = Runner(
            app=App(
                name=NOME_WORKFLOW,
                root_agent=construir_workflow(extrator),
                plugins=[PluginAuditoria()],
                resumability_config=ResumabilityConfig(is_resumable=True),
            ),
            session_service=self._sessoes,
        )
        self._trava = asyncio.Lock()

    async def abrir_pedido(self, texto: str) -> db.RegistroPedido:
        async with self._trava:
            pedido_id = uuid.uuid4().hex
            agora = db.agora_iso()
            db.salvar_pedido(
                self._dependencias.conexao,
                db.RegistroPedido(
                    pedido_id=pedido_id,
                    session_id=pedido_id,
                    situacao="aguardando_resposta",
                    pendencia=None,
                    pedido=None,
                    acessos={"criados": [], "revogados": []},
                    criado_em=agora,
                    atualizado_em=agora,
                ),
            )
            repositorio = self._dependencias.repositorio(pedido_id)
            repositorio.registrar("pedido_recebido", {"texto": texto})
            await self._sessoes.create_session(
                app_name=NOME_WORKFLOW, user_id=USUARIO_RH, session_id=pedido_id, state={CHAVE_PEDIDO: pedido_id}
            )
            await self._executar(pedido_id, types.Content(role="user", parts=[types.Part(text=texto)]))
            return repositorio.obter()

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: dict[str, Any]) -> db.RegistroPedido:
        async with self._trava:
            registro = self.consultar(pedido_id)
            pendencia = registro.pendencia
            if pendencia is None or pendencia.get("id") != pendencia_id:
                raise PendenciaInexistente(pendencia_id)

            repositorio = self._dependencias.repositorio(pedido_id)
            entrada = self._registrar_resposta(repositorio, pendencia, resposta)
            repositorio.atualizar(pendencia=None)
            parte = create_request_input_response(pendencia_id, entrada)
            await self._executar(pedido_id, types.Content(role="user", parts=[parte]))
            return repositorio.obter()

    def consultar(self, pedido_id: str) -> db.RegistroPedido:
        registro = db.obter_pedido(self._dependencias.conexao, pedido_id)
        if registro is None:
            raise PedidoNaoEncontrado(pedido_id)
        return registro.model_copy(update={"acessos": self._dependencias.repositorio(pedido_id).acessos()})

    def trilha(self, pedido_id: str) -> list[db.EntradaTrilha]:
        self.consultar(pedido_id)
        return self._dependencias.trilha(pedido_id)

    @staticmethod
    def _registrar_resposta(repositorio: RepositorioPedido, pendencia: dict[str, Any], resposta: dict[str, Any]) -> dict[str, Any]:
        if pendencia["tipo"] == "aprovacao":
            aprovado = resposta.get("aprovado")
            if not isinstance(aprovado, bool):
                raise RespostaInvalida('a resposta de uma aprovação é {"aprovado": true} ou {"aprovado": false}')
            repositorio.registrar(
                "decisao_gestor",
                {"pendencia_id": pendencia["id"], "gestor": pendencia["gestor"], "aprovado": aprovado},
            )
            return {"aprovado": aprovado}
        texto = resposta.get("texto")
        if not isinstance(texto, str) or not texto.strip():
            raise RespostaInvalida('a resposta de um dado faltante é {"texto": "..."}')
        repositorio.registrar("resposta_rh", {"pendencia_id": pendencia["id"], "texto": texto})
        return {"texto": texto}

    async def _executar(self, pedido_id: str, mensagem: types.Content) -> None:
        repositorio = self._dependencias.repositorio(pedido_id)
        erros: list[str] = []
        try:
            async for evento in self._runner.run_async(
                user_id=USUARIO_RH, session_id=pedido_id, new_message=mensagem
            ):
                if evento.error_code or evento.error_message:
                    erros.append(f"{evento.error_code}: {evento.error_message}")
        except Exception as erro:
            logger.exception("falha ao executar o pedido %s", pedido_id)
            erros.append(f"{type(erro).__name__}: {erro}")

        registro = repositorio.obter()
        if registro.situacao == "concluido":
            return
        if erros or registro.pendencia is None:
            motivo = erros or ["o workflow terminou sem concluir e sem pendência"]
            repositorio.registrar("pedido_falhou", {"erros": motivo})
            repositorio.atualizar(situacao="falhou", pendencia=None)
