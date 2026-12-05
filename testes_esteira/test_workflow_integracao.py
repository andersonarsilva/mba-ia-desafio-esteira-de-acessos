"""Executa o workflow real no Runner do ADK, com sessões em SQLite, trocando apenas o modelo, o
diretório e os sistemas da Nimbus por dublês."""

import asyncio
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from google.adk.agents.context import Context
from google.adk.workflow import node

from esteira.config import Configuracoes
from esteira.dependencias import Dependencias, definir_dependencias
from esteira.servico import Esteira, PendenciaInexistente, RespostaInvalida
from testes_esteira.sistemas_falsos import SistemasFalsos
from testes_esteira.test_validacao import DiretorioFalso


async def extrator_falso(ctx: Context, node_input: str) -> dict[str, Any]:
    """Imita o agente: lê a conversa e devolve o pedido extraído, sem chutar o que não está escrito."""
    texto = node_input.lower()
    tipo = "desligamento" if "desligamento" in texto else "admissao"
    pessoa = re.search(r"(?:da|do) ([A-Z]\w+ [A-Z]\w+)", node_input)
    time = next((t for t in ("plataforma", "dados", "pagamentos") if f"time de {t}" in texto), None)
    if time is None and "jurídico" in texto:
        time = "Jurídico"
    return {
        "tipo": tipo,
        "pessoa": pessoa.group(1) if pessoa else None,
        "time": time,
        "cargo": "engenheiro-de-software" if "engenheir" in texto else None,
        "nivel": "senior" if "sênior" in texto else ("pleno" if "plen" in texto else None),
    }


@pytest.fixture
def ambiente(tmp_path: Path) -> Iterator[tuple[SistemasFalsos, Path]]:
    sistemas = SistemasFalsos()
    yield sistemas, tmp_path
    definir_dependencias(None)


def _esteira(sistemas: SistemasFalsos, pasta: Path) -> Esteira:
    configuracoes = Configuracoes(_env_file=None, ESTEIRA_DB_PATH=str(pasta / "esteira.db"))
    dependencias = Dependencias(configuracoes)
    dependencias.http = httpx.AsyncClient(transport=httpx.MockTransport(sistemas.tratar))
    dependencias.diretorio = DiretorioFalso()
    definir_dependencias(dependencias)
    return Esteira(dependencias, extrator=node(extrator_falso, name="extrator"))


def _etapas(esteira: Esteira, pedido_id: str) -> list[str]:
    return [e.etapa for e in esteira.trilha(pedido_id)]


def test_admissao_com_aprovacao_sobrevive_ao_reinicio(ambiente: tuple[SistemasFalsos, Path]) -> None:
    sistemas, pasta = ambiente
    email = "beatriz.nunes@nimbus.dev"

    async def abrir() -> Any:
        return await _esteira(sistemas, pasta).abrir_pedido(
            "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma"
        )

    aberto = asyncio.run(abrir())

    assert aberto.situacao == "aguardando_resposta"
    assert aberto.pendencia is not None and aberto.pendencia["tipo"] == "aprovacao"
    assert aberto.pendencia["gestor"]["nome"] == "Sofia Arantes"
    assert email in sistemas.times["plataforma"]
    assert email not in sistemas.times.get("infraestrutura", set())

    async def aprovar_em_processo_novo() -> Any:
        esteira = _esteira(sistemas, pasta)
        concluido = await esteira.responder(aberto.pedido_id, aberto.pendencia["id"], {"aprovado": True})
        with pytest.raises(PendenciaInexistente):
            await esteira.responder(aberto.pedido_id, aberto.pendencia["id"], {"aprovado": True})
        return esteira, concluido

    esteira, concluido = asyncio.run(aprovar_em_processo_novo())

    assert concluido.situacao == "concluido"
    assert email in sistemas.times["infraestrutura"]
    assert sorted(a["papel"] for a in sistemas.papeis) == sorted(
        ["leitura-basica", "infra-leitura", "deploy-homolog", "deploy-producao"]
    )
    assert sistemas.duplicados == 0
    etapas = _etapas(esteira, aberto.pedido_id)
    for etapa in ("pedido_estruturado", "plano_de_acessos", "aprovacao_solicitada", "decisao_gestor", "chamada_sistema"):
        assert etapa in etapas
    assert "pedido_concluido" in etapas


def test_recusa_conclui_sem_os_sensiveis(ambiente: tuple[SistemasFalsos, Path]) -> None:
    sistemas, pasta = ambiente

    async def fluxo() -> Any:
        esteira = _esteira(sistemas, pasta)
        aberto = await esteira.abrir_pedido("Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma")
        with pytest.raises(RespostaInvalida):
            await esteira.responder(aberto.pedido_id, aberto.pendencia["id"], {"texto": "sim"})
        return await esteira.responder(aberto.pedido_id, aberto.pendencia["id"], {"aprovado": False})

    concluido = asyncio.run(fluxo())

    assert concluido.situacao == "concluido"
    assert "infraestrutura" not in {a["recurso"] for a in concluido.acessos["criados"]}
    assert "deploy-producao" not in {a["papel"] for a in sistemas.papeis}


def test_time_ausente_e_inexistente_perguntam_ao_rh_antes_de_criar(ambiente: tuple[SistemasFalsos, Path]) -> None:
    sistemas, pasta = ambiente

    async def fluxo() -> tuple[Esteira, list[Any]]:
        esteira = _esteira(sistemas, pasta)
        aberto = await esteira.abrir_pedido("Admissão do Rodrigo Salles como engenheiro de software pleno")
        juridico = await esteira.responder(aberto.pedido_id, aberto.pendencia["id"], {"texto": "É do time Jurídico"})
        criados_antes = sorted(sistemas.contas)
        dados = await esteira.responder(aberto.pedido_id, juridico.pendencia["id"], {"texto": "É do time de Dados"})
        return esteira, [aberto, juridico, criados_antes, dados]

    esteira, (aberto, juridico, criados_antes, dados) = asyncio.run(fluxo())

    assert aberto.pendencia["tipo"] == "dado_faltante"
    assert juridico.situacao == "aguardando_resposta"
    assert "Jurídico" in juridico.pendencia["mensagem"]
    assert criados_antes == []
    assert dados.situacao == "concluido"
    assert dados.pedido == {
        "tipo": "admissao",
        "pessoa": "Rodrigo Salles",
        "time": "dados",
        "cargo": "engenheiro-de-software",
        "nivel": "pleno",
    }
    assert _etapas(esteira, aberto.pedido_id).count("resposta_rh") == 2


def test_desligamento_com_sistema_instavel_nao_deixa_sobra(ambiente: tuple[SistemasFalsos, Path]) -> None:
    sistemas, pasta = ambiente
    email, outra = "marcos.vieira@nimbus.dev", "priscila.alencar@nimbus.dev"
    sistemas.contas = {email, outra}
    sistemas.times = {"pagamentos": {email}, "dados": {outra}}
    sistemas.canais = {"geral": [{"email": email}, {"email": outra}], "pagamentos": [{"email": email}]}
    sistemas.papeis = [
        {"id": "atr-1", "email": email, "papel": "deploy-producao"},
        {"id": "atr-2", "email": outra, "papel": "dados-leitura"},
    ]
    sistemas.falhar("email", "indisponivel", "indisponivel")

    concluido = asyncio.run(_esteira(sistemas, pasta).abrir_pedido("Desligamento do Marcos Vieira, último dia 30/04."))

    assert concluido.situacao == "concluido"
    assert concluido.pedido == {"tipo": "desligamento", "pessoa": "Marcos Vieira"}
    assert sistemas.contas == {outra}
    assert sistemas.times == {"pagamentos": set(), "dados": {outra}} | {
        t: set() for t in sistemas.times if t not in ("pagamentos", "dados")
    }
    assert sistemas.canais["geral"] == [{"email": outra}]
    assert sistemas.papeis == [{"id": "atr-2", "email": outra, "papel": "dados-leitura"}]
    assert {"sistema": "nuvem", "recurso": "deploy-producao"} in concluido.acessos["revogados"]


def test_falha_definitiva_marca_o_pedido_como_falhou(ambiente: tuple[SistemasFalsos, Path]) -> None:
    _, pasta = ambiente
    quebrado = SistemasFalsos()
    quebrado.tratar = lambda _: httpx.Response(400)  # type: ignore[method-assign]

    resultado = asyncio.run(
        _esteira(quebrado, pasta).abrir_pedido("Admissão do Rodrigo Salles, engenheiro de software pleno no time de Dados")
    )

    assert resultado.situacao == "falhou"
    assert resultado.pendencia is None
