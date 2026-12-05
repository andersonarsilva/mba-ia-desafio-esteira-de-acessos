import asyncio
from typing import Any

import pytest

from esteira.agente.extrator import PedidoExtraido
from esteira.workflow.validacao import PedidoValidado, Pergunta, citado_no_texto, validar_pedido

TIMES = [
    {"id": "pagamentos", "nome": "Pagamentos", "gestor": {"id": "g1", "nome": "Helena Braga", "email": "helena.braga@nimbus.dev"}},
    {"id": "plataforma", "nome": "Plataforma", "gestor": {"id": "g3", "nome": "Sofia Arantes", "email": "sofia.arantes@nimbus.dev"}},
    {"id": "dados", "nome": "Dados", "gestor": {"id": "g4", "nome": "Caio Ferraz", "email": "caio.ferraz@nimbus.dev"}},
]
CARGOS = [
    {"id": "engenheiro-de-software", "nome": "Engenheiro de software"},
    {"id": "analista-de-produto", "nome": "Analista de produto"},
]
COLABORADORES = [
    {"nome": "Marcos Vieira", "email": "marcos.vieira@nimbus.dev", "situacao": "ativo"},
    {"nome": "Ana Antiga", "email": "ana.antiga@nimbus.dev", "situacao": "desligado"},
]


class DiretorioFalso:
    def __init__(self) -> None:
        self.consultas: list[str] = []

    async def listar_times(self) -> dict[str, Any]:
        self.consultas.append("listar_times")
        return {"times": TIMES}

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any]:
        self.consultas.append("consultar_time")
        for time in TIMES:
            if nome_ou_id.lower() in (time["id"], time["nome"].lower()):
                return {"encontrado": True, **time}
        return {"encontrado": False}

    async def listar_cargos(self) -> dict[str, Any]:
        self.consultas.append("listar_cargos")
        return {"cargos": CARGOS, "niveis": ["junior", "pleno", "senior"]}

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any]:
        self.consultas.append("consultar_colaborador")
        for colaborador in COLABORADORES:
            if nome_ou_email in (colaborador["nome"], colaborador["email"]):
                return {"encontrado": True, **colaborador}
        return {"encontrado": False}


def _validar(extraido: PedidoExtraido | None, texto: str) -> PedidoValidado | Pergunta:
    return asyncio.run(validar_pedido(extraido, texto, DiretorioFalso()))


@pytest.mark.parametrize(
    ("oficial", "texto", "esperado"),
    [
        ("Engenheiro de software", "engenheira de software plena", True),
        ("pleno", "engenheira de software plena", True),
        ("senior", "engenheiro de software sênior", True),
        ("Dados", "É do time de Dados", True),
        ("Dados", "É do time Jurídico", False),
        ("Analista de produto", "engenheiro de software", False),
        ("", "qualquer coisa", False),
    ],
)
def test_citado_no_texto(oficial: str, texto: str, esperado: bool) -> None:
    assert citado_no_texto(oficial, texto) is esperado


def test_admissao_completa_vira_pedido_validado_com_gestor_e_email() -> None:
    texto = "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma"
    extraido = PedidoExtraido(
        tipo="admissao", pessoa="Beatriz Nunes", time="plataforma", cargo="engenheiro-de-software", nivel="senior"
    )

    resultado = _validar(extraido, texto)

    assert isinstance(resultado, PedidoValidado)
    assert resultado.pedido.time == "plataforma"
    assert resultado.email == "beatriz.nunes@nimbus.dev"
    assert resultado.gestor is not None and resultado.gestor.nome == "Sofia Arantes"


def test_time_ausente_gera_pergunta() -> None:
    extraido = PedidoExtraido(tipo="admissao", pessoa="Rodrigo Salles", cargo="analista-de-produto", nivel="pleno")

    resultado = _validar(extraido, "Admissão do Rodrigo Salles como analista de produto pleno")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == "time_ausente"
    assert "Rodrigo Salles" in resultado.mensagem


def test_time_inexistente_gera_pergunta_com_times_validos() -> None:
    extraido = PedidoExtraido(
        tipo="admissao", pessoa="Rodrigo Salles", time="Jurídico", cargo="analista-de-produto", nivel="pleno"
    )

    resultado = _validar(extraido, "analista de produto pleno. É do time Jurídico")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == "time_inexistente"
    assert "Dados" in resultado.mensagem


def test_modelo_que_troca_time_inexistente_por_existente_e_barrado() -> None:
    extraido = PedidoExtraido(
        tipo="admissao", pessoa="Rodrigo Salles", time="dados", cargo="analista-de-produto", nivel="pleno"
    )

    resultado = _validar(extraido, "Rodrigo Salles, analista de produto pleno. É do time Jurídico")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == "time_inexistente"


@pytest.mark.parametrize(
    ("cargo", "nivel", "motivo"),
    [
        (None, "pleno", "cargo_ausente"),
        ("astronauta", "pleno", "cargo_inexistente"),
        ("analista-de-produto", None, "nivel_ausente"),
        ("analista-de-produto", "estagiario", "nivel_inexistente"),
    ],
)
def test_cargo_e_nivel_invalidos_geram_pergunta(cargo: str | None, nivel: str | None, motivo: str) -> None:
    extraido = PedidoExtraido(tipo="admissao", pessoa="Rodrigo Salles", time="dados", cargo=cargo, nivel=nivel)

    resultado = _validar(extraido, "Rodrigo Salles, analista de produto pleno no time de Dados")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == motivo


def test_sem_extracao_pergunta_o_tipo() -> None:
    resultado = _validar(None, "bom dia")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == "tipo_ausente"


def test_nome_incompleto_pergunta_o_nome() -> None:
    resultado = _validar(PedidoExtraido(tipo="admissao", pessoa="Rodrigo"), "Admissão do Rodrigo")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == "pessoa_ausente"


def test_desligamento_usa_nome_e_email_do_diretorio() -> None:
    resultado = _validar(PedidoExtraido(tipo="desligamento", pessoa="Marcos Vieira"), "Desligamento do Marcos Vieira")

    assert isinstance(resultado, PedidoValidado)
    assert resultado.email == "marcos.vieira@nimbus.dev"
    assert resultado.pedido.model_dump(exclude_none=True) == {"tipo": "desligamento", "pessoa": "Marcos Vieira"}


@pytest.mark.parametrize("pessoa", ["Fulano Inexistente", "Ana Antiga"])
def test_desligamento_de_quem_nao_esta_ativo_gera_pergunta(pessoa: str) -> None:
    resultado = _validar(PedidoExtraido(tipo="desligamento", pessoa=pessoa), f"Desligamento de {pessoa}")

    assert isinstance(resultado, Pergunta)
    assert resultado.motivo == "colaborador_nao_encontrado"
