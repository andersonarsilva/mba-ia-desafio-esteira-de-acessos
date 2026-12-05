from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from esteira.api.schemas import ItemTrilha, NovaResposta, NovoPedido, PedidoResposta
from esteira.dependencias import obter_dependencias
from esteira.servico import Esteira, PedidoNaoEncontrado, PendenciaInexistente, RespostaInvalida


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    dependencias = obter_dependencias()
    app.state.esteira = Esteira(dependencias)
    yield
    await dependencias.fechar()


app = FastAPI(title="Esteira de acessos da Nimbus", lifespan=ciclo_de_vida)


def _esteira(request: Request) -> Esteira:
    return request.app.state.esteira


@app.exception_handler(PedidoNaoEncontrado)
async def pedido_nao_encontrado(_: Request, erro: PedidoNaoEncontrado) -> JSONResponse:
    return JSONResponse(status_code=404, content={"erro": f"pedido {erro} não encontrado"})


@app.exception_handler(PendenciaInexistente)
async def pendencia_inexistente(_: Request, erro: PendenciaInexistente) -> JSONResponse:
    return JSONResponse(status_code=409, content={"erro": f"não existe pendência {erro} neste pedido"})


@app.exception_handler(RespostaInvalida)
async def resposta_invalida(_: Request, erro: RespostaInvalida) -> JSONResponse:
    return JSONResponse(status_code=422, content={"erro": str(erro)})


@app.post("/pedidos", status_code=201, response_model=PedidoResposta)
async def abrir_pedido(corpo: NovoPedido, request: Request) -> PedidoResposta:
    return PedidoResposta.de_registro(await _esteira(request).abrir_pedido(corpo.texto))


@app.post("/pedidos/{pedido_id}/respostas", response_model=PedidoResposta)
async def responder(pedido_id: str, corpo: NovaResposta, request: Request) -> PedidoResposta:
    registro = await _esteira(request).responder(pedido_id, corpo.pendencia_id, corpo.resposta)
    return PedidoResposta.de_registro(registro)


@app.get("/pedidos/{pedido_id}", response_model=PedidoResposta)
async def consultar(pedido_id: str, request: Request) -> PedidoResposta:
    return PedidoResposta.de_registro(_esteira(request).consultar(pedido_id))


@app.get("/pedidos/{pedido_id}/trilha", response_model=list[ItemTrilha])
async def trilha(pedido_id: str, request: Request) -> list[ItemTrilha]:
    return [ItemTrilha.de_entrada(e) for e in _esteira(request).trilha(pedido_id)]
