from google.adk.workflow import START, BaseNode, JoinNode, RetryConfig, Workflow, node

from esteira.diretorio.cliente_mcp import ErroDiretorio
from esteira.sistemas.cliente import FalhaTransitoria
from esteira.workflow import nos

NOME_WORKFLOW = "esteira_de_acessos"

REPETICAO_SISTEMAS = RetryConfig(
    max_attempts=12,
    initial_delay=0.5,
    max_delay=4.0,
    backoff_factor=2.0,
    jitter=0.2,
    exceptions=[FalhaTransitoria],
)
REPETICAO_DIRETORIO = RetryConfig(max_attempts=4, initial_delay=1.0, max_delay=4.0, exceptions=[ErroDiretorio])


def construir_workflow(extrator: BaseNode) -> Workflow:
    preparar_entrada = node(nos.preparar_entrada, name="preparar_entrada", retry_config=REPETICAO_DIRETORIO)
    validar = node(nos.validar, name="validar", retry_config=REPETICAO_DIRETORIO)
    perguntar_rh = node(nos.perguntar_rh, name="perguntar_rh")

    planejar = node(nos.planejar, name="planejar")
    concessoes = tuple(
        node(nos.criar_no_concessao(s), name=f"conceder_{s}", retry_config=REPETICAO_SISTEMAS) for s in nos.SISTEMAS
    )
    solicitar_aprovacao = node(nos.solicitar_aprovacao, name="solicitar_aprovacao")
    conceder_sensiveis = node(nos.conceder_sensiveis, name="conceder_sensiveis", retry_config=REPETICAO_SISTEMAS)
    juntar_concessoes = JoinNode(name="juntar_concessoes")
    juntar_admissao = JoinNode(name="juntar_admissao")
    concluir_admissao = node(nos.concluir, name="concluir_admissao")

    revogacoes = tuple(
        node(nos.criar_no_revogacao(s), name=f"revogar_{s}", retry_config=REPETICAO_SISTEMAS) for s in nos.SISTEMAS
    )
    juntar_revogacoes = JoinNode(name="juntar_revogacoes")
    concluir_desligamento = node(nos.concluir, name="concluir_desligamento")

    return Workflow(
        name=NOME_WORKFLOW,
        edges=[
            (START, preparar_entrada, extrator, validar),
            (
                validar,
                {
                    nos.ROTA_PERGUNTAR: perguntar_rh,
                    nos.ROTA_ADMISSAO: planejar,
                    nos.ROTA_DESLIGAMENTO: revogacoes,
                },
            ),
            (perguntar_rh, preparar_entrada),
            (planejar, (*concessoes, solicitar_aprovacao)),
            (concessoes, juntar_concessoes),
            (solicitar_aprovacao, conceder_sensiveis),
            ((juntar_concessoes, conceder_sensiveis), juntar_admissao, concluir_admissao),
            (revogacoes, juntar_revogacoes, concluir_desligamento),
        ],
    )
