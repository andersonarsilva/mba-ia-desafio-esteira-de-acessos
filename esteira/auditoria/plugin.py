import logging
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events.event import Event
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from esteira.agente.extrator import FERRAMENTAS_DIRETORIO
from esteira.dependencias import obter_dependencias

CHAVE_PEDIDO = "pedido_id"
logger = logging.getLogger(__name__)


class PluginAuditoria(BasePlugin):
    """Leva para a trilha do pedido o que acontece dentro do ADK: consultas do agente ao diretório,
    erros do modelo e de ferramentas, e a conclusão de cada nó do workflow.

    O pedido extraído pelo agente não chega aqui como saída de nó, por isso o nó `validar` o grava
    na trilha explicitamente.
    """

    def __init__(self) -> None:
        super().__init__(name="auditoria")

    async def after_tool_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext, result: dict[str, Any]
    ) -> dict[str, Any] | None:
        if tool.name in FERRAMENTAS_DIRETORIO:
            _registrar(
                tool_context.state.get(CHAVE_PEDIDO),
                "consulta_diretorio",
                {"origem": "agente", "ferramenta": tool.name, "argumentos": tool_args, "resultado": _resumir(result)},
            )
        return None

    async def on_tool_error_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext, error: Exception
    ) -> dict[str, Any] | None:
        _registrar(
            tool_context.state.get(CHAVE_PEDIDO),
            "erro_ferramenta",
            {"ferramenta": tool.name, "argumentos": tool_args, "erro": str(error)},
        )
        return None

    async def on_model_error_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest, error: Exception
    ) -> LlmResponse | None:
        _registrar(
            callback_context.state.get(CHAVE_PEDIDO),
            "erro_modelo",
            {"modelo": llm_request.model, "erro": str(error)[:500]},
        )
        return None

    async def on_event_callback(self, *, invocation_context: InvocationContext, event: Event) -> Event | None:
        caminho = event.node_info.path if event.node_info else ""
        if caminho and event.output is not None and not event.partial:
            _registrar(
                invocation_context.session.state.get(CHAVE_PEDIDO),
                "no_concluido",
                {"no": _nome_do_no(caminho), "caminho": caminho},
            )
        return None


def _registrar(pedido_id: str | None, etapa: str, detalhe: dict[str, Any]) -> None:
    if not pedido_id:
        logger.warning("evento de auditoria sem pedido_id: %s", etapa)
        return
    obter_dependencias().repositorio(pedido_id).registrar(etapa, detalhe)


def _nome_do_no(caminho: str) -> str:
    return caminho.rsplit("/", 1)[-1].split("@", 1)[0]


def _resumir(resultado: Any) -> Any:
    if isinstance(resultado, dict) and "structuredContent" in resultado:
        return resultado["structuredContent"]
    return resultado
