from pathlib import Path
from typing import Literal

from google.adk.agents import LlmAgent
from google.adk.models import FallbackModel, Gemini
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.genai import types
from pydantic import BaseModel, Field

CAMINHO_PROMPT = Path(__file__).parent / "prompts" / "extrator.md"
FERRAMENTAS_DIRETORIO = ["listar_times", "consultar_time", "listar_cargos", "consultar_colaborador"]
NOME_AGENTE = "extrator"
TIMEOUT_MODELO_MS = 120_000
REPETICAO_POR_MODELO = types.HttpRetryOptions(attempts=3, initial_delay=2.0, max_delay=20.0)


class PedidoExtraido(BaseModel):
    tipo: Literal["admissao", "desligamento"] | None = Field(default=None)
    pessoa: str | None = Field(default=None, description="Nome completo como escrito pelo RH")
    time: str | None = Field(default=None, description="Id do time no diretório, ou o texto do RH se não existir")
    cargo: str | None = Field(default=None, description="Id do cargo no diretório, ou o texto do RH se não existir")
    nivel: str | None = Field(default=None, description="Nível do diretório, ou o texto do RH se não existir")


def construir_modelo(modelos: list[str]) -> FallbackModel:
    """Cada modelo repete as próprias falhas transitórias; esgotada a cota de um (429), passa ao próximo."""
    return FallbackModel(models=[Gemini(model=nome, retry_options=REPETICAO_POR_MODELO) for nome in modelos])


def construir_extrator(modelos: list[str], url_diretorio: str) -> LlmAgent:
    diretorio = McpToolset(
        connection_params=StreamableHTTPConnectionParams(url=url_diretorio),
        tool_filter=FERRAMENTAS_DIRETORIO,
    )
    return LlmAgent(
        name=NOME_AGENTE,
        model=construir_modelo(modelos),
        instruction=CAMINHO_PROMPT.read_text(encoding="utf-8"),
        tools=[diretorio],
        output_schema=PedidoExtraido,
        include_contents="none",
        generate_content_config=types.GenerateContentConfig(
            temperature=0,
            http_options=types.HttpOptions(timeout=TIMEOUT_MODELO_MS),
        ),
    )
