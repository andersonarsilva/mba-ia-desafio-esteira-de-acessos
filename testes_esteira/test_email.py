import pytest

from esteira.dominio.email import gerar_email


@pytest.mark.parametrize(
    ("nome", "email_esperado"),
    [
        ("Rodrigo Salles", "rodrigo.salles@nimbus.dev"),
        ("Beatriz Nunes", "beatriz.nunes@nimbus.dev"),
        ("João da Silva Araújo", "joao.araujo@nimbus.dev"),
        ("  Mônica   Gonçalves  ", "monica.goncalves@nimbus.dev"),
        ("Ana Conceição", "ana.conceicao@nimbus.dev"),
        ("MARCOS VIEIRA", "marcos.vieira@nimbus.dev"),
    ],
)
def test_gera_email_a_partir_do_primeiro_e_ultimo_nome(nome: str, email_esperado: str) -> None:
    assert gerar_email(nome) == email_esperado


def test_rejeita_nome_com_um_so_token() -> None:
    with pytest.raises(ValueError):
        gerar_email("Rodrigo")


def test_rejeita_nome_vazio() -> None:
    with pytest.raises(ValueError):
        gerar_email("   ")
