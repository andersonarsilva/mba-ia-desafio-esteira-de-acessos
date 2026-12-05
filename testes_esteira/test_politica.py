import pytest

from esteira.dominio.modelos import Acesso
from esteira.dominio.politica import calcular_plano, carregar_politica, universo_de_revogacao

BASE_TODOS = {"email:conta", "chat:geral", "chat:avisos", "nuvem:leitura-basica"}

EXTRA_NORMAL_POR_TIME = {
    "pagamentos": {"github:pagamentos", "chat:pagamentos", "nuvem:pagamentos-leitura"},
    "risco": {"github:risco", "chat:risco", "nuvem:risco-leitura"},
    "plataforma": {"github:plataforma", "chat:plataforma", "nuvem:infra-leitura"},
    "dados": {"github:dados", "chat:dados", "nuvem:dados-leitura"},
}

EXTRA_NORMAL_POR_NIVEL = {
    "junior": set(),
    "pleno": {"nuvem:deploy-homolog"},
    "senior": {"nuvem:deploy-homolog"},
}

SENSIVEL_POR_TIME = {
    "plataforma": {"github:infraestrutura"},
}

SENSIVEL_POR_NIVEL = {
    "senior": {"nuvem:deploy-producao"},
}

COMBINACOES = [(time, nivel) for time in EXTRA_NORMAL_POR_TIME for nivel in EXTRA_NORMAL_POR_NIVEL]


def _chaves(plano_lista: list[Acesso]) -> list[str]:
    return [f"{acesso.sistema}:{acesso.recurso}" for acesso in plano_lista]


@pytest.fixture(scope="module")
def politica():
    return carregar_politica()


@pytest.mark.parametrize(("time", "nivel"), COMBINACOES)
def test_plano_bate_com_a_politica_para_cada_time_e_nivel(politica, time: str, nivel: str) -> None:
    plano = calcular_plano(politica, time, nivel)

    esperados_normais = BASE_TODOS | EXTRA_NORMAL_POR_TIME[time] | EXTRA_NORMAL_POR_NIVEL[nivel]
    esperados_sensiveis = SENSIVEL_POR_TIME.get(time, set()) | SENSIVEL_POR_NIVEL.get(nivel, set())

    assert set(_chaves(plano.normais)) == esperados_normais - esperados_sensiveis
    assert set(_chaves(plano.sensiveis)) == esperados_sensiveis


@pytest.mark.parametrize(("time", "nivel"), COMBINACOES)
def test_plano_nao_repete_acessos(politica, time: str, nivel: str) -> None:
    plano = calcular_plano(politica, time, nivel)
    todos = _chaves(plano.normais) + _chaves(plano.sensiveis)

    assert len(todos) == len(set(todos))


def test_plataforma_senior_tem_github_infraestrutura_e_deploy_producao_como_sensiveis(politica) -> None:
    plano = calcular_plano(politica, "plataforma", "senior")

    assert _chaves(plano.sensiveis) == ["github:infraestrutura", "nuvem:deploy-producao"]


def test_deploy_homolog_aparece_uma_vez_no_senior(politica) -> None:
    plano = calcular_plano(politica, "dados", "senior")

    assert _chaves(plano.normais).count("nuvem:deploy-homolog") == 1


def test_time_e_nivel_desconhecidos_geram_so_a_base_comum(politica) -> None:
    plano = calcular_plano(politica, "juridico", "estagiario")

    assert set(_chaves(plano.normais)) == BASE_TODOS
    assert plano.sensiveis == []


def test_universo_de_revogacao_cobre_times_e_canais_de_todos_os_blocos(politica) -> None:
    universo = universo_de_revogacao(politica)

    assert set(universo.times_github) == {"pagamentos", "risco", "plataforma", "infraestrutura", "dados"}
    assert set(universo.canais) == {"geral", "avisos", "pagamentos", "risco", "plataforma", "dados"}
    assert len(universo.times_github) == len(set(universo.times_github))
    assert len(universo.canais) == len(set(universo.canais))
