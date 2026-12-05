from pathlib import Path

import pytest

from esteira.persistencia.db import (
    RegistroPedido,
    abrir_banco,
    adicionar_trilha,
    agora_iso,
    criar_schema,
    listar_trilha,
    obter_operacao,
    obter_pedido,
    registrar_operacao,
    salvar_pedido,
)


@pytest.fixture
def banco(tmp_path: Path):
    conexao = abrir_banco(tmp_path / "pasta_nova" / "esteira.db")
    yield conexao
    conexao.close()


def _pedido(pedido_id: str, situacao: str = "aguardando_resposta") -> RegistroPedido:
    momento = agora_iso()
    return RegistroPedido(
        pedido_id=pedido_id,
        session_id=f"sessao-{pedido_id}",
        situacao=situacao,
        pendencia={"id": "p1", "tipo": "dado_faltante", "mensagem": "Qual é o time?"},
        pedido=None,
        acessos={"criados": [], "revogados": []},
        criado_em=momento,
        atualizado_em=momento,
    )


def test_abrir_banco_cria_a_pasta_do_arquivo(tmp_path: Path) -> None:
    caminho = tmp_path / "um" / "dois" / "esteira.db"

    conexao = abrir_banco(caminho)
    conexao.close()

    assert caminho.exists()


def test_criar_schema_e_idempotente(banco) -> None:
    criar_schema(banco)
    criar_schema(banco)

    tabelas = {linha["name"] for linha in banco.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"pedidos", "trilha", "operacoes"} <= tabelas


def test_salva_e_le_pedido(banco) -> None:
    registro = _pedido("pedido-1")

    salvar_pedido(banco, registro)

    assert obter_pedido(banco, "pedido-1") == registro


def test_pedido_inexistente_devolve_none(banco) -> None:
    assert obter_pedido(banco, "nao-existe") is None


def test_salvar_pedido_atualiza_situacao_e_pendencia(banco) -> None:
    salvar_pedido(banco, _pedido("pedido-1"))
    concluido = _pedido("pedido-1", situacao="concluido").model_copy(update={"pendencia": None})

    salvar_pedido(banco, concluido)

    lido = obter_pedido(banco, "pedido-1")
    assert lido is not None
    assert lido.situacao == "concluido"
    assert lido.pendencia is None


def test_trilha_fica_em_ordem_de_insercao(banco) -> None:
    salvar_pedido(banco, _pedido("pedido-1"))

    adicionar_trilha(banco, "pedido-1", "pedido_recebido", {"texto": "Admissão"})
    adicionar_trilha(banco, "pedido-1", "pergunta_rh", {"mensagem": "Qual é o time?"})

    entradas = listar_trilha(banco, "pedido-1")
    assert [entrada.seq for entrada in entradas] == [1, 2]
    assert [entrada.etapa for entrada in entradas] == ["pedido_recebido", "pergunta_rh"]
    assert entradas[0].detalhe == {"texto": "Admissão"}


def test_trilha_e_separada_por_pedido(banco) -> None:
    salvar_pedido(banco, _pedido("pedido-1"))
    salvar_pedido(banco, _pedido("pedido-2"))

    adicionar_trilha(banco, "pedido-1", "a", {})
    adicionar_trilha(banco, "pedido-2", "b", {})

    assert [entrada.seq for entrada in listar_trilha(banco, "pedido-2")] == [1]


def test_registra_e_consulta_operacao(banco) -> None:
    salvar_pedido(banco, _pedido("pedido-1"))

    registrar_operacao(banco, "pedido-1", "email", "conta", "criar", "pendente", {"tentativa": 1})
    operacao = obter_operacao(banco, "pedido-1", "email", "conta", "criar")

    assert operacao is not None
    assert operacao.status == "pendente"
    assert operacao.detalhe == {"tentativa": 1}


def test_registrar_operacao_repetida_atualiza_a_mesma_linha(banco) -> None:
    salvar_pedido(banco, _pedido("pedido-1"))

    registrar_operacao(banco, "pedido-1", "chat", "geral", "adicionar", "pendente", {})
    registrar_operacao(banco, "pedido-1", "chat", "geral", "adicionar", "concluida", {"efeito": "criado"})

    operacao = obter_operacao(banco, "pedido-1", "chat", "geral", "adicionar")
    total = banco.execute("SELECT COUNT(*) FROM operacoes").fetchone()[0]
    assert operacao is not None
    assert operacao.status == "concluida"
    assert total == 1


def test_operacao_inexistente_devolve_none(banco) -> None:
    assert obter_operacao(banco, "pedido-1", "email", "conta", "criar") is None
