# Agents

O Agent é o programa que roda em cada máquina executora e recebe trabalho do Portal. Esta tela lista os Agents, mostra a conexão, a identidade e a capacidade de cada um e permite pausar, desabilitar, diagnosticar e configurar. Também mostra as versões do Portal Biason (o Agent) e os anéis de atualização. A entrada de um Agent novo (pedido de cadastro, código de conferência, aprovação) e a quarentena e a revogação ficam na tela [Máquinas](maquinas.md).

## O que aparece

Lista (`/workers`), atualizada a cada 5 s:

- **Endereço do Portal para instalar o Agent**, com o botão **Copiar endereço**. É só isso que o instalador precisa: não há token nem credencial para levar à máquina. O texto lembra que o pedido de cadastro aparece em Máquinas.
- **Instalador do Portal Biason (o Agent)**: o instalador que vem no projeto (`agent/instalador/`): versão, tamanho, quando foi
  montado, o Portal para onde ele aponta e o SHA-256, com **Baixar o instalador**. Ninguém envia arquivo pelo
  Portal: quem monta o Agent gera o instalador com `agent\build\montar.ps1 -ParaOProjeto`. Sem instalador no
  projeto: "O projeto ainda não tem o instalador do Agent." e como gerar.
- **Versões do Portal Biason** (relê a cada 30 s): a versão que cada anel recebe agora ("Piloto: 0.3.0", "Todas as
  máquinas: 0.2.0", ou "nenhuma") e as versões que vêm no projeto (`agent/versoes/`), da mais nova para a mais antiga.
  Cada versão mostra a situação (**No piloto**, **Em todas**, **Pausada**, **Recusada**), quando foi publicada, o commit
  (7 letras) e quantas máquinas rodam ela. Embaixo, só o que explica a situação:
  - no piloto: "Vai para todas em 20 h se nada der errado." (24 h no piloto, com pelo menos uma máquina já nela);
  - pausada: o motivo da pausa;
  - recusada: o porquê em palavras (ex.: "A assinatura não confere."). Recusada não vai a nenhuma máquina.
  Ficam à vista as 3 mais novas e as dos anéis; as outras, atrás de **Ver versões anteriores**. Sem versão no projeto:
  "Nenhuma versão publicada no projeto." e que elas saem de `agent\build\montar.ps1 -Publicar`.
- **Busca** por nome, hostname ou id. Atrás de **Filtros**: conexão (Online, Conectando, Atrasado, Desconectado, Offline), situação (Habilitado, Drenando, Manutenção, Atualizando, Desabilitado) e identidade (Aprovado, Em quarentena, Revogado). A busca e os filtros ficam no endereço da página.
- **Um cartão por Agent** (aprovados primeiro, depois em quarentena, depois revogados; dentro de cada grupo, por nome): nome e hostname (clicar abre o detalhe); para o aprovado, selos de conexão e situação, saúde (só quando não está **Saudável**) e ocupação (só quando não está **Ocioso**); **Em quarentena** ou **Revogado** quando a identidade não está aprovada; o selo **TPM (declarado)** ou **Identidade fraca**; o aviso "Sem máquina: não recebe trabalho" para um aprovado cuja máquina foi apagada; barra de uso por pool (**Interativo**, **Segundo plano**, **Navegador**: em uso + reservado / total efetivo, vermelha quando cheia); "Visto há ..."; versão do Agent e, se diferente, a versão desejada (`1.2.0 → 1.3.0`). O revogado aparece apagado. Os Agents do registro antigo aparecem como **Revogado**.
- Sem nenhum Agent: "Nenhum Agent ainda", com o caminho (instalar com o endereço do Portal, aprovar em Máquinas) e o botão **Ir para Máquinas**.

Detalhe (`/workers/[id]`), atualizado a cada 5 s:

- **Barra de estado e ações** no topo: selos (conexão, situação, saúde, ocupação e identidade) e os botões que o papel da pessoa permite (ver "Quem pode"). Sem nenhum botão: "Só leitura: o seu papel não altera Agents." Em quarentena ou revogado, os botões somem e a barra diz por quê.
- **Visão geral**: hostname, Agent ID, versão atual e desejada, protocolo, último heartbeat, criado e atualizado em; sessão interativa (estado, disponível, bloqueada, usuário), quando o Agent informa; dados brutos em JSON. Ao lado:
  - **Identidade**: situação (Aprovado, Em quarentena, Revogado), a chave da máquina (**TPM (declarado)**: a chave não sai da máquina; **Identidade fraca**: chave em software, pode ser copiada) e a máquina ligada (ou "Sem máquina: não recebe trabalho"). Lembra que aprovar, pôr em quarentena e revogar ficam em Máquinas.
  - **Recursos**: CPU, memória, disco livre.
- **Capacidade**: por pool, uso, livres, total recomendado pelo Agent, teto do administrador e quando foi observado; último retrato de recursos (CPU, memória disponível, disco livre, processos).
- **Capacidades**: o que o Agent informou que tem (ex.: `browser.chrome`), com status (`available`, `degraded`, `unavailable`) e versão.
- **Histórico**: instâncias do processo do Agent (ativa ou encerrada, versão, início, motivo do encerramento) e diagnósticos pedidos (status, resumo, erro).
- **Configuração** (só para quem altera Agents, ver abaixo).
- **Versão do Portal Biason**: a versão atual e uma nota: a versão vem do anel da máquina (Piloto ou Todas), escolhido em Máquinas ao editar a máquina; as versões e os anéis ficam em Agents › Versões do Portal Biason. Não há mais pedido de versão por Agent.

Estados que aparecem nos selos:

| Dimensão | Valores |
|---|---|
| Identidade | Aprovado, Em quarentena, Revogado |
| Chave da máquina | TPM (declarado), Identidade fraca |
| Conexão | Online, Conectando, Atrasado, Desconectado, Offline |
| Situação | Habilitado, Drenando, Manutenção, Atualizando, Desabilitado |
| Saúde | Saudável, Degradado, Erro |
| Ocupação | Ocioso, Ocupado, Saturado |

## O que dá para fazer

Na lista:

- **Copiar endereço**: copia o endereço do Portal, que vai no instalador do Agent.
- **Baixar o instalador**: o `PortalBiasonSetup-<versão>.exe` atual (o mesmo botão de Máquinas).
- **Promover para todas** (versão no piloto ou pausada; confirmação): a versão vai agora para todas as máquinas, sem
  esperar as 24 h do piloto; se estava pausada, sai da pausa. Cada máquina troca quando ficar livre.
- **Pausar** (versão no piloto ou em todas; confirmação com motivo opcional, até 300 caracteres): a versão sai dos dois
  anéis e cada anel volta para a anterior. Máquina que já está nela continua nela: o Portal nunca manda voltar de
  versão. O Portal também pausa sozinho na primeira vez que uma máquina conta que voltou para a anterior.
- **Retomar** (versão pausada; confirmação): volta ao piloto e as 24 h recomeçam.
- Nas três, a tela usa a resposta do Portal na hora; erro aparece na janela, sem fechar.

No detalhe (cada ação pede confirmação quando indicado e gera um evento na auditoria):

- **Desabilitar** (confirmação e motivo opcional): o Agent para de receber trabalho e a conexão dele **cai na hora**; ele fica `offline`. Para voltar, **Habilitar**.
- **Drenar** (só quando Habilitado; confirmação): para de receber trabalho novo, mas termina o que está em andamento.
- **Manutenção** / **Sair da manutenção** (confirmação): para de receber trabalho até sair. Não vale para Agent desabilitado.
- **Retomar** (quando Drenando ou em Manutenção): volta a Habilitado.
- **Diagnóstico**: manda o comando de diagnóstico ao Agent (expira em 1 h), só com um motivo opcional (até 200 caracteres); o Portal não manda instruções livres ao Agent. O resultado aparece na aba Histórico.
- **Recarregar capacidades**: pede ao Agent que informe de novo as capacidades (expira em 1 h).
- **Configuração** > **Salvar configuração**: só as seções marcadas como "Será alterado" são enviadas; o Agent recebe a nova configuração por comando.
  - Timers de presença: heartbeat (mínimo 5 s), "instável após" e "offline após". Cada um tem de ser maior que o anterior.
  - Pools habilitados e teto do administrador por pool (em branco = sem teto).
  - Restrições: capacidades permitidas (allowlist, separadas por vírgula) e restrições adicionais em JSON.
  - A tela não lê a configuração atual (não há rota de leitura): os campos começam com os valores padrão (30/90/180 s, todos os pools). Campo enviado vazio mantém o valor já salvo, então não dá para limpar uma allowlist pela tela.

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

**Modo agente x modo direto**: no modo agente, a automação fala só com o Agent local (por um named pipe aberto pelo Agent para aquela tentativa) e o Agent leva tudo ao Portal. No modo direto, não há Agent: a própria automação se inscreve no Portal com um código de uso único, fica pendente até alguém aprovar e escolher a máquina (na tela Máquinas) e busca seus jobs em `/api/v1/direto/...`. Nos dois modos só a máquina abre conexão, nunca recebe; e os eventos da automação seguem o mesmo contrato. Automações diretas não aparecem nesta tela.

## Quem pode

- A tela abre para quem tem a funcionalidade **agents** em ver ou gerenciar (admin sempre).
- **Ver** (`agents.ver`) dá `agent.read`: lista, detalhe e as abas de leitura, sem botões de ação.
- **Gerenciar** (`agents.gerenciar`) dá `agent.manage`, `agent.update`, `agent.disable` e `agent.diagnose`. Cada botão só aparece com a permissão dele, e o backend confere de novo em cada rota:
  - `agent.manage`: Habilitar, Drenar, Retomar, Manutenção e a aba Configuração;
  - `agent.disable`: Desabilitar;
  - `agent.diagnose`: Diagnóstico e Recarregar capacidades;
  - `agent.update`: hoje sem botão. A versão vem do anel da máquina; a rota antiga `/update` continua no backend, mas o Agent novo recusa o comando.
- A lista (`GET /agents`) também abre com `runtime.read`, para a tela Runtimes.
- Aprovar, recusar, quarentena, aprovar de novo e revogar exigem `maquinas.gerenciar` e ficam em Máquinas.
- Baixar o instalador: quem vê Agents (`agent.read`) ou gerencia Máquinas.
- Versões do Portal Biason: vê quem vê Agents (`agent.read`) ou gerencia Máquinas. **Promover**, **Pausar** e **Retomar** só com `maquinas.gerenciar`; quem só vê Agents vê o cartão sem botões.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/workers/page.tsx`, `frontend/src/app/(dashboard)/workers/[id]/page.tsx`, `frontend/src/components/agents/agents-manager.tsx` (lista, endereço do Portal, filtros), `agent-detail.tsx` (barra de ações por permissão, bloco Identidade), `agent-configuration-panel.tsx`, `agent-status-badges.tsx` (`IdentidadeBadges`); `frontend/src/lib/agent-api.ts`, `frontend/src/lib/agent-policies.ts`, `frontend/src/lib/status.ts` (`agentIdentidadeMeta`, `identidadeMeta`), `frontend/src/types/agent.ts`.
- API:
  - `GET /workers/installer-config` — endereço do Portal (a tela mostra `central_api_url` sem o `/api` do fim).
  - `GET /agents/instalador` — o instalador do projeto (versão, tamanho, SHA-256, Portal);
    `GET /agents/instalador/arquivo` — baixa (confere o SHA-256 com o `instalador.json`; 409 se não bater;
    auditado). `agent.read` ou `maquinas.gerenciar`. Lê de `agent/instalador/` (ou `AGENT_INSTALADOR_DIR`).
    Tela: `frontend/src/components/agents/instalador-do-agent.tsx` (`InstaladorNoPortal`).
  - `GET /agents/versoes` — versões do projeto (válidas ou recusadas, com o código), a versão de cada anel (`aneis`), o
    piso e cada máquina (anel, versão atual, desejada e andamento da troca). `maquinas.gerenciar` ou `agent.read`.
    Versão nova no projeto entra no piloto ao ser vista.
  - `POST /agents/versoes/{versao}/pausar` (`{motivo?}`), `/retomar`, `/promover` — `maquinas.gerenciar`; devolvem o
    mesmo do GET; 404 versão fora do projeto ou recusada. Auditados (`agent.versao.pausada`, `agent.versao.retomada`,
    `agent.versao.promovida`). Tela: `frontend/src/components/agents/versoes-do-agent.tsx` (`VersoesDoPortalBiason`),
    `frontend/src/lib/versoes-do-agent.ts` (tipos, textos das recusas e do andamento, chamadas) e
    `frontend/src/lib/status.ts` (`versaoDoAgentMeta`, `trocaDeVersaoMeta`).
  - `GET /agents` — lista (`agent.read` ou `runtime.read`). `GET /agents/{id}` — um Agent, com `machine_id`, `identity_status` e `identity_strength`.
  - `GET /agents/{id}/capacity`, `GET /agents/{id}/capabilities`, `GET /agents/{id}/history` — abas do detalhe (`agent.read`).
  - `POST /agents/{id}/enable`, `/drain`, `/resume`, `/maintenance` (`agent.manage`); `/disable` (`agent.disable`, derruba a conexão) — estado administrativo.
  - `POST /agents/{id}/diagnostics`, `/capabilities/refresh` (`agent.diagnose`), `/update` (`agent.update`; rota antiga, sem botão na tela: o Agent novo recusa) — comandos ao Agent.
  - `PATCH /agents/{id}` — configuração (`configuration`; `agent.manage`). Configuração fora do contrato (`contracts/messages/portal-to-agent/agent-configuration-update.schema.json`) ou versão que não seja SemVer em `/update` voltam 422.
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
- Testes de tela: `frontend/e2e/agents-cadastro.spec.ts` (tela Agents sem o registro antigo; botões por permissão) e
  `frontend/e2e/versoes-do-agent.spec.ts` (versões e anéis; Promover, Pausar e Retomar; quem só vê; detalhe sem pedido
  de versão).
