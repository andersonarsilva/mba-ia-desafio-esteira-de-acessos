from pathlib import Path

from esteira.config import RAIZ, Configuracoes


def test_valores_padrao_quando_o_ambiente_esta_vazio(monkeypatch) -> None:
    monkeypatch.delenv("ESTEIRA_MODELOS_RESERVA", raising=False)
    for nome in (
        "GOOGLE_API_KEY",
        "ESTEIRA_MODELO_EXTRATOR",
        "NIMBUS_SISTEMAS_URL",
        "NIMBUS_DIRETORIO_MCP_URL",
        "ESTEIRA_DB_PATH",
    ):
        monkeypatch.delenv(nome, raising=False)

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.chave_google is None
    assert configuracoes.modelo_extrator == "gemini-3.5-flash"
    assert configuracoes.sistemas_url == "http://localhost:8100"
    assert configuracoes.diretorio_mcp_url == "http://localhost:8765/mcp"
    assert configuracoes.caminho_banco == RAIZ / "var" / "esteira.db"


def test_le_variaveis_do_ambiente(monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "chave-de-teste")
    monkeypatch.setenv("ESTEIRA_MODELO_EXTRATOR", "gemini-x")
    monkeypatch.setenv("NIMBUS_SISTEMAS_URL", "http://sistemas.teste")
    monkeypatch.setenv("NIMBUS_DIRETORIO_MCP_URL", "http://diretorio.teste/mcp")
    monkeypatch.setenv("ESTEIRA_DB_PATH", "/tmp/esteira-teste.db")

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.chave_google is not None
    assert configuracoes.chave_google.get_secret_value() == "chave-de-teste"
    assert configuracoes.modelo_extrator == "gemini-x"
    assert configuracoes.sistemas_url == "http://sistemas.teste"
    assert configuracoes.diretorio_mcp_url == "http://diretorio.teste/mcp"
    assert configuracoes.caminho_banco == Path("/tmp/esteira-teste.db")


def test_chave_nao_aparece_na_representacao(monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "segredo-que-nao-pode-vazar")

    configuracoes = Configuracoes(_env_file=None)

    assert "segredo-que-nao-pode-vazar" not in repr(configuracoes)


def test_modelos_do_extrator_poem_o_principal_primeiro_e_sem_repetir(monkeypatch) -> None:
    monkeypatch.setenv("ESTEIRA_MODELO_EXTRATOR", "gemini-a")
    monkeypatch.setenv("ESTEIRA_MODELOS_RESERVA", " gemini-b, gemini-a ,,gemini-c")

    assert Configuracoes(_env_file=None).modelos_extrator == ["gemini-a", "gemini-b", "gemini-c"]


def test_exportar_credenciais_exige_a_chave(monkeypatch) -> None:
    import pytest

    from esteira.config import ConfiguracaoInvalida

    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ConfiguracaoInvalida):
        Configuracoes(_env_file=None).exportar_credenciais_gemini()


def test_exportar_credenciais_publica_a_chave_no_ambiente(monkeypatch) -> None:
    import os

    monkeypatch.setenv("GOOGLE_API_KEY", "chave-de-teste")
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)

    Configuracoes(_env_file=None).exportar_credenciais_gemini()

    assert os.environ["GOOGLE_API_KEY"] == "chave-de-teste"
    assert os.environ["GOOGLE_GENAI_USE_VERTEXAI"] == "FALSE"
