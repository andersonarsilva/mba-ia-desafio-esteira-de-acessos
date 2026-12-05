from pathlib import Path

from esteira.persistencia import db
from esteira.persistencia.repositorio import RepositorioPedido
from esteira.sistemas.execucao import ACAO_CONCEDER, ACAO_REVOGAR


def _repositorio(tmp_path: Path) -> RepositorioPedido:
    conexao = db.abrir_banco(tmp_path / "esteira.db")
    db.salvar_pedido(
        conexao,
        db.RegistroPedido(
            pedido_id="p1",
            session_id="p1",
            situacao="aguardando_resposta",
            pendencia=None,
            pedido=None,
            acessos={"criados": [], "revogados": []},
            criado_em="t0",
            atualizado_em="t0",
        ),
    )
    return RepositorioPedido(conexao, "p1")


def test_ledger_marca_operacao_e_registra_na_trilha(tmp_path: Path) -> None:
    repositorio = _repositorio(tmp_path)

    assert not repositorio.ja_concluida("chat", "geral", ACAO_CONCEDER)
    repositorio.marcar_concluida("chat", "geral", ACAO_CONCEDER, "criado")

    assert repositorio.ja_concluida("chat", "geral", ACAO_CONCEDER)
    assert [e.etapa for e in db.listar_trilha(repositorio._conexao, "p1")] == ["acesso_concedido"]


def test_acessos_separa_criados_e_revogados_sem_id_interno(tmp_path: Path) -> None:
    repositorio = _repositorio(tmp_path)
    repositorio.marcar_concluida("email", "conta", ACAO_CONCEDER, "criado")
    repositorio.marcar_concluida("nuvem", "deploy-producao#atr-7", ACAO_REVOGAR, "removido")

    assert repositorio.acessos() == {
        "criados": [{"sistema": "email", "recurso": "conta"}],
        "revogados": [{"sistema": "nuvem", "recurso": "deploy-producao"}],
    }


def test_atualizar_preserva_os_demais_campos(tmp_path: Path) -> None:
    repositorio = _repositorio(tmp_path)

    atualizado = repositorio.atualizar(situacao="concluido")

    assert atualizado.situacao == "concluido"
    assert atualizado.session_id == "p1"
    assert repositorio.obter().situacao == "concluido"
