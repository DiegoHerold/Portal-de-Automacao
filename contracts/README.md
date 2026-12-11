# Contratos

Status: fonte oficial dos contratos entre Portal, Agent e SDK (ADR-013). Protocolo Portal-Agent
na versão `1.0`, reescrito antes do primeiro Agent novo (plano em `docs/agent/plano.md`).

Os dois lados leem estes arquivos; ninguém copia schema à mão. O Portal valida pelo
`backend/modules/shared/infrastructure/contracts.py` e testa em
`backend/tests/contracts/test_catalogo.py`. O Agent .NET (Fase 3) roda os mesmos exemplos e os
mesmos vetores.

## Organização

| Pasta | O quê |
|---|---|
| `protocol/v1/` | Envelope, definições comuns (`common.schema.json`), limites (`limits.json` + schema), códigos de fechamento (`close-codes.json`), negociação de versão |
| `messages/` | Catálogo de tipos (`message-types.json`) e o schema do payload de cada tipo, em `agent-to-portal/` e `portal-to-agent/` |
| `errors/` | Códigos de recusa de oferta (`rejection-codes.json`) e do `portal.error` (`portal-error-codes.json`), ambos JSON Schema; e o catálogo único `v1/catalogo.json` (Agent 0.5.0): para cada código que chega a uma pessoa (implantação, execução, oferta, distribuição, atualização), o título, o que fazer, quem resolve e se a máquina tenta de novo sozinha |
| `enrollment/v1/` | HTTPS do Agent: cadastro, desafio, sessão, entrada da tentativa, vetores de teste. Ver o README de lá |
| `release/v1/` | Publicação assinada: manifesto, envelope assinado, declaração de chaves, pedido de declaração, códigos de recusa, raiz pública e vetores. Ver o README de lá |
| `desired-state/v1/` | Estado desejado da máquina e o andamento, com os requisitos de cada automação e as regras de detecção (Fase 3). Ver o README de lá |
| `actions/v1/` | Catálogo fechado de ações que o Portal pode pedir ao Agent |
| `examples/` | Exemplos válidos e inválidos de toda mensagem e documento |
| `events/`, `capabilities/`, `capacity/`, `artifacts/` | Peças usadas pelas mensagens (evento de execução, capacidade, retrato de capacidade do Portal, artefato) |
| `executions/states.json` | Estados oficiais de execução, job, tentativa, oferta e Agent |
| `automation-events/v1/` | Eventos que a automação emite, iguais no modo agente e no direto. O SDK guarda cópia byte a byte: não altere sem atualizar o SDK |
| `manifests/`, `flows/v1/` | Manifesto da automação e fluxos em blocos |

Todo schema é JSON Schema 2020-12 com `$id` igual a
`https://portal-automacoes.local/contracts/<caminho>`; os `$ref` são relativos e resolvem pelo
`$id`. Formatos que valem em todo lugar (em `common.schema.json`):

- `date-time` é RFC 3339 com fuso (`Z` ou `±HH:MM`), até 40 caracteres. Mande UTC com `Z`.
- Os `pattern` seguem o ECMA-262: `$` casa só no fim do texto (um `\n` final não passa).
- Ids do Portal: `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`. `agent_id`: `agt_…`. `agent_instance_id`:
  `agi_…` (gerado pelo Agent a cada partida do núcleo). Nenhum id tem `|`.

## WebSocket

`wss://<portal>/api/v1/agent-gateway/connect` com `Authorization: Bearer ast_…` (a sessão de
`enrollment/v1`). O Portal autentica **antes** de aceitar: sem sessão válida, o WebSocket não
abre e a resposta HTTP (401; 503 se o Portal está indisponível) traz no corpo o payload de um
`portal.error` (`AUTHENTICATION_FAILED` ou `GATEWAY_INTERNAL_ERROR`), sem envelope: ainda não há
conexão. Depois de aberta, toda mensagem do Portal leva o envelope completo com a identidade da
sessão, inclusive o `portal.error` do handshake. Só saída da máquina, só quadros de texto com JSON
em UTF-8 (binário fecha com `1003`).

### Envelope

Toda mensagem, nos dois sentidos, vem em `protocol/v1/envelope.schema.json`:
`protocol_version`, `message_id`, `message_type`, `sent_at`, `agent_id`, `agent_instance_id`,
`payload`, e opcionais `correlation_id`, `causation_id` (string; quando não há, o campo não vai,
nunca `null`) e `command`.

- A identidade vai só no envelope e tem de bater com a sessão (`IDENTITY_MISMATCH`, fecha com
  `1008`). O payload não repete `agent_id` nem `agent_instance_id`.
- `message_id` é único. Reenviar o mesmo `message_id` com o mesmo `message_type` e `payload`
  (o `sent_at` pode mudar) recebe o mesmo `portal.ack` com `duplicate: true`. Com outro
  conteúdo: `MESSAGE_ID_CONFLICT`.
- `sent_at` longe do relógio do Portal mais que `clock_skew_seconds` (300 s): `CLOCK_SKEW`. O
  Agent corrige pela diferença para o `portal_time` do `agent.connected`.

### Classes de mensagem

`messages/message-types.json` diz, para cada tipo, `direcao`, `classe`, `schema` e, nos
comandos, `validade_padrao_s`.

| Classe | Sentido | Regra |
|---|---|---|
| `controle` | os dois | Abre e responde: `agent.connect` → `agent.connected`; `portal.ack`, `portal.error`, `portal.disconnect`; `agent.command.ack`. |
| `comando` | Portal → Agent | O envelope traz `command {command_id, command_sequence, attempt, expires_at, supersedes?}` (obrigatório aqui, proibido nas outras classes). O Agent responde `agent.command.ack`: `received` quando guardou, depois `completed`, `rejected` (com `reason_code`: `EXPIRED`, `UNKNOWN_ACTION`, `MIN_INTERVAL`, `INVALID`) ou `failed`. O Portal reenvia com espera crescente até o ack ou até vencer; o `message_id` é o mesmo em todos os reenvios. Comando repetido recebe o mesmo ack, sem executar de novo. Passou do `expires_at`: `rejected EXPIRED`. |
| `evento` | Agent → Portal | O Agent guarda na fila local até o `portal.ack` e reenvia com o mesmo `message_id`. |

Toda mensagem do Agent, exceto o `agent.connect`, recebe exatamente um `portal.ack` ou um
`portal.error`, com `correlation_id` igual ao `message_id` dela. O `portal.ack` de
`execution.event.batch`, `artifact.created` e `execution.lease.renew` traz `result` com formato
fixo (`portal-ack.schema.json`).

### Tipos

| Tipo | Classe | O quê |
|---|---|---|
| **Agent → Portal** | | |
| `agent.connect` | controle | Handshake: versão do Agent, versões de protocolo, partida, nome da máquina, revisão do estado desejado aplicada |
| `agent.command.ack` | controle | Confirmação de um comando |
| `agent.heartbeat` | evento | Sinal de vida com recursos, sessão de tela, pools, tentativas rodando |
| `agent.profile.updated` | evento | Perfil da máquina |
| `agent.capacity.updated` | evento | Capacidade observada (recomendado, em uso, reservado) por pool |
| `agent.capabilities.updated` | evento | Lista completa de capacidades (até 200) |
| `agent.diagnostic.result` | evento | Resposta ao diagnóstico (logs vão como artefato) |
| `agent.update.progress` | evento | Andamento da troca de versão (provisório; a Fase 4 troca pelo estado desejado) |
| `agent.sync_state` | evento | Retrato local depois de conectar, para o Portal reconciliar |
| `agent.desired_state.status` | evento | Andamento rumo ao estado desejado |
| `execution.accepted`, `execution.rejected` | evento | Resposta à oferta. Recusa usa `errors/rejection-codes.json` e não é falha da automação |
| `execution.lease.renew` | evento | Renova o lease (a primeira, antes de iniciar) |
| `execution.started` | evento | A automação começou |
| `execution.event.batch` | evento | Até 500 eventos; os da automação vão como `automation.event`, sem alteração |
| `execution.completed`, `execution.failed`, `execution.cancelled`, `execution.timed_out` | evento | Fim da tentativa (`execution-terminal.schema.json`). A hora é sempre `occurred_at`; a situação do job vem de `result.situacao` |
| `artifact.created`, `artifact.uploaded`, `artifact.failed` | evento | Ciclo de um arquivo da tentativa |
| **Portal → Agent** | | |
| `agent.connected` | controle | Protocolo escolhido, `portal_time`, intervalos de presença, versão desejada do Agent, limites |
| `portal.ack`, `portal.error`, `portal.disconnect` | controle | Resposta, recusa e aviso de fechamento |
| `agent.configuration.update` | comando | Configuração inteira, com revisão |
| `agent.diagnostic.request` | comando | Pede diagnóstico (conteúdo fixo no Agent) |
| `agent.capabilities.request` | comando | Pede as capacidades de novo |
| `agent.update.request` | comando | Pede troca de versão (provisório até a Fase 4) |
| `agent.action.request` | comando | Uma ação do catálogo fechado (`actions/v1`) |
| `agent.desired_state` | comando | Revisão do estado desejado (`desired-state/v1`) |
| `execution.offer`, `execution.commit`, `execution.cancel` | comando | Oferta, confirmação e parada de uma tentativa |

Saíram em 27/11/2026: `agent.resumed`, `execution.recovered`, `agent.drain.request`,
`execution.status.request`, `runtime.prepare`, `package.prepare`, `cache.cleanup` e o schema
genérico de comando.

### Uma execução

```
Portal                                   Agent
execution.offer ───────────────────────► validação final de admissão
                ◄─────────────────────── execution.accepted (ou execution.rejected)
execution.commit ──────────────────────► só agora prepara
                 ◄── GET /attempts/{id}/input e /package (HTTPS, com a sessão)
                 ◄────────────────────── execution.lease.renew (running: false)
portal.ack {lease} ────────────────────►
                 ◄────────────────────── execution.started
                 ◄────────────────────── execution.event.batch ... (ack com as sequências)
                 ◄────────────────────── artifact.created → ack {upload_url} → PUT → artifact.uploaded
                 ◄────────────────────── execution.lease.renew (a cada parte do lease)
                 ◄────────────────────── execution.completed | failed | cancelled | timed_out
```

- A oferta não leva parâmetros, itens nem URL do pacote: só `input_summary {itens}` e
  `package {id, sha256, size_bytes}`. A entrada vem pela mesma função do modo direto.
- `execution.cancel` com `mode: agora` (prazo `graceful_until`, força em `force_after`) ou
  `apos_item` (termina o item atual). É o que as ações "cancelar" e "parar depois do item" usam.
- Depois de reconectar, o Agent manda `agent.sync_state` com o que conhece.
- `event_id` é único **dentro da tentativa** (por exemplo `evt_0001`, `evt_0002`…): duas tentativas podem
  usar o mesmo. `event_sequence` cresce na tentativa e continua no evento terminal; repetir o mesmo
  `event_id` com o mesmo conteúdo é idempotente.

### Limites

`protocol/v1/limits.json` é a fonte única (o `agent.connected` leva o bloco `websocket` inteiro):

| Limite | Valor |
|---|---|
| Quadro de texto | 1 048 576 bytes; acima, o Portal fecha com `1009` sem ler |
| Mensagem (o quadro inteiro), padrão | 65 536 bytes; acima, `portal.error MESSAGE_TOO_LARGE` sem fechar |
| `agent.connect` / `agent.heartbeat` / `agent.sync_state` | 16 384 / 24 576 / 262 144 bytes |
| `agent.capabilities.updated` | 65 536 bytes e 200 itens |
| `execution.event.batch` | 1 000 000 bytes e 500 eventos (igual ao modo direto) |
| Taxa por conexão | 20 mensagens/s (rajada 40) e 2 MiB/s (rajada 4 MiB); acima, `RATE_LIMITED` com `retry_after_ms` |
| Recusas | 100 em 60 s derrubam a conexão (`too_many_errors`, `4008`) |
| Handshake | `agent.connect` em até 15 s |
| JSON nas rotas HTTPS do Agent | 8 192 bytes |

### Erros e fechamento

- `errors/portal-error-codes.json`: cada código diz se é `fatal` (o Portal fecha em seguida, com
  o código de `fechamento`) e se é `retryable` (a mesma mensagem pode ser reenviada depois). O
  `portal.error` leva os mesmos valores, mais `path` quando aponta um campo.
- Só fecham a conexão: autenticação e handshake (`1008`), protocolo incompatível (`4003`),
  identidade diferente da sessão (`1008`), quadro grande (`1009`), binário (`1003`), revogado,
  quarentena ou desabilitado (`4001`), erros demais (`4008`), sessão vencida sem sucessora
  (`4010`), falha interna que impede seguir (`1011`). Mensagem inválida recebe `portal.error` e
  a conexão continua. Sem mensagem nenhuma (nem heartbeat) por mais que o
  `offline_after_seconds`, o Portal solta a conexão com `1000`.
- `protocol/v1/close-codes.json` diz, para cada código, se o Agent reconecta logo, abre outra
  sessão antes, tenta de novo uma vez depois de um prazo longo (`4000`, substituída: é assim que o
  clone de disco aparece) ou para de tentar.

## Cadastro e sessão

Ver `enrollment/v1/README.md`: cadastro pendente com código de conferência, aprovação em
Máquinas, desafio assinado, token de 10 minutos, rotas HTTPS do Agent (entrada da tentativa,
pacote, upload) e vetores de teste.

## Publicação assinada

Ver `release/v1/README.md`. O manifesto de cada versão (Agent, automação, runtime, navegador) é
assinado em ES256 (JCS, RFC 8785; assinatura P1363 em base64url) por uma chave do Key Vault que a raiz
declarou, com o papel certo (`agent` ou `conteudo`). Portal e Agent conferem a mesma cadeia, na mesma
ordem, com os mesmos 10 códigos de recusa (`release/v1/codigos-de-recusa.json`) e os mesmos vetores
(`release/v1/test-vectors.json`). A raiz pública fica em `release/v1/raiz/raiz.pem`; a ferramenta que
a cria e assina a declaração está em `tools/raiz/`.

## Estado desejado e ações

- `desired-state/v1/desired-state.schema.json`: o que a máquina deve ter (tipo, anel, versão do
  Agent e piso, runtimes, navegadores, automações com tipo A ou B e plano B, horário da pessoa,
  simultâneas em segundo plano). `desired-state-status.schema.json`: revisão aplicada e estado
  de cada item (`ok`, `baixando`, ..., `falhou` com `error_code`, `nao_atende` com `motivos`). Vão nas
  mensagens `agent.desired_state` e `agent.desired_state.status`. Desde a Fase 3 (09/12/2026), cada automação
  pode levar `requisitos` (modo, programas com as regras do catálogo de componentes, acessos), que o Agent confere
  antes de preparar; as regras e a comparação de versões estão em `desired-state/v1/README.md`, com os casos
  comuns ao Portal e ao Agent em `deteccao-casos.json`. O inventário da máquina vai em
  `agent.profile.updated.inventario`.
- `actions/v1/actions.schema.json`: uma opção por ação, com `x-validade-s`,
  `x-intervalo-minimo-s`, `x-confirmacao` e `x-desligada-por-padrao`. O Portal manda só a chave
  e os argumentos declarados; o que a ação faz está compilado no Agent (regra S3). Ação
  desconhecida: `agent.command.ack rejected UNKNOWN_ACTION`.

## Exemplos

`examples/example.schema.json` descreve o formato. Mensagens em
`examples/<valid|invalid>/<agent-to-portal|portal-to-agent>/<tipo>[--variante].json` com
`{descricao, mensagem, erro_esperado?}`; documentos em `examples/<valid|invalid>/documents/<nome do
schema>[--variante].json` com `{descricao, schema, documento, erro_esperado?}`. O inválido diz o
`codigo` esperado (`ENVELOPE_INVALID`, `PAYLOAD_INVALID`, `MESSAGE_TYPE_NOT_SUPPORTED`,
`MESSAGE_TOO_LARGE`, `DOCUMENT_INVALID`) e, quando faz sentido, o `caminho` (JSON Pointer).

Ordem da conferência (igual no Portal e no Agent): envelope → tipo conhecido naquele sentido →
tamanho do tipo → `command` só nos comandos → payload.

Todo tipo tem pelo menos um exemplo válido e um inválido; o teste de contrato cobra.

## Compatibilidade

- Versão do protocolo: `1.0` (mínima e máxima aceitas pelo Portal). Mudança incompatível exige
  versão nova, negociada no `agent.connect`.
- Os schemas fecham os objetos (`additionalProperties: false`): campo novo entra primeiro no
  schema, e os dois lados validam pelo mesmo arquivo.
- Mudança de decisão: uma linha em `docs/decisoes.md`.
