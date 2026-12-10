# Agents

O Agent é o Portal Biason, o programa que roda em cada máquina executora e recebe trabalho do Portal. Esta tela lista os Agents com a conexão, a identidade e a versão de cada um; o detalhe mostra o que serve para acompanhar a máquina: o estado, a versão, as automações da máquina, a identidade e as últimas conexões. As versões do Portal Biason e os anéis de atualização abrem pelo botão **Versões**. A entrada de um Agent novo (pedido de cadastro, código de conferência, aprovação) e a quarentena e a revogação ficam na tela [Máquinas](maquinas.md).

## O que aparece

Lista (`/workers`), atualizada a cada 5 s:

- **Versões** (botão no topo, ao lado do título): abre o painel **Versões do Portal Biason** (relê a cada 30 s; Esc ou
  o X fecham). Nele, a versão que cada anel recebe agora ("Piloto: 0.3.0", "Todas as máquinas: 0.2.0", ou "nenhuma") e
  as versões que vêm no projeto (`agent/versoes/`), da mais nova para a mais antiga. Cada versão mostra a situação
  (**No piloto**, **Em todas**, **Pausada**, **Recusada**), quando foi publicada, o commit (7 letras) e quantas máquinas
  rodam ela. Embaixo, só o que explica a situação:
  - no piloto: "Vai para todas em 20 h se nada der errado." (24 h no piloto, com pelo menos uma máquina já nela);
  - pausada: o motivo da pausa;
  - recusada: o porquê em palavras (ex.: "A assinatura não confere."). Recusada não vai a nenhuma máquina.
  Ficam à vista as 3 mais novas e as dos anéis; as outras, atrás de **Ver versões anteriores**. Sem versão no projeto,
  só dentro do painel: "Nenhuma versão publicada no projeto." e que elas saem de `agent\build\montar.ps1 -Publicar`.
- **Instalador do Portal Biason (o Agent)**: o instalador que vem no projeto (`agent/instalador/`): versão, tamanho, quando foi
  montado, o Portal para onde ele aponta e o SHA-256, com **Baixar o instalador**. Ninguém envia arquivo pelo
  Portal: quem monta o Agent gera o instalador com `agent\build\montar.ps1 -ParaOProjeto`. Sem instalador no
  projeto: "O projeto ainda não tem o instalador do Agent." e como gerar.
- **Busca** por nome, hostname ou id. Atrás de **Filtros**: conexão (Online, Conectando, Atrasado, Desconectado, Offline), situação (Habilitado, Drenando, Manutenção, Atualizando, Desabilitado) e identidade (Aprovado, Em quarentena, Revogado). A busca e os filtros ficam no endereço da página.
- **Um cartão por Agent** (aprovados primeiro, depois em quarentena, depois revogados; dentro de cada grupo, por nome):
  - nome e hostname (clicar abre o detalhe);
  - para o aprovado, a conexão (Online, Offline...) e a situação só quando não está Habilitado (ex.: **Desabilitado**);
    **Em quarentena** ou **Revogado** quando a identidade não está aprovada; o selo **TPM (declarado)** ou
    **Identidade fraca**;
  - a versão do Portal Biason ("Portal Biason 0.2.0"); quando a máquina está trocando, "Portal Biason 0.2.0 → 0.3.0 ·
    Baixando", com o passo da troca e o motivo quando voltou para a anterior ou falhou (lido de `GET /agents/versoes`;
    sem ele, a versão que o Agent informou);
  - "Visto há ..." ("Ainda não conectou" antes da primeira conexão).

  O revogado aparece apagado e, para quem gerencia Máquinas, com **Apagar**. Os Agents do registro antigo aparecem como
  **Revogado**.
- Sem nenhum Agent: "Nenhum Agent ainda", com o caminho (baixar o instalador e instalar; aprovar em Máquinas) e o botão **Ir para Máquinas**.

Detalhe (`/workers/[id]`), numa página só, sem abas; o Agent relê a cada 5 s:

- **Topo**: o nome do Agent, o hostname, a conexão (Online, Offline...), a situação quando não está Habilitado, os selos
  da identidade, "último sinal há …" e, conectado, "conectado desde …". Os botões que o papel permite: **Desabilitar**
  ou **Habilitar** (Agent aprovado) e **Apagar** (Agent revogado). Embaixo, uma linha: "Quarentena e Revogar ficam em
  Máquinas."; em quarentena ou revogado, ela diz por que ele não conecta (revogado: na janela do Portal Biason da
  máquina, **Pedir cadastro de novo** e aprovar o código novo em Máquinas); desabilitado, que ele espera alguém
  clicar em **Habilitar**.
- **Versão**: a versão do Portal Biason (`0.2.0 → 0.3.0` enquanto troca), o passo da troca (Em dia, Baixando,
  Conferindo a assinatura, Preparando, Esperando a máquina ficar livre, Trocando de versão, Em observação, Voltou para a
  anterior, Falhou; com o motivo quando há, ex.: "Voltou para a anterior: a versão nova caiu ao subir"; em observação,
  o Portal manda o eco preso à máquina como auto-teste, se ele estiver publicado e assinado, e a execução aparece na
  Fila e no Histórico com origem "auto_teste"; o eco que falha faz a máquina voltar para a anterior) e o anel da
  máquina (**Piloto** ou **Todas**), que muda ao editar a máquina em Máquinas. **Ver as versões** abre o mesmo painel da
  lista. No revogado, só a última versão informada.
- **Automações nesta máquina** (relê a cada minuto): cada automação ligada à máquina, com a situação (Aprovada,
  Aguardando aprovação, Em quarentena); o nome leva à página da automação. Sem nenhuma: "Nenhuma automação nesta máquina
  ainda." Hoje são as automações em modo direto inscritas na máquina. Só aparece para quem gerencia Máquinas; some se o
  Portal recusar a leitura (403) e no Agent revogado.
- **Identidade**: a situação (Aprovado, Em quarentena, Revogado) com as datas e o motivo, a chave da máquina
  (**TPM (declarado)**: a chave não sai da máquina; **Identidade fraca**: chave em software, pode ser copiada) e a
  máquina.
- **Últimas conexões** (relê a cada 15 s): as 5 mais recentes, com início → fim (ou "conectado agora"), a versão do
  Portal Biason e, quando explica, o motivo do fim ("trocada por uma conexão nova", "a sessão venceu"). As outras atrás
  de **Ver todas (N)**.

Estados que aparecem nos selos:

| Dimensão | Valores |
|---|---|
| Identidade | Aprovado, Em quarentena, Revogado |
| Chave da máquina | TPM (declarado), Identidade fraca |
| Conexão | Online, Conectando, Atrasado, Desconectado, Offline |
| Situação | Habilitado, Drenando, Manutenção, Atualizando, Desabilitado |

## O que dá para fazer

Na lista:

- **Baixar o instalador**: o `PortalBiasonSetup-<versão>.exe` atual (o mesmo de **Baixar o Portal Biason**, em Máquinas).
- No painel **Versões**:
  - **Promover para todas** (versão no piloto ou pausada; confirmação): a versão vai agora para todas as máquinas, sem
    esperar as 24 h do piloto; se estava pausada, sai da pausa. Cada máquina troca quando ficar livre.
  - **Pausar** (versão no piloto ou em todas; confirmação com motivo opcional, até 300 caracteres): a versão sai dos dois
    anéis e cada anel volta para a anterior. Máquina que já está nela continua nela: o Portal nunca manda voltar de
    versão. O Portal também pausa sozinho na primeira vez que uma máquina conta que voltou para a anterior.
  - **Retomar** (versão pausada; confirmação): volta ao piloto e as 24 h recomeçam.
  - Nas três, a tela usa a resposta do Portal na hora; erro aparece na janela, sem fechar. Com a confirmação aberta, o
    Esc fecha só ela.
- **Apagar** (só Agent revogado; confirmação): a janela diz que ele some das telas de Agents e Máquinas, que o
  histórico das execuções e a auditoria ficam, e que a chave daquela máquina não pode pedir cadastro de novo (para usar
  a máquina, **Pedir cadastro de novo** na janela do Portal Biason dela: sai uma chave nova, com um código novo para
  aprovar em Máquinas). Depois, o cartão sai da lista.

No detalhe (cada ação pede confirmação, diz o que acontece e gera um evento na auditoria):

- **Desabilitar** (motivo opcional): o Agent para de receber trabalho e a conexão dele **cai na hora**; ele fica
  `offline`. Para voltar, **Habilitar**.
- **Habilitar**: volta a conectar e a receber trabalho na mesma máquina.
- **Apagar** (só revogado): o mesmo da lista; depois, volta para a lista.
- **Ver as versões**: abre o painel das versões.

Drenar, Manutenção, Retomar, Diagnóstico, Recarregar capacidades e a Configuração saíram da tela (30/11/2026), com as
abas Capacidade, Capacidades, Histórico e Configuração e os dados brutos. As rotas continuam no backend.

Aprovar um pedido de cadastro, recusar, pôr em quarentena, aprovar de novo e revogar ficam na tela [Máquinas](maquinas.md).

O Portal só oferece execuções a Agents com identidade **Aprovada**, **Habilitados** e ligados a uma máquina; Drenando, Manutenção, Atualizando, Desabilitado, em quarentena, revogado ou sem máquina ficam de fora da seleção.

## Como um Agent se liga ao Portal

1. **Instalação**: o instalador recebe só o endereço do Portal. Na primeira partida, o Agent gera um par de chaves ECDSA P-256 (no TPM, quando a máquina tem; sem TPM, em software, e o Portal marca **identidade fraca**) e calcula o **código de conferência** a partir da chave pública: 10 letras e números (A–Z, 2–7) no formato `XXXXX-XXXXX`, que ele mostra na tela da máquina.
2. **Pedido de cadastro**: o Agent chama `POST /api/v1/agent-gateway/enrollment` com o nome da máquina, hostname, chave pública, versão, se tem TPM, o id da instalação e o código. O Portal recalcula o código pela chave (diferente: 422) e guarda um **pedido pendente**, que vence em 7 dias. A mesma chave com pedido pendente recebe o mesmo pedido de volta. Chave de Agent já cadastrado, mesmo revogado, é recusada. Há limites: 5 pedidos novos por IP por hora e no máximo `agent.max_pending` pedidos esperando (Governança > Limites); acima disso, 429. O pedido não dá acesso a nada.
3. **Aprovação em Máquinas**: quem gerencia máquinas vê o pedido com o código, **digita o código que lê na máquina** (o Portal confere; errado: 422), escolhe uma máquina sem Agent ou cria uma nova, diz se é dedicada ou PC de funcionário e aprova. Aqui o Agent fica ligado à máquina (`agents.machine_id`) e conta no limite "Agents cadastrados" (`agent.max_registered`). Também é possível recusar.
4. **Desafio e sessão curta**: a cada conexão o Agent pede um desafio (`POST /api/v1/agent-gateway/session/challenge`, vale 60 s e só uma vez), assina com a chave da máquina e troca por uma sessão em `POST /api/v1/agent-gateway/session`. Enquanto o pedido espera, a resposta é `pending` sem token; aprovado, vem um token de sessão `ast_…` que vale **10 minutos** (o Agent renova antes de vencer pelo mesmo caminho); recusado, em quarentena ou revogado, a resposta diz o estado e não traz token. Assinatura errada ou desafio repetido: 401. Não existe credencial que nunca vence.
5. **Conexão**: o Agent abre um WebSocket de saída para `/api/v1/agent-gateway/connect` com `Authorization: Bearer ast_…`; o Portal confere a sessão **antes** de aceitar. O handshake (`agent.connect`) tem de trazer o mesmo Agent e a mesma instância da sessão. O Portal negocia o protocolo, registra a instância e responde `agent.connected`. Toda mensagem tem o envelope com `protocol_version`, `message_id`, `message_type`, `sent_at`, `agent_id`, `agent_instance_id` e `payload`. Os comandos pendentes (configuração, diagnóstico, atualização, ofertas de execução) descem pelo mesmo canal.
6. **Heartbeat**: o Agent manda `agent.heartbeat` no intervalo configurado, com recursos e capacidade. Cada heartbeat deixa o Agent `online` e atualiza saúde, ocupação e pools. Uma tarefa interna do Portal roda a cada 60 s e marca `stale` ou `offline` quem passou dos timers sem heartbeat.
7. **Corte na hora**: quarentena, revogação e desabilitar avisam a conexão aberta, que também relê a identidade a cada 5 s; o Portal manda `portal.disconnect` e fecha. Sessão vencida sem uma nova da mesma instância também fecha (`session_expired`). Se o Portal vê a mesma identidade alternando entre duas instâncias (A, B e A de novo em 30 minutos, típico de disco copiado), põe o Agent em quarentena sozinho e registra na auditoria.

O registro antigo saiu: tokens de registro (`reg_`), credencial permanente (`acp_`), `POST /agents/register`, as rotas HTTP de compatibilidade (`/agents:register`, heartbeat e `events:batch` por HTTP, WebSocket `/agents/ws`), a aba Credenciais e a criação de Agent por `POST/PUT /workers`. Os Agents antigos ficaram como histórico, revogados.

**Modo agente x modo direto**: no modo agente, a automação fala só com o Agent local (por um named pipe aberto pelo Agent para aquela tentativa) e o Agent leva tudo ao Portal. No modo direto, não há Agent: a própria automação se inscreve no Portal com um código de uso único, fica pendente até alguém aprovar e escolher a máquina (na aba Técnico da automação, em "Onde roda") e busca seus jobs em `/api/v1/direto/...`. Nos dois modos só a máquina abre conexão, nunca recebe; e os eventos da automação seguem o mesmo contrato. Automações diretas não aparecem nesta tela.

## Quem pode

- A tela abre para quem tem a funcionalidade **agents** em ver ou gerenciar (admin sempre).
- **Ver** (`agents.ver`) dá `agent.read`: lista, detalhe e o painel Versões, sem botões de ação.
- **Gerenciar** (`agents.gerenciar`) dá `agent.manage`, `agent.update`, `agent.disable` e `agent.diagnose`. Cada botão só aparece com a permissão dele, e o backend confere de novo em cada rota:
  - `agent.manage`: Habilitar;
  - `agent.disable`: Desabilitar;
  - `agent.diagnose` e `agent.update`: hoje sem botão. A versão vem do anel da máquina; a rota antiga `/update` continua no backend, mas o Agent novo recusa o comando.
- A lista (`GET /agents`) também abre com `runtime.read`, para a tela Runtimes.
- **Apagar** (Agent revogado) e **Automações nesta máquina** exigem `maquinas.gerenciar`.
- Aprovar, recusar, quarentena, aprovar de novo e revogar exigem `maquinas.gerenciar` e ficam em Máquinas.
- Baixar o instalador: quem vê Agents (`agent.read`) ou gerencia Máquinas.
- Versões do Portal Biason (o botão **Versões**, a versão no cartão e no detalhe): vê quem vê Agents (`agent.read`) ou gerencia Máquinas. **Promover**, **Pausar** e **Retomar** só com `maquinas.gerenciar`; quem só vê Agents vê o painel sem botões.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/workers/page.tsx` (título e o botão Versões), `frontend/src/app/(dashboard)/workers/[id]/page.tsx`, `frontend/src/components/agents/agents-manager.tsx` (lista, filtros, cartão, Apagar), `agent-detail.tsx` (detalhe numa página: topo com Desabilitar/Habilitar/Apagar, Versão, Automações nesta máquina, Identidade, Últimas conexões), `apagar-agent.tsx` (confirmação de Apagar), `agent-status-badges.tsx` (`IdentidadeBadges`); `frontend/src/lib/agent-api.ts` (`apagarAgent`, `disableAgent`, `enableAgent`), `frontend/src/lib/status.ts` (`agentIdentidadeMeta`, `identidadeMeta`, `trocaDeVersaoMeta`, `automacaoNaMaquinaMeta`, `corDoTom`), `frontend/src/types/agent.ts`.
- API:
  - `GET /agents/instalador` — o instalador do projeto (versão, tamanho, SHA-256, Portal);
    `GET /agents/instalador/arquivo` — baixa (confere o SHA-256 com o `instalador.json`; 409 se não bater;
    auditado). `agent.read` ou `maquinas.gerenciar`. Lê de `agent/instalador/` (ou `AGENT_INSTALADOR_DIR`).
    Tela: `frontend/src/components/agents/instalador-do-agent.tsx` (`InstaladorNoPortal`).
  - `GET /agents/versoes` — versões do projeto (válidas ou recusadas, com o código), a versão de cada anel (`aneis`), o
    piso e cada máquina (anel, versão atual, desejada e andamento da troca). `maquinas.gerenciar` ou `agent.read`.
    Versão nova no projeto entra no piloto ao ser vista.
  - `POST /agents/versoes/{versao}/pausar` (`{motivo?}`), `/retomar`, `/promover` — `maquinas.gerenciar`; devolvem o
    mesmo do GET; 404 versão fora do projeto ou recusada. Auditados (`agent.versao.pausada`, `agent.versao.retomada`,
    `agent.versao.promovida`). Tela: `frontend/src/components/agents/versoes-do-agent.tsx` (`BotaoDasVersoes` e o painel),
    `frontend/src/lib/versoes-do-agent.ts` (tipos, textos das recusas e do andamento, chamadas) e
    `frontend/src/lib/status.ts` (`versaoDoAgentMeta`, `trocaDeVersaoMeta`).
    A lista e o detalhe também leem daqui a versão de cada máquina (`maquinas[]` por `maquina_id`: `anel`, `atual`,
    `desejada`, `andamento`).
  - `GET /agents` — lista (`agent.read` ou `runtime.read`). `GET /agents/{id}` — um Agent, com `machine_id`, `identity_status`, `identity_strength` e `identidade` (`aprovado_em`, `em_quarentena_desde`, `revogado_em`, `motivo`, `maquina_nome`, `maquina_id`); 404 para o apagado.
  - `GET /agents/{id}/instances` — Últimas conexões (`agent.read`): início, conexão, fim, motivo do fim e versão de cada processo do Agent, da mais nova para a mais antiga.
  - `GET /maquinas/{id}/vinculos` — Automações nesta máquina (`automacoes`: `automation_id`, `automacao`, `situacao`); `maquinas.gerenciar`, 403 nos outros (a seção some).
  - `DELETE /agents/{id}` — apaga o Agent **revogado** (`maquinas.gerenciar`): 200 `{"agent_id", "apagado": true}`; 409 se não está revogado (revogue em Máquinas antes); 404 se não existe ou já foi apagado. Auditado (`agent.apagado`). Ele sai de `GET /agents`, `GET /workers` e `GET /maquinas` (o `agent` da máquina vira `null`); o histórico e a auditoria ficam e a chave daquela máquina continua recusada num cadastro novo.
  - `POST /agents/{id}/enable` (`agent.manage`) e `/disable` (`agent.disable`, derruba a conexão; corpo `{reason?}`) — estado administrativo.
  - Sem tela (continuam no backend): `GET /agents/{id}/capacity`, `/capabilities`, `/history`; `POST /agents/{id}/drain`, `/resume`, `/maintenance` (`agent.manage`), `/diagnostics`, `/capabilities/refresh` (`agent.diagnose`), `/update` (`agent.update`; o Agent novo recusa); `PATCH /agents/{id}` (configuração, `agent.manage`; fora do contrato `contracts/messages/portal-to-agent/agent-configuration-update.schema.json`: 422). `GET /workers/installer-config` também não é mais lido pela tela.
  - Do lado do Agent (sem login de pessoa): `POST /api/v1/agent-gateway/enrollment`, `POST /api/v1/agent-gateway/session/challenge`, `POST /api/v1/agent-gateway/session` e o WebSocket `/api/v1/agent-gateway/connect`.
  - Cadastro e identidade (tela Máquinas): ver [maquinas.md](maquinas.md).
- Regras no backend:
  - `backend/modules/fleet/api/routes.py` (rotas e permissões por papel)
  - `backend/modules/fleet/api/cadastro_agents.py` e `backend/modules/fleet/application/use_cases/cadastro_agent.py` (pedido, aprovação, desafio, sessão, quarentena, revogar)
  - `backend/modules/fleet/domain/identidade.py` (código de conferência, mensagem assinada, validades, transições)
  - `backend/modules/fleet/application/use_cases/administration.py` (habilitar, drenar, manutenção, configuração)
  - `backend/modules/fleet/application/use_cases/commands.py` (diagnóstico, capacidades, atualização)
  - `backend/modules/fleet/api/versoes_do_agent.py`, `backend/modules/fleet/application/use_cases/versoes_do_agent.py` e
    `backend/modules/fleet/domain/versoes_do_agent.py` (versões do projeto, anéis, promoção em 24 h, pausa, piso)
  - `backend/modules/fleet/application/use_cases/presence.py` (heartbeat e detecção de `stale`/`offline`)
  - `backend/modules/fleet/domain/configuration.py`, `backend/modules/fleet/domain/states.py`
  - `backend/gateway/agent_gateway/` (`cadastro.py`: pedido, desafio e sessão; `authentication.py`: sessão do Agent; WebSocket, envelope, entrega de comandos)
  - `contracts/enrollment/v1/` (contratos do cadastro e da sessão)
  - `backend/workers/tasks/housekeeping_tasks.py` e `backend/workers/celery_app.py` (tarefa de presença a cada 60 s)
  - `backend/modules/dispatch/application/use_cases/scheduler.py` (só Agent aprovado e Habilitado recebe oferta)
- Testes de tela: `frontend/e2e/agents-enxuto.spec.ts` (lista sem endereço e sem barras de pool; Versões; Apagar o
  revogado; quem só vê; Máquinas só com o botão de baixar; detalhe com Versão, Automações nesta máquina, Identidade e
  Últimas conexões; Desabilitar e Habilitar; 403 nas automações), `frontend/e2e/agents-cadastro.spec.ts` (tela Agents
  sem o registro antigo; botões por permissão), `frontend/e2e/versoes-do-agent.spec.ts` (painel das versões e anéis;
  Promover, Pausar e Retomar; quem só vê; versão no detalhe) e `frontend/e2e/instalador-do-agent.spec.ts`.
