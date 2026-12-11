# Cadastro, sessão e rotas HTTPS do Agent (enrollment/v1)

Status: vigente (Fase 1 do Agent novo). Plano: `docs/agent/plano.md`, seção 6.

Tudo aqui é HTTPS de saída da máquina para o Portal, pelo nome do nginx, com a CA interna
fixada. Corpo JSON até `https.max_json_body_bytes` (8 KB, `protocol/v1/limits.json`), lido aos
poucos; acima disso, `413`. Recusas não dizem o motivo para fora: o motivo vai para a auditoria.

## Fluxo

```
Agent                                                Portal
  │ gera par ECDSA P-256 (TPM; sem TPM, em software)   │
  │ POST /api/v1/agent-gateway/enrollment ───────────► │ pedido pendente (expira em 7 dias)
  │ ◄──────────────── 201 {enrollment_id, agent_id, …} │
  │ mostra o código no status.json                     │ administrador confere o código em
  │                                                    │ Máquinas e aprova (liga à máquina)
  │ POST /api/v1/agent-gateway/session/challenge ────► │
  │ ◄─────────────── 200 {challenge_id, nonce, …} 60 s │
  │ assina a mensagem do desafio (DER)                 │
  │ POST /api/v1/agent-gateway/session ──────────────► │ confere a assinatura e gasta o desafio
  │ ◄──── 200 {status, token?, expires_at?, …} 10 min  │
  │ wss /api/v1/agent-gateway/connect (Bearer token) ► │ autentica antes de aceitar o WebSocket
```

Enquanto pendente, a sessão responde `200 {"status": "pending"}` sem token: o Agent espera e
tenta de novo com espera crescente. `refused`, `quarantined` e `revoked` também vêm sem token:
o Agent para de tentar conectar e mostra a situação no `status.json`. Cadastro novo exige
chave nova: depois de `refused` ou `revoked`, a janela da máquina pode pedir outro cadastro (o Agent
apaga a chave antiga, gera outra e manda um pedido com o mesmo `installation_id`). O Portal mostra
esse pedido com a máquina do Agent revogado como sugestão (`maquina_anterior`).

Aprovado mas desabilitado no Portal (Desabilitar em Máquinas): a sessão responde `403
{"erro": "Agent desabilitado no Portal", "codigo": "AGENT_DISABLED"}`, sem token. O Agent mostra
"Desabilitado no Portal" e tenta de novo com espera crescente até alguém habilitar.

## Rotas

| Método | Rota | Corpo → resposta | Recusas |
|---|---|---|---|
| POST | `/api/v1/agent-gateway/enrollment` | `enrollment-request` → `201 enrollment-response` (mesma chave com pedido pendente: `200` com o mesmo pedido) | `413` corpo grande, `415` não é JSON, `422` fora do contrato, chave que não é P-256, código que não bate ou chave já de um Agent, `429` limite por origem ou teto de pendentes |
| POST | `/api/v1/agent-gateway/session/challenge` | `challenge-request` → `200 challenge` | `401`, `413`, `422`, `429` |
| POST | `/api/v1/agent-gateway/session` | `session-request` → `200 session` | `401` assinatura ou chave inválida, desafio vencido, já usado ou de outra instância; `403 AGENT_DISABLED` Agent desabilitado; `413`, `422` |
| GET | `/api/v1/agent-gateway/attempts/{attempt_id}/input` | → `200 attempt-input` | `401` sem sessão, `403` tentativa de outro Agent ou instância, `409` tentativa fora de committed, preparing ou running |
| GET | `/api/v1/agent-gateway/attempts/{attempt_id}/package` | → `200` o arquivo, ou `302` para uma URL do armazenamento válida por 60 s | `401`, `403`, `409` fora do estado, arquivo indisponível ou publicação recusada (`{"erro", "codigo"}`, abaixo) |
| GET | `/api/v1/agent-gateway/attempts/{attempt_id}/package/manifesto` | → `200` o envelope assinado (`release/v1/manifesto-assinado`) | `401`, `403`, `409` fora do estado ou sem envelope (`"codigo": "SEM_ASSINATURA"`) |
| GET | `/api/v1/agent-gateway/preparos/{chave}/{versao}/manifesto` | → `200` o envelope assinado da versão vinculada à máquina | `401` sem sessão, `404` versão indisponível para a máquina, `409` sem envelope |
| GET | `/api/v1/agent-gateway/preparos/{chave}/{versao}/pacote` | → `200` o arquivo, ou `302` para a URL temporária do armazenamento | `401`, `404` versão indisponível para a máquina, `409` arquivo indisponível ou publicação recusada |
| POST | `/api/v1/agent-gateway/preparos/{chave}/{versao}/ambiente` | `{"para": "teste" \| "execucao", "tentativa"?}` → `200 {marca, variaveis: {NOME: valor}, faltando: [segredo], sensiveis: [NOME]}`, `Cache-Control: no-store`; os valores das variáveis da aba Requisitos (geral com o da máquina por cima). `execucao` pede a `tentativa` desta máquina em andamento | `400` `para` inválido ou `execucao` sem `tentativa`, `401`, `403` tentativa de outro Agent, `404` versão não atribuída à máquina (`agent.preparo.recusado` na auditoria) |
| GET | `/api/v1/agent-gateway/confianca/declaracao` | → `200` a declaração de chaves vigente (`release/v1/declaracao-de-chaves`), como foi recebida | `401`, `404` nenhuma declaração recebida |
| PUT | `/api/v1/agent-gateway/uploads/{upload_session_id}` | bytes do artefato → `200` | `401`, `403` outro Agent ou instância, `409` artefato já disponível, `413`, `422` sessão de upload vencida |

- A sessão vai em `Authorization: Bearer ast_…` no WebSocket e nas rotas de tentativa e de
  upload. O token vale 10 minutos; o Portal guarda só o hash.
- **Renovar:** antes de vencer, o Agent pede outro desafio e outra sessão pelas mesmas rotas. O
  WebSocket aberto continua: quando a sessão que o abriu vence, o Portal procura uma sessão
  válida mais nova do mesmo Agent e instância; se não houver, manda `portal.disconnect
  session_expired` e fecha com `4010`. Não há mensagem de renovação no WebSocket.
- **Pacote:** a oferta traz `package.sha256` e `package.size_bytes`. O Agent confere os dois
  antes de abrir o ZIP. O `302` leva a outra origem (o armazenamento): o Agent segue sem mandar
  a sessão, e só confia no arquivo depois de conferir. Em nenhum outro caso o Agent segue URL
  de outra origem.
- **Publicação assinada (Fase 2):** o pacote só sai se a publicação da versão passa na cadeia
  inteira no Portal (`contracts/release/v1`: raiz do repositório, declaração vigente, envelope
  assinado por chave declarada do papel certo, versão, tamanho e SHA-256 do pacote e de cada
  arquivo). Senão: `409 {"erro": "pacote sem publicação assinada válida", "codigo": ...}` com um
  dos códigos de `release/v1/codigos-de-recusa.json`, ou `SEM_ASSINATURA` (a versão não tem
  envelope) e `SEM_DECLARACAO` (o Portal não tem declaração); o motivo completo vai para a
  auditoria (`agent.tentativa.recusada`). O Agent baixa também o envelope
  (`/package/manifesto`) e a declaração (`/confianca/declaracao`) e confere tudo de novo com a raiz
  embutida nele, a maior sequência de declaração já vista e o piso de cada chave, antes de abrir.
  A oferta não é criada para versão sem assinatura válida (o job espera na fila com o motivo).
  O modo direto não passa por isso.
- **Upload:** o `portal.ack` do `artifact.created` traz `upload_url`, sempre a rota de upload do
  próprio Portal (`portal-ack.schema.json`). URL de outra origem é recusada pelo Agent.

## Código de conferência

```
codigo = base32(SHA-256("portal-automacoes/agent-enrollment/1\n" + DER da SPKI))[0:10]
formato: XXXXX-XXXXX   (alfabeto RFC 4648: A-Z e 2-7)
```

- DER da SPKI é o `SubjectPublicKeyInfo` canônico com o ponto não comprimido: o que
  `ECDsa.ExportSubjectPublicKeyInfo()` do .NET e `public_bytes(DER, SubjectPublicKeyInfo)` do
  `cryptography` produzem. Vale o DER, não o texto do PEM (LF ou CRLF dão o mesmo código).
- O Agent manda o código que calculou; o Portal recalcula da chave e recusa (`422`) se não
  bater. O administrador **digita** o código lido na máquina ao aprovar (o Portal aceita
  minúsculas e sem hífen).

## Mensagem assinada

```
portal-automacoes/agent/1|{agent_id}|{agent_instance_id}|{challenge_id}|{nonce}
```

- Bytes UTF-8, sem quebra de linha no fim. ECDSA P-256 com SHA-256, assinatura em **DER**
  (`DSASignatureFormat.Rfc3279DerSequence` no .NET), em base64 padrão.
- Os campos não têm `|` (os formatos de id e de nonce não deixam).
- O prefixo é diferente do modo direto (`portal-automacoes/direto/1`): uma assinatura de um
  não vale no outro.

## Vetores de teste

`test-vectors.json` tem chaves P-256 reais (as privadas não foram guardadas):

- `codigo_de_conferencia.vetores`: PEM → `sha256_hex` (do prefixo + DER) → `codigo`. Inclui a
  mesma chave em LF e em CRLF.
- `mensagem_assinada.vetores`: campos → `mensagem`.
- `assinaturas.vetores`: PEM, mensagem, assinatura e se `valida`. Os inválidos cobrem
  assinatura de outra mensagem, formato IEEE P1363 (`r||s`, só DER vale), assinatura sobre o
  prefixo do modo direto e chave errada.

O Portal confere em `backend/tests/contracts/test_catalogo.py` (com uma implementação de
referência no próprio teste); o Agent .NET confere os mesmos vetores nos testes dele.

## Arquivos

| Arquivo | O quê |
|---|---|
| `enrollment-request.schema.json`, `enrollment-response.schema.json` | Pedido de cadastro e resposta |
| `challenge-request.schema.json`, `challenge.schema.json` | Pedido de desafio e desafio |
| `session-request.schema.json`, `session.schema.json` | Pedido de sessão e sessão |
| `attempt-input.schema.json` | Entrada da tentativa (parâmetros e itens), igual à do modo direto |
| `test-vectors.json` | Vetores do código de conferência, da mensagem assinada e das assinaturas |

Exemplos válidos e inválidos de cada documento: `contracts/examples/*/documents/`.
