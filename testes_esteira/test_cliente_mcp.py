import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from esteira.diretorio import cliente_mcp
from esteira.diretorio.cliente_mcp import ClienteDiretorio, ErroDiretorio

URL = "http://diretorio.teste/mcp"


class _Espera:
    def __init__(self, segundos: float) -> None:
        self.segundos = segundos


class SessaoFalsa:
    def __init__(self, resposta: Any) -> None:
        self._resposta = resposta
        self.chamadas: list[tuple[str, dict[str, str]]] = []
        self.urls_usadas: list[str] = []

    async def __aenter__(self) -> "SessaoFalsa":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def initialize(self) -> None:
        return None

    async def call_tool(self, nome: str, argumentos: dict[str, str]) -> Any:
        self.chamadas.append((nome, argumentos))
        if isinstance(self._resposta, BaseException):
            raise self._resposta
        if isinstance(self._resposta, _Espera):
            await asyncio.sleep(self._resposta.segundos)
            return None
        return self._resposta


def _resultado(conteudo: dict[str, Any] | None, erro: bool = False) -> SimpleNamespace:
    return SimpleNamespace(isError=erro, structuredContent=conteudo)


def _montar(monkeypatch: pytest.MonkeyPatch, resposta: Any) -> SessaoFalsa:
    sessao = SessaoFalsa(resposta)

    @asynccontextmanager
    async def transporte_falso(url: str, timeout: float):
        sessao.urls_usadas.append(url)
        yield (None, None, None)

    monkeypatch.setattr(cliente_mcp, "streamablehttp_client", transporte_falso)
    monkeypatch.setattr(cliente_mcp, "ClientSession", lambda _leitura, _escrita: sessao)
    return sessao


def test_consultar_time_chama_a_ferramenta_e_devolve_o_conteudo(monkeypatch: pytest.MonkeyPatch) -> None:
    conteudo = {"encontrado": True, "id": "dados", "nome": "Dados", "gestor": {"nome": "Sofia"}}
    sessao = _montar(monkeypatch, _resultado(conteudo))

    dados = asyncio.run(ClienteDiretorio(URL).consultar_time("Dados"))

    assert dados == conteudo
    assert sessao.chamadas == [("consultar_time", {"nome_ou_id": "Dados"})]
    assert sessao.urls_usadas == [URL]


def test_listar_cargos_e_listar_times_usam_argumentos_vazios(monkeypatch: pytest.MonkeyPatch) -> None:
    sessao = _montar(monkeypatch, _resultado({"cargos": [], "niveis": []}))
    asyncio.run(ClienteDiretorio(URL).listar_cargos())

    sessao_times = _montar(monkeypatch, _resultado({"times": []}))
    asyncio.run(ClienteDiretorio(URL).listar_times())

    assert sessao.chamadas == [("listar_cargos", {})]
    assert sessao_times.chamadas == [("listar_times", {})]


def test_consultar_colaborador_envia_nome_ou_email(monkeypatch: pytest.MonkeyPatch) -> None:
    sessao = _montar(monkeypatch, _resultado({"encontrado": False}))

    asyncio.run(ClienteDiretorio(URL).consultar_colaborador("rodrigo.salles@nimbus.dev"))

    assert sessao.chamadas == [("consultar_colaborador", {"nome_ou_email": "rodrigo.salles@nimbus.dev"})]


def test_resposta_com_erro_do_servidor_vira_erro_de_diretorio(monkeypatch: pytest.MonkeyPatch) -> None:
    _montar(monkeypatch, _resultado({"erro": "x"}, erro=True))

    with pytest.raises(ErroDiretorio):
        asyncio.run(ClienteDiretorio(URL).listar_times())


def test_resposta_sem_conteudo_estruturado_vira_erro_de_diretorio(monkeypatch: pytest.MonkeyPatch) -> None:
    _montar(monkeypatch, _resultado(None))

    with pytest.raises(ErroDiretorio):
        asyncio.run(ClienteDiretorio(URL).listar_times())


def test_falha_de_conexao_vira_erro_de_diretorio_com_causa(monkeypatch: pytest.MonkeyPatch) -> None:
    _montar(monkeypatch, ConnectionError("servidor fora do ar"))

    with pytest.raises(ErroDiretorio) as excinfo:
        asyncio.run(ClienteDiretorio(URL).listar_times())

    assert isinstance(excinfo.value.__cause__, ConnectionError)


def test_estouro_de_tempo_vira_erro_de_diretorio(monkeypatch: pytest.MonkeyPatch) -> None:
    _montar(monkeypatch, _Espera(segundos=1.0))

    with pytest.raises(ErroDiretorio, match="tempo esgotado"):
        asyncio.run(ClienteDiretorio(URL, timeout_segundos=0.05).listar_times())
