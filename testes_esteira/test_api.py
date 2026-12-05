from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from esteira.api import app as modulo_api
from esteira.persistencia.db import EntradaTrilha, RegistroPedido
from esteira.servico import PedidoNaoEncontrado, PendenciaInexistente, RespostaInvalida

PENDENCIA = {"id": "p1-pergunta-1", "tipo": "dado_faltante", "mensagem": "Qual é o time de Rodrigo Salles?"}


def _registro(**campos: Any) -> RegistroPedido:
    base = {
        "pedido_id": "p1",
        "session_id": "p1",
        "situacao": "aguardando_resposta",
        "pendencia": PENDENCIA,
        "pedido": None,
        "acessos": {"criados": [], "revogados": []},
        "criado_em": "agora",
        "atualizado_em": "agora",
    }
    return RegistroPedido(**(base | campos))


class EsteiraFalsa:
    def __init__(self, _: Any) -> None:
        self.respostas: list[tuple[str, str, dict[str, Any]]] = []

    async def abrir_pedido(self, texto: str) -> RegistroPedido:
        return _registro()

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: dict[str, Any]) -> RegistroPedido:
        if pedido_id != "p1":
            raise PedidoNaoEncontrado(pedido_id)
        if pendencia_id != PENDENCIA["id"]:
            raise PendenciaInexistente(pendencia_id)
        if "texto" not in resposta:
            raise RespostaInvalida("formato inválido")
        self.respostas.append((pedido_id, pendencia_id, resposta))
        return _registro(
            situacao="concluido",
            pendencia=None,
            pedido={"tipo": "admissao", "pessoa": "Rodrigo Salles", "time": "dados"},
            acessos={"criados": [{"sistema": "email", "recurso": "conta"}], "revogados": []},
        )

    def consultar(self, pedido_id: str) -> RegistroPedido:
        if pedido_id != "p1":
            raise PedidoNaoEncontrado(pedido_id)
        return _registro()

    def trilha(self, pedido_id: str) -> list[EntradaTrilha]:
        self.consultar(pedido_id)
        return [EntradaTrilha(seq=1, horario="agora", etapa="pedido_recebido", detalhe={"texto": "x"})]


class DependenciasFalsas:
    async def fechar(self) -> None:
        return None


@pytest.fixture
def cliente(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(modulo_api, "Esteira", EsteiraFalsa)
    monkeypatch.setattr(modulo_api, "obter_dependencias", DependenciasFalsas)
    with TestClient(modulo_api.app) as cliente_teste:
        yield cliente_teste


def test_abrir_pedido_responde_201_com_os_cinco_campos(cliente: TestClient) -> None:
    resposta = cliente.post("/pedidos", json={"texto": "Admissão do Rodrigo Salles"})

    assert resposta.status_code == 201
    assert set(resposta.json()) == {"pedido_id", "situacao", "pendencia", "pedido", "acessos"}
    assert resposta.json()["pendencia"]["tipo"] == "dado_faltante"


def test_abrir_pedido_sem_texto_responde_422(cliente: TestClient) -> None:
    assert cliente.post("/pedidos", json={"texto": ""}).status_code == 422


def test_responder_pendencia_atual_responde_200(cliente: TestClient) -> None:
    resposta = cliente.post(
        "/pedidos/p1/respostas", json={"pendencia_id": PENDENCIA["id"], "resposta": {"texto": "Dados"}}
    )

    assert resposta.status_code == 200
    assert resposta.json()["situacao"] == "concluido"
    assert resposta.json()["pendencia"] is None


@pytest.mark.parametrize(
    ("caminho", "corpo", "status"),
    [
        ("/pedidos/p1/respostas", {"pendencia_id": "outra", "resposta": {"texto": "Dados"}}, 409),
        ("/pedidos/nao-existe/respostas", {"pendencia_id": PENDENCIA["id"], "resposta": {"texto": "x"}}, 404),
        ("/pedidos/p1/respostas", {"pendencia_id": PENDENCIA["id"], "resposta": {"aprovado": True}}, 422),
    ],
)
def test_responder_com_erro(cliente: TestClient, caminho: str, corpo: dict[str, Any], status: int) -> None:
    assert cliente.post(caminho, json=corpo).status_code == status


def test_consultar_pedido_e_trilha(cliente: TestClient) -> None:
    assert cliente.get("/pedidos/p1").status_code == 200
    trilha = cliente.get("/pedidos/p1/trilha")
    assert trilha.status_code == 200
    assert trilha.json() == [{"horario": "agora", "etapa": "pedido_recebido", "detalhe": {"texto": "x"}}]


@pytest.mark.parametrize("caminho", ["/pedidos/nao-existe", "/pedidos/nao-existe/trilha"])
def test_pedido_inexistente_responde_404(cliente: TestClient, caminho: str) -> None:
    assert cliente.get(caminho).status_code == 404
