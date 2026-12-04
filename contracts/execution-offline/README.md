# Proposta de protocolo de início offline

**Status:** proposta para revisão (ADR-050). Piloto restrito a `teste-agent-ok` e
`teste-agent-cancelamento`, em segundo plano e com entradas fictícias preparadas.

## Commit antecipado e admissão local

1. Enquanto conectado, o Portal confere **Executar** e valida o vínculo do operador do
   Portal ao SID Windows identificado pelo Agent no pipe. O vínculo vale para uma máquina
   e uma autorização. O Portal fixa versão, entradas e recursos e cria os quatro registros
   do fluxo existente: execução, tarefa, oferta e tentativa.
2. O Agent aceita a oferta após conferir o preparo. Em uma transação, o Portal grava
   `execution.commit`, o lease inicial e as reservas. O outbox só entrega a autorização
   assinada após o commit. A tentativa fica aguardando o operador, com os mesmos IDs em
   cada reentrega.
3. O Agent persiste o envelope e as entradas sob ACL do serviço. A pedido do console, o
   núcleo identifica o SID pelo pipe e valida vínculo, assinatura, commit, prazos,
   revogação conhecida, integridade de entradas, pacote, runtime e capacidade local.
   O commit antecipado assinado contém a confirmação inicial do lease para essa modalidade.
   O fluxo online mantém a oferta, o commit e a primeira renovação confirmada.
4. A admissão consome a autorização em transação durável antes de pedir o lançamento
   ao host de sessão. O Agent usa os IDs já registrados pelo Portal para acompanhar a
   tentativa e sincronizar início, eventos e fim.

## Mudanças de contrato propostas

Negociar a capacidade `execution_offline_v1`. Os tipos novos usam o envelope comum
com `protocol_version`, `message_id`, `message_type`, `sent_at`, `agent_id`,
`agent_instance_id` e `payload`.

| Elemento | Alteração |
| --- | --- |
| `execution.offer` | Modalidade negociada `offline_precommit_v1`. O aceite indica preparo e capacidade potencial. |
| `execution.commit` | Campo negociado `offline_authorization`. O envelope assinado repete todos os IDs e o prazo do lease contidos no commit. |
| `execution.offline.revoke` | Comando com `authorization_id` e sequência monotônica de revogação por máquina. A confirmação distingue autorização inutilizada, tentativa em andamento e tentativa já encerrada. |
| `execution.offline.reconcile` | Mensagem com `authorization_id`, IDs do commit, sequência e observação `ready`, `consumed`, `started`, `terminal` ou `revoked`. A confirmação retorna o estado oficial e a maior sequência registrada. |
| Pipe local | Pedido de início com `authorization_id` e ID de correlação. Uma repetição devolve a tentativa original e seu estado. O núcleo obtém o SID do próprio pipe. |

O conteúdo assinado inclui:

- `schema_version`, `authorization_id`, `issued_at`, `not_before`, `start_before` exclusivo
  e `lease_expires_at` como limite absoluto de execução.
- `portal_id`, `agent_id`, `machine_id`, `operator_id`, `operator_windows_sid` e escopo
  `execute_offline`.
- `execution_id`, `task_execution_id`, `execution_offer_id`, `execution_attempt_id` e `lease_id`.
- Chave e versão da automação, SHA-256 do manifesto e do pacote, identidade, versão e digest
  do runtime preparado e `input_sha256` do JSON canônico das entradas fixadas.
- `reservation_id`, chaves canônicas do trabalho, dos itens e dos recursos reservados,
  além da sequência de revogação vigente na emissão.
- `signature` com `key_id`, algoritmo e assinatura. Reutilizar JCS e ES256 com domínio
  exclusivo para despacho offline e chave delegada por raiz confiável. A declaração da
  chave tem validade e sequência. O Agent rejeita retrocesso de sequência e conserva a
  revogação e a rotação já conhecidas após reiniciar. A chave de conteúdo
  continua autenticando os arquivos. A chave de despacho autoriza somente a execução.

As entradas seguem junto do preparo, ligadas pelo digest. O piloto recusa entradas que
exijam buscar segredos no Portal durante a execução. Trocar entrada, pacote ou versão
exige nova autorização.

O envelope de assinatura usa `offline_authorization.authorization` para o conteúdo e
`offline_authorization.signature` para `algorithm` (ES256), `key_id` e `value`
(P1363 em base64url). Os bytes assinados são a sequência UTF-8
`biason.execution-offline.v1`, um byte zero e o JSON canônico do conteúdo.
Os seis campos do commit normal são repetidos no conteúdo, inclusive
`lease_expires_at`. O hash das entradas é SHA-256 do JSON canônico do preparo.

## Validade, reservas e recuperação

- Proposta de piloto: até **15 minutos para iniciar** e **3 minutos de execução**,
  sempre dentro do limite absoluto do commit. O Agent recusa se o tempo restante
  não comportar o limite de execução e encerramento. O relógio usa a última hora do
  Portal autenticada e o avanço monotônico local. Reinício do Windows ou suspensão
  que torne essa referência incerta exige nova confirmação online antes de iniciar.
  A autorização tem validade máxima de 18 minutos da emissão até o fim.
- As reservas do Portal usam as mesmas chaves do despacho normal, inclusive para
  agendamentos, novas tentativas e modo direto. O Portal impede duas autorizações para
  o mesmo trabalho. O Agent também respeita a capacidade local e a exclusividade
  da máquina para automação de tela.
- O host de sessão deve aplicar o limite absoluto à árvore, inclusive na retomada.
  Se faltar contato no vencimento, o Portal conserva a reserva até obter confirmação
  de encerramento, de inutilização definitiva do pedido ou de isolamento da máquina
  por um operador. A expiração sozinha não habilita novo despacho.
- O Agent serializa consumo e revogação e grava ambos em disco. O consumo é único
  por autorização e por tentativa. Se houver queda entre o consumo e a confirmação
  de lançamento, a autorização permanece consumida. O Agent verifica o encerramento
  da árvore na recuperação e sincroniza a observação, sem relançar.
- A revogação só produz efeito local quando chega ao Agent. A máquina persiste a
  sequência antes de aceitar novos inícios. Se a revogação chegar depois de consumir,
  o núcleo solicita parada. Enquanto estiver offline, a concessão existente pode
  continuar válida até seu prazo. O Portal conserva a reserva até confirmação.
- Na reconexão, consultar revogações e reconciliar autorizações e tentativas antes de
  oferecer novos inícios. O Portal confere se uma instância nova é sucessora autenticada
  da mesma máquina antes de receber observações da instância anterior. Deduplicar pelo
  ID da mensagem e pela sequência da autorização e tentativa. Os eventos atrasados são
  associados à tentativa original, preservando o estado terminal oficial e os recursos
  de tentativas posteriores.

## Casos de falha e testes propostos

| Cenário | Resultado esperado |
| --- | --- |
| Portal cai após o preparo dos dois exemplos | O operador autorizado inicia com a entrada fixada. O Portal recebe os mesmos IDs após a reconexão. |
| SID, operador, máquina, assinatura ou chave divergente | Recusa antes do consumo e do lançamento. |
| Autorização vencida, relógio retrocedido ou lease insuficiente | Recusa e pedido de nova confirmação online. |
| Dois cliques, consoles concorrentes e commit repetido | Um consumo e uma árvore. As respostas repetidas referenciam a tentativa original. |
| Reinício antes do consumo, depois do consumo ou logo após lançar | Só a autorização ainda não consumida pode ser usada com referência de tempo válida. Se consumida, reconciliar sem duplicar. |
| Revogação simultânea ao início e revogação recebida durante execução | Se persistida primeiro, nenhum lançamento. Se o consumo ocorrer primeiro, a árvore é parada e o desfecho é confirmado. |
| Pacote alterado, runtime ausente ou capacidade ocupada | Recusa local com motivo. Dependências continuam sendo preparadas enquanto conectado. |
| Segunda máquina tenta assumir o mesmo item | Despacho bloqueado durante a reserva e após o vencimento se faltar confirmação de encerramento. |
| Reenvio, sequência fora de ordem e tentativa oficial já encerrada | Um único registro oficial. Eventos tardios permanecem vinculados à tentativa original. |
| Suspensão perto do prazo e retomada offline | Nenhum novo início enquanto o relógio for incerto. Encerramento confirmado antes de liberar a reserva. |
