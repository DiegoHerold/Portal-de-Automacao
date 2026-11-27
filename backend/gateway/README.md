# Agent Gateway Entry Point

Ponto de entrada WebSocket/HTTPS para Automation Agents.

O Gateway e transporte. Estado oficial de Agent, AgentInstance, heartbeat,
capabilities, capacity e comandos persistentes pertence aos contextos Fleet,
Telemetry e Dispatch. O protocolo esta em `contracts/README.md`; o gateway
confere tudo o que entra e tudo o que sai pelo validador
`modules/shared/infrastructure/contracts.py`.

- `agent_gateway/cadastro.py`: HTTPS sem sessao — pedido de cadastro
  (`POST /api/v1/agent-gateway/enrollment`), desafio (`POST .../session/challenge`)
  e sessao (`POST .../session`). Corpo JSON ate 8 KB conferido contra
  `contracts/enrollment/v1` (fora do schema: 422 com o campo).
- `agent_gateway/tentativas.py`: HTTPS com a sessao, para a tentativa do proprio
  Agent e da propria instancia (401 sem sessao, 403 de outro dono ou inexistente,
  409 fora do estado; recusas na auditoria):
  - `GET /api/v1/agent-gateway/attempts/{id}/input`: parametros e itens, pela
    mesma funcao do modo direto (`dispatch/domain/entrega.py`), no formato de
    `attempt-input.schema.json`. So depois do commit.
  - `GET /api/v1/agent-gateway/attempts/{id}/package`: o pacote publicado
    (local: o arquivo; S3: 302 para URL de 60 s). Desde a oferta. A oferta leva
    so `package {id, sha256, size_bytes}`, sem URL nem token.
  - `PUT /api/v1/agent-gateway/uploads/{upload_session_id}`: bytes do artefato,
    so de quem abriu a sessao com o `artifact.created` (409 ja disponivel, 413,
    422 vencida). A `upload_url` do `portal.ack` aponta para ca.
- `agent_gateway/authentication.py`: a unica conferencia da sessao do Agent
  (`Authorization: Bearer ast_...`). Rotas HTTPS do Agent usam a dependencia
  `agent_autenticado`; o WebSocket usa `autenticar_token` antes do `accept`.
- `agent_gateway/endpoint.py`: WebSocket `/api/v1/agent-gateway/connect`.
  - Sem sessao valida nao abre: HTTP 401 com o payload de um `portal.error
    AUTHENTICATION_FAILED` no corpo (sem envelope, ainda nao ha conexao).
  - Depois de abrir, toda mensagem do Portal leva envelope completo com a
    identidade da sessao. A primeira do Agent tem de ser `agent.connect` valido
    em 15 s (senao `portal.error HANDSHAKE_INVALID` e 1008).
  - Cada quadro: binario fecha 1003; acima de 1 MiB fecha 1009 (o uvicorn sobe
    com `--ws-max-size 1048576` nos dois scripts); acima da taxa,
    `portal.error RATE_LIMITED` com `retry_after_ms`; fora do contrato,
    `portal.error` com o codigo do validador e a conexao continua.
  - Fecham so: autenticacao/handshake/identidade (1008), protocolo (4003),
    revogado/quarentena/desligado (4001), sessao vencida sem sucessora (4010),
    100 recusas em 60 s (4008), banco fora 3 vezes seguidas (1011). Sem
    mensagem nenhuma por mais que o `offline_after_seconds`, solta com 1000.
  - Escuta o canal `portal_agent` (LISTEN/NOTIFY) e rele a identidade a cada
    aviso ou a cada 5 s. Outra conexao do mesmo Agent derruba a antiga
    (`replaced_by_new_connection`, 4000) sem deixar o Agent "desconectado".
- `agent_gateway/message_router.py`: tipo -> caso de uso. Inbox por
  `message_id` (identidade da mensagem = `{message_type, payload}`): repeticao
  processada recebe o mesmo `portal.ack` com `duplicate: true`; a que ficou so
  recebida e processada de novo. Erro de dominio vira `NOT_FOUND`,
  `STATE_CONFLICT` ou `PAYLOAD_INVALID`.
- `agent_gateway/command_delivery.py`: entrega dos comandos. Marca e faz commit
  antes de enviar; `message_id = msg_<command_id>` em todos os reenvios; reenvio
  com espera de 5, 10, 20, 40 e 60 s (+-20%) ate o `agent.command.ack` ou a
  validade (todo comando tem validade, padrao do tipo em `message-types.json`).
  Oferta, commit e cancelamento so saem para a instancia a que estao presos.
- `agent_gateway/outbound.py`: envelopes do Portal e a conferencia da saida.
  Fora do contrato o comando vira `failed` com `CONTRACT_VIOLATION` e nao sai.
  Nos testes (`PORTAL_GATEWAY_SAIDA_ESTRITA=1`, ligado em `backend/conftest.py`)
  levanta excecao. Nenhum tipo fica de fora da conferencia
  (`OUTBOUND_IN_TRANSITION` vazio desde o Pacote D).
- `agent_gateway/limits.py` e `rate_limit.py`: limites lidos de
  `contracts/protocol/v1/limits.json` (fonte unica) e o balde de fichas por
  conexao.
- `direct_gateway/`: modo direto (a automacao fala com o Portal sem Agent).
