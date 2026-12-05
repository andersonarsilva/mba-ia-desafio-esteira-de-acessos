from google.adk.models import FallbackModel

from esteira.agente.extrator import FERRAMENTAS_DIRETORIO, PedidoExtraido, construir_extrator


def test_extrator_usa_fallback_entre_modelos_e_schema_sem_campo_de_acesso() -> None:
    agente = construir_extrator(["gemini-a", "gemini-b"], "http://diretorio.teste/mcp")

    assert isinstance(agente.model, FallbackModel)
    assert [m.model for m in agente.model.models] == ["gemini-a", "gemini-b"]
    assert agente.output_schema is PedidoExtraido
    assert set(PedidoExtraido.model_fields) == {"tipo", "pessoa", "time", "cargo", "nivel"}
    assert "Nunca invente" in agente.instruction
    assert FERRAMENTAS_DIRETORIO == ["listar_times", "consultar_time", "listar_cargos", "consultar_colaborador"]
