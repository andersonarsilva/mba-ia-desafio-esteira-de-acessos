# Esteira de acessos da Nimbus

API em Python com **Google ADK 2** (`google-adk==2.16.0`). Ela transforma um pedido do RH em texto livre nos acessos exatos que a política prevê, cria cada acesso uma única vez e pede a aprovação do gestor para o que é sensível.

> O modelo lê o pedido, a política decide o acesso e o código garante que ele aconteça uma vez só.

## Arquitetura

```
POST /pedidos ─► Esteira (esteira/servico.py) ─► Runner do ADK ─► App(Workflow + PluginAuditoria)
                     │                                  │
                     │ pedidos, trilha, ledger          │ sessões do ADK
                     ▼                                  ▼
               var/esteira.db                     var/adk-sessoes.db
```

### O grafo do workflow (`esteira/workflow/grafo.py`)

```
START ─► preparar_entrada ─► extrator (LlmAgent + MCP) ─► validar
                ▲                                            │ rota
                │                     ┌──────────────────────┼─────────────────────────┐
                │           "perguntar"│            "admissao"│           "desligamento"│
                └──────── perguntar_rh ◄┘                     ▼                         ▼
                        (RequestInput)                    planejar         revogar_email ┐
                                                              │ fan-out    revogar_github├─► juntar_revogacoes ─► concluir_desligamento
             ┌──────────────┬──────────────┬─────────────┬────┴─────────────┐  revogar_chat │
             ▼              ▼              ▼             ▼                  ▼  revogar_nuvem ┘
      conceder_email conceder_github conceder_chat conceder_nuvem  solicitar_aprovacao (RequestInput)
             └──────────────┴──────┬───────┴─────────────┘                  │
                                   ▼                                        ▼
                           juntar_concessoes                       conceder_sensiveis
                                   └───────────────► juntar_admissao ◄──────┘
                                                           │
                                                           ▼
                                                   concluir_admissao
```

| Nó | Tipo | O que faz e por quê |
|----|------|---------------------|
| `preparar_entrada` | código | Monta a conversa com o RH (pedido original, perguntas e respostas) **a partir da trilha persistida**, e acrescenta o catálogo do diretório (times, cargos e níveis) lido **pelo servidor MCP**. Assim o agente vê as respostas a cada volta do ciclo, inclusive depois de um reinício, e costuma responder numa única chamada ao modelo. |
| `extrator` | `LlmAgent` (Gemini) | Único ponto com modelo. Normaliza a linguagem natural para os ids do diretório usando o catálogo vindo do MCP. Também tem as ferramentas do servidor MCP (`McpToolset` com `listar_times`, `consultar_time`, `listar_cargos` e `consultar_colaborador`) para o que o catálogo não resolver. Devolve um `output_schema` (`PedidoExtraido`) com tipo, pessoa, time, cargo e nível. O schema **não tem campo de acesso**. O modelo é um `FallbackModel` (veja abaixo). Prompt versionado em `esteira/agente/prompts/extrator.md`. |
| `validar` | código | Confere tudo de novo no diretório **pelo MCP** (`esteira/diretorio/cliente_mcp.py`) e aplica uma trava contra chute: o valor só é aceito se aparecer no que o RH escreveu. Roteia para `perguntar`, `admissao` ou `desligamento`. Grava o pedido estruturado na trilha. |
| `perguntar_rh` | código + `RequestInput` | Pausa o pedido com uma pendência `dado_faltante`. A resposta volta para `preparar_entrada` e o ciclo se repete até o pedido ficar válido. Nada é criado antes. |
| `planejar` | código | Aplica `dados/politica.json` ao time e ao nível e separa os acessos sensíveis. |
| `conceder_<sistema>` ×4 | código, ramos paralelos | Cada ramo atende um sistema com o adaptador idempotente dele, sob uma `RetryConfig` do ADK. |
| `solicitar_aprovacao` | código + `RequestInput` | Ramo **irmão** dos quatro sistemas. Pausa só o próprio ramo, então os acessos não sensíveis são criados enquanto o gestor não responde. Sem acessos sensíveis no plano, segue direto. |
| `conceder_sensiveis` | código | Recebe a decisão do gestor. Se aprovado, cria os sensíveis (GitHub e nuvem em paralelo). Se recusado, termina sem eles e sem erro. |
| `juntar_*` | `JoinNode` | Junções que esperam todos os predecessores. O pedido só conclui quando todos os ramos terminam. |
| `revogar_<sistema>` ×4 | código, ramos paralelos | Removem tudo o que a pessoa tem em cada sistema, dentro do universo da política, e conferem no fim que nada sobrou. |
| `concluir_*` | código | Grava a situação `concluido` e os acessos criados ou revogados. |

Escolhas:
- **Um único agente, poucas chamadas.** A aprovação do gestor é booleana e tratada em código, sem custo de modelo. O catálogo do diretório chega ao agente já lido pelo MCP, então cada extração costuma custar uma chamada ao Gemini. Medido no fluxo do avaliador: 9 extrações, sem nenhuma chamada a ferramenta feita pelo agente. Isso importa no plano gratuito, que hoje limita cada modelo a 20 chamadas por dia e 5 por minuto.
- **Fallback entre modelos** (`esteira/agente/extrator.py`, `construir_modelo`). `FallbackModel` do ADK com `ESTEIRA_MODELO_EXTRATOR` seguido de `ESTEIRA_MODELOS_RESERVA`. Cada modelo repete as próprias falhas transitórias (`retry_options` com espera crescente) e, se receber 429 por cota esgotada ou 5xx, passa ao próximo. Como a cota é por modelo, esgotar o principal não derruba o fluxo. Timeout de 120 s por chamada.
- **Validação em código depois do agente.** O agente normaliza a linguagem natural ("engenheira plena" vira `engenheiro-de-software` e `pleno`), e o código decide se o valor existe. Modelos menores trocam cargo e nível ou "corrigem" times inexistentes; a validação barra isso.
- **Sessões e pedidos em SQLite.** A pendência sobrevive ao reinício da API. A trilha e o ledger de operações ficam no mesmo banco da aplicação (`var/esteira.db`), e as sessões do ADK ficam no `DatabaseSessionService` (`var/adk-sessoes.db`).
- **Uma chamada da API devolve quando o pedido conclui ou pausa.** `Esteira._executar` consome o `runner.run_async` até o fim. Como uma pausa só congela o próprio ramo, os ramos irmãos já terminaram quando a API responde `aguardando_resposta`.

### Estrutura

```
esteira/
  api/            app.py (rotas do contrato), schemas.py
  servico.py      Esteira: Runner, App, sessões, abertura e retomada de pedidos
  agente/         extrator.py (LlmAgent + McpToolset + output_schema), prompts/extrator.md
  workflow/       grafo.py (Workflow), nos.py (nós de código), validacao.py
  dominio/        politica.py, email.py, modelos.py
  sistemas/       cliente.py (HTTP + classificação de falhas), adaptadores.py, execucao.py
  persistencia/   db.py (SQLite), repositorio.py (trilha e ledger por pedido)
  auditoria/      plugin.py (BasePlugin do ADK)
  diretorio/      cliente_mcp.py
scripts/          fluxo_avaliador.py, conferir_registro.py
testes_esteira/   testes unitários e de integração do workflow (pytest)
```

A solução não importa nada de `nimbus/` e não lê `dados/diretorio.json`: o diretório é consultado só pelo servidor MCP.

## Garantias

### 1. Quem decide acesso é a política

- **`esteira/dominio/politica.py`, função `calcular_plano`.** Soma `todos`, `por_time[time]` e `por_nivel[nivel]` lidos de `dados/politica.json`, remove repetidos e separa os sensíveis pelo bloco `sensiveis`:
  ```python
  camadas = (politica.todos, politica.por_time.get(time, BlocoPolitica()), politica.por_nivel.get(nivel, BlocoPolitica()))
  previstos = _sem_repetir(_acessos_de(camadas))
  ```
- **`esteira/workflow/nos.py`, nó `planejar`.** É o único lugar que monta o plano, e usa só `time` e `nivel` já validados.
- **Por que não depende do modelo:** o `output_schema` do agente (`PedidoExtraido`, em `esteira/agente/extrator.py`) só tem tipo, pessoa, time, cargo e nível. Não existe campo de acesso para o modelo preencher. Os nós de concessão recebem a lista de `planejar`, nunca do agente.
- **O e-mail também é código:** `esteira/dominio/email.py`, função `gerar_email` (primeiro nome e último sobrenome, sem acentos).

### 2. Nada sensível sem o gestor

- **`esteira/workflow/nos.py`, nó `solicitar_aprovacao`.** Devolve `RequestInput` com a pendência `{"tipo": "aprovacao", "gestor": {...}, "acessos_sensiveis": [...]}`. O gestor vem do diretório (`consultar_time`, no nó `validar`).
- **`esteira/workflow/grafo.py`.** `(planejar, (*concessoes, solicitar_aprovacao))` põe a aprovação como ramo irmão dos quatro sistemas. Os não sensíveis são criados enquanto a decisão não chega. `(solicitar_aprovacao, conceder_sensiveis)` garante que os sensíveis só são criados depois da resposta.
- **`esteira/workflow/nos.py`, nó `conceder_sensiveis`.** Só concede com `aprovado is True`. Recusa termina sem os sensíveis e o pedido conclui.
- **Retomada depois do reinício:** `esteira/servico.py`. `App(..., resumability_config=ResumabilityConfig(is_resumable=True))`, sessões em `DatabaseSessionService` (SQLite) e retomada com `create_request_input_response(pendencia_id, entrada)` enviado ao `runner.run_async`. Os ramos já concluídos são reaproveitados pelo replay do ADK, sem nova chamada aos sistemas.
- **409 ao repetir a resposta:** `Esteira.responder` compara o `pendencia_id` com a pendência atual persistida (`raise PendenciaInexistente`) e consome a pendência antes de retomar. O ADK não recusa sozinho uma resposta repetida, então essa checagem fica na API.
- **Por que não depende do modelo:** a decisão é o booleano `aprovado` validado em `Esteira._registrar_resposta`, e a lista de sensíveis vem da política.

### 3. Cada acesso acontece uma vez só

`esteira/sistemas/adaptadores.py` tem uma estratégia por sistema, todas seguras para repetir:

| Sistema | Como a repetição fica inofensiva |
|---------|----------------------------------|
| E-mail (`AdaptadorEmail.conceder`) | `409` é reconhecido como "já existe" = sucesso. Uma escrita que gravou e respondeu 504 vira 409 na tentativa seguinte. |
| GitHub (`AdaptadorGithub.conceder`) | `PUT` é idempotente por natureza. |
| Chat (`AdaptadorChat.chave_idempotencia`) | `Idempotency-Key` determinística, `sha256(pedido_id:canal:email)`. A repetição devolve 200 com o registro anterior, inclusive depois de um reinício. |
| Nuvem (`AdaptadorNuvem.conceder`) | Não tem chave de idempotência. **Toda tentativa relê** `GET /nuvem/papeis?email=` antes de escrever. Se o papel já existe (por exemplo, por um 504 que gravou), não escreve de novo. Isso depende de um pedido por vez, premissa do enunciado. |

- **Classificação de falhas:** `esteira/sistemas/cliente.py`. `503`, `504`, `429` e erros de transporte viram `FalhaTransitoria` (o efeito pode ou não ter sido aplicado). Respostas inesperadas viram `FalhaDefinitiva`.
- **Política de repetição:** `esteira/workflow/grafo.py`, `REPETICAO_SISTEMAS = RetryConfig(max_attempts=12, initial_delay=0.5, max_delay=4.0, backoff_factor=2.0, jitter=0.2, exceptions=[FalhaTransitoria])`, aplicada a cada nó de sistema. A repetição é do ADK, no nível do nó.
- **Ledger:** `esteira/sistemas/execucao.py`, `conceder_no_sistema`, e `esteira/persistencia/repositorio.py`. A operação concluída é gravada na tabela `operacoes` e não é refeita quando o nó repete. `_aguardar_todos` deixa todas as escritas em voo terminarem antes de propagar a falha, para a próxima tentativa partir de um estado conhecido.
- **Nunca "criar e limpar depois":** nenhuma rota de remoção é usada na admissão.
- **Por que não depende do modelo:** é só código e HTTP. O modelo nem participa depois do nó `validar`.

### 4. Os quatro sistemas em paralelo

- **`esteira/workflow/grafo.py`.** `(planejar, (*concessoes, solicitar_aprovacao))` faz o fan-out para os quatro nós `conceder_<sistema>`, e `(concessoes, juntar_concessoes)` é a junção (`JoinNode`, que espera todos os predecessores). No desligamento, `{"desligamento": revogacoes}` e `(revogacoes, juntar_revogacoes, ...)`.
- Todo I/O é assíncrono (`httpx.AsyncClient`). Dentro de cada sistema, os recursos também saem em paralelo (`asyncio.gather` em `execucao.py`).
- **Evidência:** `uv run python scripts/conferir_registro.py` lista os pares de sistemas com escritas sobrepostas em `/admin/registro`. Uma admissão completa leva cerca de 1 a 2 s de escrita, e não 8 × 800 ms.
- **Por que não depende do modelo:** é a topologia do grafo.

### 5. Desligamento não deixa sobra

- **`esteira/dominio/politica.py`, `universo_de_revogacao`.** Todos os times do GitHub e canais que aparecem em qualquer bloco da política, inclusive os sensíveis.
- **`esteira/workflow/nos.py`, `criar_no_revogacao`.** Um ramo por sistema. Na nuvem, o universo são todas as atribuições da pessoa (`GET /nuvem/papeis?email=`).
- **`esteira/sistemas/execucao.py`, `revogar_no_sistema`.** Lê o que a pessoa tem, remove só o que é dela (filtrado pelo e-mail; os ids da nuvem vêm do `GET` filtrado), e **relê no fim** (`restantes = ...`). Se sobrou algo, falha de forma transitória e o `RetryConfig` insiste até concluir.
- Acesso de outra pessoa não é tocado: toda remoção usa o e-mail da pessoa no caminho, ou um id de atribuição que veio da consulta filtrada por esse e-mail.
- **Por que não depende do modelo:** a pessoa é confirmada no diretório (`consultar_colaborador`, no nó `validar`), o e-mail vem do diretório e o universo vem da política.

### Trilha de auditoria

`GET /pedidos/{id}/trilha` lê a tabela `trilha` de `var/esteira.db`, que sobrevive ao reinício. A ordem é a de gravação. Etapas:

- `pedido_recebido`, `pedido_extraido` (saída do agente), `pedido_estruturado`, `consulta_diretorio` (do agente e da validação);
- `pergunta_rh`, `resposta_rh`, `plano_de_acessos`, `aprovacao_solicitada`, `decisao_gestor`;
- `chamada_sistema` (método, caminho, status, duração e resposta de cada chamada, inclusive as que falharam), `acesso_concedido` e `acesso_revogado`;
- `no_concluido`, `erro_modelo`, `erro_ferramenta`, `pedido_concluido` e `pedido_falhou`.

O `PluginAuditoria` (`esteira/auditoria/plugin.py`, um `BasePlugin` registrado no `App`) grava as consultas que o agente faz ao MCP, os erros de modelo e de ferramenta e a conclusão de cada nó. Como a saída de um agente não chega ao plugin como saída de nó, o pedido extraído e o estruturado são gravados pelo nó `validar`.

### Limitações do framework e como foram contornadas

- **Nó de pausa sem aresta de saída vira um segundo nó terminal**, e a retomada falha com `multiple terminal nodes produced output`. Contorno: a aprovação segue para `conceder_sensiveis`, que entra na mesma junção final (`juntar_admissao`) dos quatro sistemas.
- **O ADK não recusa resposta a uma pausa já respondida ou inexistente.** Contorno: a API confere a pendência atual persistida e devolve 409 (`Esteira.responder`).
- **A saída do agente não chega ao plugin como saída de nó.** Contorno: o nó `validar` grava o pedido extraído na trilha.
- **O `pydantic-settings` lê o `.env`, mas o ADK e o `google-genai` leem a chave de `os.environ`.** Contorno: `Configuracoes.exportar_credenciais_gemini` (`esteira/config.py`) exporta a chave ao subir a API.
- **`FallbackModel` é marcado como experimental no ADK 2.16** (vem ligado por padrão e registra um aviso no log ao subir). Foi mantido porque resolve, pelo próprio framework, a cota diária por modelo do plano gratuito.
- **`create_request_input_response` mora em um módulo interno** (`google.adk.workflow.utils._workflow_hitl_utils`), e é o mecanismo que o próprio código-fonte do ADK usa para um cliente responder a uma pausa. Por isso a versão do ADK está fixada com `==`.

## Como rodar

### Pré-requisitos

- Python 3.12 ou superior e [uv](https://docs.astral.sh/uv/).
- Uma chave do Google AI Studio com acesso a um modelo Gemini que suporte `generateContent` e tool calling.

### Variáveis do `.env`

```bash
cp .env.example .env
```

| Variável | Obrigatória | Padrão | Descrição |
|----------|-------------|--------|-----------|
| `GOOGLE_API_KEY` | sim | | Chave do Google AI Studio |
| `GOOGLE_GENAI_USE_VERTEXAI` | não | `FALSE` | Mantém o uso pelo AI Studio |
| `ESTEIRA_MODELO_EXTRATOR` | não | `gemini-3.5-flash` | Modelo principal do agente extrator |
| `ESTEIRA_MODELOS_RESERVA` | não | `gemini-3.5-flash-lite,gemini-3.1-flash-lite` | Modelos de reserva, em ordem, usados quando o principal recebe 429 ou 5xx |
| `NIMBUS_SISTEMAS_URL` | não | `http://localhost:8100` | Sistemas simulados |
| `NIMBUS_DIRETORIO_MCP_URL` | não | `http://localhost:8765/mcp` | Servidor MCP do diretório |
| `ESTEIRA_DB_PATH` | não | `var/esteira.db` | Banco da API. As sessões do ADK ficam ao lado, em `adk-sessoes.db` |
| `ESTEIRA_PORTA` | não | `8000` | Porta da API |

### Subir tudo

Três terminais, todos a partir da raiz do projeto:

```bash
uv sync
uv run nimbus-sistemas      # terminal 1: http://localhost:8100
uv run nimbus-diretorio     # terminal 2: http://localhost:8765/mcp
uv run python -m esteira    # terminal 3: API em http://localhost:8000
```

### Exemplo

```bash
curl -s -X POST localhost:8000/pedidos -H 'content-type: application/json' \
  -d '{"texto": "Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03."}'
uv run nimbus-verificar --pessoa carla.mendes@nimbus.dev --time risco --cargo engenheiro-de-software --nivel pleno
```

### Conferências

```bash
uv run pytest testes_esteira -p no:cacheprovider --cov=esteira   # testes (dublês para modelo, MCP e sistemas)
uv run python scripts/fluxo_avaliador.py                         # passos 1 a 11 do avaliador contra os serviços no ar
uv run python scripts/conferir_registro.py                       # sobreposição entre sistemas e efeitos duplicados
```

O `fluxo_avaliador.py` pausa no passo 7 para você reiniciar a API (Ctrl+C e o mesmo comando). Para apagar o histórico de pedidos, pare a API e remova `var/esteira.db` e `var/adk-sessoes.db`.
