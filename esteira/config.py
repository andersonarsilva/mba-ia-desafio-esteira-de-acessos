import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent
MODELO_PADRAO = "gemini-3.5-flash"
MODELOS_RESERVA_PADRAO = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"


class ConfiguracaoInvalida(Exception):
    pass


class Configuracoes(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ / ".env", env_file_encoding="utf-8", extra="ignore")

    chave_google: SecretStr | None = Field(default=None, validation_alias="GOOGLE_API_KEY")
    usar_vertex: str = Field(default="FALSE", validation_alias="GOOGLE_GENAI_USE_VERTEXAI")
    modelo_extrator: str = Field(default=MODELO_PADRAO, validation_alias="ESTEIRA_MODELO_EXTRATOR")
    modelos_reserva: str = Field(default=MODELOS_RESERVA_PADRAO, validation_alias="ESTEIRA_MODELOS_RESERVA")
    sistemas_url: str = Field(default="http://localhost:8100", validation_alias="NIMBUS_SISTEMAS_URL")
    diretorio_mcp_url: str = Field(
        default="http://localhost:8765/mcp", validation_alias="NIMBUS_DIRETORIO_MCP_URL"
    )
    db_path: Path = Field(default=Path("var/esteira.db"), validation_alias="ESTEIRA_DB_PATH")
    porta_api: int = Field(default=8000, validation_alias="ESTEIRA_PORTA")

    @property
    def modelos_extrator(self) -> list[str]:
        """Modelo principal seguido das reservas, sem repetir: no plano gratuito a cota é por modelo."""
        reservas = [m.strip() for m in self.modelos_reserva.split(",") if m.strip()]
        return list(dict.fromkeys([self.modelo_extrator, *reservas]))

    @property
    def caminho_banco(self) -> Path:
        return self.db_path if self.db_path.is_absolute() else RAIZ / self.db_path

    def exportar_credenciais_gemini(self) -> None:
        """O ADK e o google-genai leem a chave de os.environ, e não do .env."""
        if self.chave_google is None or not self.chave_google.get_secret_value():
            raise ConfiguracaoInvalida("GOOGLE_API_KEY não definida no ambiente nem no .env")
        os.environ["GOOGLE_API_KEY"] = self.chave_google.get_secret_value()
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = self.usar_vertex


@lru_cache(maxsize=1)
def obter_configuracoes() -> Configuracoes:
    return Configuracoes()
