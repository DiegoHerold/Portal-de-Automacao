# Agent novo: desenho e plano

Status: **proposta de 26/11/2026, aguardando aprovação.** Nada foi implementado. As decisões marcadas como
"a confirmar" (seção 11) precisam de resposta antes da Fase 1.

Base: o Agent antigo foi apagado em 26/11/2026 a pedido do usuário. Este plano partiu de cinco levantamentos feitos
no mesmo dia: o que o Portal já oferece ao Agent, o Biason Monitor (referência interna, só de ideias), e pesquisa de
boas práticas em atualização segura, execução segura no Windows e produtos parecidos (GitHub Actions runner,
Elastic Agent, Fleet, UiPath, Azure Pipelines agent, Power Automate Desktop).

## 1. O que queremos

1. **O Agent se atualiza sozinho**, sem ninguém ir até a máquina, e volta sozinho para a versão anterior se a nova
   não funcionar.
2. **As automações se atualizam sozinhas**: uma versão nova publicada chega às máquinas certas, primeiro nas de
   teste, depois em todas.
3. **Tudo gerenciado pelo Portal**: o Portal diz o que cada máquina deve ter; a máquina conta o que tem; a tela
   mostra a diferença e o andamento.
4. **Sem comprometer a segurança**: um Portal invadido **não** consegue mandar código para as máquinas. Uma
   automação com defeito não derruba o Agent nem enxerga o que não é dela.

## 2. Regras de segurança (não se negociam)

| # | Regra | Por quê |
|---|---|---|
| S1 | **Duas autoridades.** O Portal decide *o quê, onde e quando*. A **chave de publicação**, que nunca fica no Portal, assina *o que existe*. O Agent só instala ou executa o que tem assinatura válida **e** foi pedido pelo Portal. | É o modelo do Uptane e do Chrome: comprometer só o servidor não basta. O GitHub runner confia só no servidor e é o contraexemplo. |
| S2 | **Menor privilégio.** O serviço roda como `LocalService` com SID próprio, nunca como `LocalSystem`. A automação roda numa conta própria sem admin (`biason-robo`). O que exige admin vai para tarefas SYSTEM de argumento fixo. | O Agent antigo rodava como LocalSystem. No Biason Monitor esse desenho funciona em campo. |
| S3 | **Nada de comando livre.** O Portal só manda mensagens do contrato e chaves de um **catálogo fechado** de ações, compilado no Agent. Nunca script, caminho ou linha de comando. | Um Portal invadido não vira um console remoto. |
| S4 | **Nenhuma porta de entrada.** Só conexões de saída, HTTPS com a CA interna fixada para o endereço do Portal, sem ignorar erro de certificado, com respostas e mensagens limitadas em tamanho. | Regra do usuário e da arquitetura (ADR-018). |
| S5 | **Segredo só na hora e só na memória.** O segredo é pedido depois do `execution.commit` e entregue pelo pipe da execução. Nunca em variável de ambiente, argumento, arquivo ou log. | A linha de comando vai para o log de auditoria do Windows, e o Credential Manager é legível por qualquer processo do mesmo usuário. |
| S6 | **Prints e logs nunca em claro.** Quem grava é o serviço, numa pasta com ACL fechada e cifrada. São apagados quando o Portal confirma o recebimento, e há um prazo máximo local. | Regra do usuário: prints e logs contêm dados de clientes. |
| S7 | **Falha fechada.** Na dúvida (assinatura, versão, hash, identidade), recusa e avisa o Portal com um código fixo. | Recusar uma oferta não é falha da automação (AGENTS.md). |
| S8 | **Queda de energia em qualquer passo não quebra a máquina.** Toda troca é por pasta nova com troca de ponteiro, e todo estado é gravado de forma atômica. | Atualização no campo sem ninguém por perto. |

## 3. Visão geral

```
Portal (Linux, .81)                                      Máquina Windows
┌──────────────────────────────┐   WebSocket (saída)   ┌───────────────────────────────────────────────┐
│ Fleet: máquinas, anéis,      │◄─────────────────────►│ Serviço "Biason Agent" (LocalService)         │
│   estado desejado, versões   │   HTTPS (downloads)    │  ├─ Vigia (estável, instalado pelo MSI)       │
│ Catalog: versões assinadas   │◄──────────────────────│  │    sobe o núcleo, confere a saúde, volta   │
│ Dispatch: oferta→commit      │                        │  │    para a versão anterior se precisar      │
│ Telemetry: eventos, prints   │                        │  └─ Núcleo (versions\<v>\, se atualiza)       │
│ Storage: artefatos assinados │                        │       conexão, cadastro, estado desejado,     │
└──────────────────────────────┘                        │       downloads, verificação, fila local      │
        ▲                                               │                                               │
        │ envia artefato + manifesto assinado           │ Host de sessão (conta biason-robo, no logon)  │
┌───────┴──────────────────────┐                        │  └─ lança cada automação num Job Object       │
│ Publicação (fora do Portal)  │                        │       ⇄ pipe com ACL e token da execução      │
│ CI do GitHub monta e testa;  │                        │                                               │
│ quem publica assina com a    │                        │ Tarefas SYSTEM fixas: aplicar versão do Agent,│
│ chave (YubiKey)              │                        │   manter a conta robô, instalar o MSI         │
└──────────────────────────────┘                        └───────────────────────────────────────────────┘
```

### Peças do Agent

| Peça | Roda como | Muda com que frequência | Papel |
|---|---|---|---|
| **Vigia** (`Biason.Agent.Service`) | Serviço Windows, `LocalService` com SID próprio | Raramente; só pelo MSI | Sobe o núcleo da versão apontada; confere se ele ficou saudável; volta o ponteiro em caso de falha; recebe a recuperação do Windows (5, 15 e 60 s) e o watchdog. |
| **Núcleo** (`Biason.Agent.Core`) | Processo filho do vigia, mesma conta | A cada versão | Conexão e protocolo; cadastro; estado desejado; downloads e verificação; fila local (SQLite); servidor dos pipes das execuções. |
| **Host de sessão** (`Biason.Agent.Session`) | Conta `biason-robo`, iniciado no logon por tarefa agendada | Junto com o núcleo | Lança as automações na sessão interativa do robô, cada uma num Job Object, e informa o núcleo. |
| **Ajudante elevado** (`Biason.Agent.Elevated`) | Tarefas SYSTEM de argumento fixo | Só pelo MSI | Faz o que exige admin: copiar uma versão já verificada para Program Files, criar e manter a conta robô e a senha do auto-logon, aplicar ACLs. Confere a assinatura de novo, por conta própria. |
| **Instalador** (MSI + `BiasonAgentSetup.exe`) | Admin, uma vez | Raramente | Instala o vigia, o ajudante, a raiz de confiança e a primeira versão do núcleo. Não leva identidade nem credencial. |

### Pastas e permissões

| Pasta | Conteúdo | Quem escreve | Quem lê |
|---|---|---|---|
| `Program Files\Biason\Agent\` | vigia, ajudante, raiz de confiança | MSI (Admins/SYSTEM) | todos |
| `Program Files\Biason\Agent\versions\<v>\` | núcleo e host de sessão de cada versão | ajudante elevado | todos |
| `ProgramData\Biason\Agent\estado\` | identidade, fila, ponteiro da versão, estado desejado aplicado | serviço | serviço, SYSTEM, Admins |
| `ProgramData\Biason\Agent\recebidos\` | downloads ainda não verificados | serviço | serviço, SYSTEM, Admins |
| `ProgramData\Biason\Agent\runtimes\<python-v>\`, `navegadores\<v>\` | Python e navegadores do Playwright, verificados | serviço | + robô (leitura e execução) |
| `ProgramData\Biason\Agent\automacoes\<chave>\<versao>\` | código e venv de cada versão, somente leitura | serviço | + robô (leitura e execução) |
| `ProgramData\Biason\Agent\execucoes\<tentativa>\` | pasta de trabalho da execução | serviço cria; robô escreve | serviço, robô |
| `ProgramData\Biason\Agent\artefatos\` | prints e logs cifrados, até o envio | serviço | serviço |
| `ProgramData\Biason\Agent\status\` | `status.json` público, sem segredos | serviço | todos (leitura) |

O MSI cria todas as pastas com ACL explícita e sem herança, e confere o dono antes. Isso evita que alguém
pré-crie a pasta em `ProgramData` e fique com permissão nela.

## 4. Confiança: chaves, assinaturas e versões

### 4.1 Chaves (uma versão enxuta do TUF)

```
Chave raiz (offline, 2 YubiKeys: principal + reserva no cofre)
  └─ assina "quem pode publicar" (declaração de chaves, com validade de 1 ano)
       ├─ chave de publicação do Agent        → assina versões do Agent e do ajudante
       ├─ chave de publicação de automações   → assina pacotes de automação
       └─ chave de publicação de runtimes     → assina Python, uv e navegadores
```

- A **chave raiz** só é usada para trocar ou revogar as chaves de publicação. O Agent já vem com a chave pública
  dela, principal e reserva.
- **Por que chaves separadas:** cada uma tem um estrago diferente se vazar. A de automações roda código como o
  robô; a do Agent roda código como serviço e chega ao ajudante SYSTEM. Separar permite, por exemplo,
  automatizar mais a de automações sem arriscar a do Agent (decisão D2).
- **Trocar uma chave de publicação:** uma declaração nova assinada pela raiz. A rotação é treinada antes de ser
  necessária (Fase 2).
- **Perder as duas YubiKeys da raiz** obriga a reinstalar o MSI em todas as máquinas. A reserva fica no cofre por
  isso.
- O TUF completo (com metadados que expiram e precisam ser reassinados a cada duas semanas) fica de fora. Para cerca
  de 50 máquinas e um Portal só, o custo de operar é alto e o ganho é pequeno. Ver riscos aceitos na seção 10.

### 4.2 Manifesto assinado

Cada artefato (versão do Agent, runtime, navegador, pacote de automação) tem um manifesto JSON canônico assinado
com ECDSA P-256. Ele leva:
- tipo, chave e versão;
- SHA-256 e tamanho de cada arquivo;
- `versao_minima`: abaixo dela, nenhuma máquina aceita a versão (é o piso contra versões antigas);
- data de publicação e id da chave que assinou;
- **no pacote de automação**: o hash do lock de dependências e de cada wheel. Assim ninguém troca código e
  dependências separadamente.

O Agent confere assinatura, tamanho e hash **antes de abrir** qualquer ZIP e confere de novo antes de executar. O
ajudante elevado faz a mesma conferência por conta própria antes de copiar para Program Files.

### 4.3 Versões

- **Não voltar para versão antiga:** o Agent guarda a maior versão já instalada e o piso. Uma ordem do Portal abaixo
  do piso é recusada.
- **Voltar para a anterior é permitido** quando é a última versão boa, que ainda está no disco e já foi verificada.
- **Uma versão ruim se resolve indo para frente:** publica-se uma versão corrigida (maior) ou sobe-se o piso.
- **Versão publicada é imutável.** Republicar o mesmo número com outro conteúdo é recusado (como no Biason Monitor).

### 4.4 Authenticode (assinatura que o Windows reconhece)

É diferente da assinatura de atualização e não a substitui. Proposta para a v1 (decisão D7):
- **Certificado de assinatura de código emitido pela CA interna da Biason**, que todas as máquinas já confiam.
- Assinar MSI, `.exe` e `.dll` do Agent.
- **Certificado comercial OV** só se o antivírus ou o Smart App Control exigirem. Desde 2023 a chave precisa ficar
  em hardware. O Artifact Signing da Microsoft não atende empresas do Brasil.

## 5. Cadastro e identidade da máquina

1. **Instalador único.** O mesmo `BiasonAgentSetup.exe` serve para qualquer máquina. Ele não leva código,
   credencial nem identidade.
2. **Na primeira partida**, o núcleo:
   - gera um par de chaves ECDSA P-256 **no TPM** (Microsoft Platform Crypto Provider), que não sai da máquina;
   - sem TPM, usa a chave em software, e o Portal marca a máquina como **"identidade fraca"**.
3. **Pedido de cadastro:** o núcleo manda nome da máquina, chave pública, versão e um **código de conferência**
   curto, derivado da chave. A entrada é limitada: HTTPS, corpo pequeno, limite por origem e teto de pedidos
   pendentes. Ela não dá acesso a nada.
4. **Em Máquinas**, o pedido aparece como **pendente**. O admin:
   - confere o código, que a máquina também mostra;
   - escolhe ou cria a máquina (é aqui que se grava `agents.machine_id`, que hoje nunca é gravado);
   - aprova ou recusa. Tudo é auditado.
5. **Depois de aprovada**, cada conexão começa com um **desafio assinado** pela chave da máquina, que vira um token
   de sessão curto. É o mesmo mecanismo do modo direto, reaproveitado. Não existe credencial que nunca expira.
6. **Revogar ou pôr em quarentena** pelo Portal corta as sessões na hora.
7. **Clone de disco:**
   - com TPM, a chave não funciona em outra máquina e o clone precisa de cadastro novo;
   - sem TPM, o Portal detecta duas instâncias com a mesma identidade e põe as duas em quarentena.

O registro antigo por token `reg_` (rota pública, Agent nasce habilitado, credencial sem validade) sai.

## 6. Execução segura

### 6.1 Contas e sessão

- **Conta `biason-robo`** por máquina:
  - usuário padrão, sem admin;
  - senha longa e aleatória, criada e trocada pelo ajudante elevado;
  - sem logon pela rede nem por RDP vindo de fora.
- **Máquinas de automação de tela são dedicadas** (decisão D4). O robô entra sozinho no console (auto-logon), sem
  protetor nem bloqueio de tela, com BitLocker ligado e a máquina num local controlado. Com a tela bloqueada, o
  Windows descarta mouse e teclado sintéticos e os prints saem pretos.
- **O host de sessão** inicia no logon do robô (tarefa agendada com token interativo) e lança as automações como o
  próprio robô. O serviço **não** usa `WTSQueryUserToken`, que exigiria rodar como SYSTEM.
- **Nunca depender de sessão RDP desconectada.** Se alguém entrar por RDP, a sessão volta ao console no fim.
- **Nenhuma automação pode pedir elevação:** o Windows bloqueia input de um processo comum para uma janela elevada.
  É preciso confirmar se a Domínio roda sem admin (pendência P1).
- **Evolução (fora da v1):** sessão RDP local aberta pelo Agent com a senha entregue na hora, como faz o Power
  Automate Desktop. O console fica bloqueado, mas o desenho é bem mais complexo.

### 6.2 Cada execução

1. **Oferta → aceite ou recusa → commit**, como já está no Portal. O Agent só inicia depois do
   `execution.commit`, renova o lease durante a execução, e se a primeira renovação falhar, não inicia.
2. **Preparo:**
   - pasta de trabalho nova;
   - **Python próprio da versão pedida**, nunca o do PATH, chamado com `-I` e `._pth`;
   - venv da versão da automação já pronto e somente leitura.
3. **Job Object** com:
   - `KILL_ON_JOB_CLOSE`, sem permissão de escapar do job;
   - limite de memória e de número de processos;
   - tempo máximo.
   Cancelar mata a árvore inteira. A conta separada é a fronteira de segurança de verdade; AppContainer não serve
   para automação de tela.
4. **Pipe da execução:**
   - nome aleatório, primeira instância exclusiva, recusa clientes remotos;
   - ACL só para o serviço e o robô;
   - token de uso único no primeiro quadro;
   - confere o PID do cliente.
   O contrato `automation-events/v1` continua o mesmo, nos dois modos.
5. **Segredos** só na hora:
   - o SDK pede pelo pipe;
   - o serviço pede ao Portal com escopo daquela tentativa;
   - o valor volta pelo pipe;
   - o serviço guarda os valores entregues para **mascarar** logs e saídas antes de enviar.
6. **Certificado A1:**
   - no navegador, `client_certificates` do Playwright, com os bytes do `.pfx` em memória, sem importar no Windows;
   - se um programa exigir o repositório do Windows, importa no repositório do robô como não exportável e remove ao
     terminar, com uma varredura também no início de cada execução.
7. **Prints e logs:** o SDK manda os bytes pelo pipe, o serviço cifra e grava, envia ao Portal e apaga quando o
   Portal confirma.
8. **Limpeza no fim:** a pasta de trabalho, o perfil temporário do navegador e os certificados importados. Todas as
   automações da máquina rodam como o mesmo robô, então o isolamento é por máquina, não por automação.

### 6.3 O que o modo agente ganha e o modo direto já tinha

Segredos, e-mail pelo Portal, "parar depois do item" e itens do job na oferta. Hoje a oferta leva só os parâmetros.

## 7. Estado desejado: o Portal manda, a máquina converge

O Portal guarda, para cada máquina, uma **revisão do estado desejado**:

```
máquina MAQ194 — revisão 42
  anel: piloto
  agent: 1.6.0
  runtimes: python 3.13.9 (uv 0.9.x)
  navegadores: chromium do playwright 1.5x
  automações: integracao-contabil 2.3.0, conferencia-fiscal 1.1.0
  janela de manutenção: 19h–7h (prazo máximo 72 h)
```

- O núcleo informa no heartbeat a **revisão aplicada** e o estado de cada item: `ok`, `baixando`, `verificando`,
  `preparando`, `aguardando_janela`, `aplicando`, `em_observacao`, `voltou_para_anterior` ou `falhou` com código.
- O Portal só manda uma revisão nova quando ela muda.
- Cada passo é **idempotente**: aplicar a mesma revisão duas vezes não faz nada na segunda.

### 7.1 Automações

- **Pacote imutável por versão.** O venv é montado numa pasta nova (`uv pip sync --require-hashes --no-index
  --no-build`, a partir das wheels assinadas que o Portal serve), testado com import e auto-teste, e só então
  ativado.
- **O pacote passa a levar o SDK.** Atualizar a automação atualiza o SDK junto, e o `atualizar_sdk.ps1` deixa de
  existir.
- **Execução em andamento termina na versão em que começou;** as próximas usam a nova (regra do UiPath). Por isso
  automação não precisa esperar a máquina ficar livre.
- **Preparo antecipado:** as versões das automações ligadas à máquina são preparadas antes, para a execução não
  esperar download.
- **Voltar a versão** é um clique no Portal: aponta para a anterior, que ainda está na máquina.
- **Do GitHub à máquina:**
  1. push no GitHub; o Portal já marca "há versão nova";
  2. o CI monta o pacote (código, lock com hashes, wheels `win_amd64`) e roda os testes;
  3. o pacote é assinado (decisão D2);
  4. o Portal publica no anel piloto;
  5. depois de observado, vai para todas (decisão D3).
- **Automação "instalada"** (modo direto, hoje a Integração Contábil): nas máquinas Windows vira um pacote comum,
  lançado pelo Agent a cada job. O modo direto continua para servidores Linux e casos especiais (decisão D6).

### 7.2 O Agent

1. O núcleo baixa a versão nova para `recebidos\` e confere a assinatura.
2. **Espera a máquina ficar livre** (estado "drenando"):
   - recusa ofertas novas com o código `atualizando`;
   - deixa terminar o que está rodando;
   - respeita a janela de manutenção;
   - se o prazo máximo vencer, pede "parar depois do item" e aplica.
3. A tarefa SYSTEM `AplicarVersao` (argumento fixo):
   - confere a assinatura de novo;
   - copia para `versions\<v>\`;
   - troca o ponteiro.
4. O vigia reinicia **só o núcleo**: o serviço não para e nenhum arquivo em uso é sobrescrito.
5. **Período de observação (cerca de 15 min):**
   - o núcleo novo conecta ao Portal informando a versão nova em até 5 min;
   - não cai;
   - passa no auto-teste com a automação de certificação "eco", assinada.
   Se falhar, o vigia volta o ponteiro e informa `voltou_para_anterior`.
6. **O Portal pausa o anel sozinho** no primeiro retorno à versão anterior.
7. **Versão mínima:** o Portal não oferece trabalho a um Agent abaixo dela, e a tela mostra quem está atrasado.

O próprio **vigia** e o **ajudante** só mudam por um MSI novo, aplicado pela mesma tarefa SYSTEM. É o caminho mais
raro e mais arriscado, testado à parte.

### 7.3 Anéis

| Anel | Máquinas | Recebe |
|---|---|---|
| `piloto` | 2–3 máquinas variadas: uma de tela, uma com Playwright, uma só segundo plano | Versões novas assim que publicadas. |
| `estavel` | todas as outras | Depois do piloto (decisão D3). |

Com cerca de 50 máquinas, percentual não ajuda: anel com nome é mais claro. Cada máquina pode ter uma versão fixa,
para exceções.

## 8. Gerência pelo Portal

**Catálogo fechado de ações.** O Portal manda só a chave; o que cada ação faz está compilado no Agent.

| Ação | O que faz |
|---|---|
| `verificar_agora` | Antecipa a conferência do estado desejado. |
| `drenar` / `retomar` | Para de aceitar ofertas, ou volta a aceitar. |
| `reiniciar_nucleo` | O vigia reinicia o núcleo. |
| `limpar_versoes_antigas` | Apaga versões sem uso, mantendo a atual e a anterior. |
| `enviar_diagnostico` | Manda logs do Agent, sem segredos e sem prints, e o estado local. |
| `cancelar_execucao`, `parar_apos_item` | O que já existe, mais o "parar depois do item" no modo agente. |
| `reiniciar_sessao_robo` | Sai e entra de novo com o robô. Desligado por padrão, com confirmação. Fica para a Fase 7. |

**Telas** (seguindo ADR-020 e `docs/telas/maquinas.md`):
- **Máquinas:** por máquina, anel, versão do Agent (atual e desejada), andamento da atualização, automações e
  versões instaladas, identidade forte ou fraca, último sinal, e o botão de cada ação.
- **Cadastro:** pedidos pendentes com o código de conferência.
- **Versões do Agent:** histórico, notas, em quais máquinas está, e botões para pausar ou promover o anel.

**Na máquina:**
- `status.json` público, sem segredos, para o suporte;
- log do Windows (Event Log) próprio;
- logs JSONL com tamanho e prazo limitados.
O ícone na bandeja fica para a Fase 7.

## 9. O Portal precisa ser arrumado primeiro

Encontrado no levantamento de 26/11. É pré-requisito, porque hoje um Agent novo não funcionaria de ponta a ponta.

| Problema | Onde | Correção |
|---|---|---|
| Nenhum caminho grava `agents.machine_id`, e a fila só enxerga Agent com máquina | `fleet`, `dispatch/.../sqlalchemy_queue_view.py` | A aprovação do cadastro liga o Agent à máquina (seção 5). |
| A oferta do modo agente não leva os itens do job | `dispatch/.../scheduler.py` | A oferta leva parâmetros e itens, como no modo direto. |
| Rotas `/agents` (tokens, credenciais, atualização) só exigem login | `fleet/api/routes.py` | Permissão por papel, como em Máquinas. |
| Upload de artefato sem autenticação: o id da sessão é a credencial | `storage/api/routes.py` | O upload exige a sessão do Agent que abriu. |
| Download do pacote por URL com token na query, sem identificar o Agent | `catalog/api/imports.py` | O download exige a sessão do Agent; o pacote só vale com a assinatura. |
| Credencial de Agent sem validade; registro público sem aprovação | `fleet/.../registration.py` | Cadastro com aprovação e desafio assinado (seção 5). |
| Contratos divergem do código: faltam schemas de `agent.connect`, `agent.command.ack`, `agent.sync_state`, `portal.ack/error/disconnect`; a oferta leva campos fora do schema | `contracts/`, `gateway` | Completar os contratos e testar os dois lados contra eles. |
| Duas implementações de `CommitExecutionOffer` | `dispatch/offers.py`, `orchestration/executions.py` | Deixar uma só. |
| Comandos reenviados a cada 2 s sem espaçar; `configuration.update` não vence | `fleet/.../command_delivery.py` | Reenvio com espera crescente e validade em todos. |
| Uma mensagem inválida derruba a conexão | `gateway/agent_gateway/message_router.py` | Responder com erro e só fechar em caso grave. |
| Limite de 64 KB por mensagem contra lote de eventos de até 1 MB | gateway e telemetry | Alinhar os dois limites. |
| Limite de mensagens por segundo existe na configuração, mas não é aplicado | `gateway/agent_gateway/limits.py` | Aplicar. |
| Não existe simulador de Agent: nenhum teste passa pelo WebSocket | `backend/tests` | Criar um simulador de Agent em Python para testar o Portal de ponta a ponta. |

**Achado à parte:** um log do Agent antigo com URLs pré-assinadas do MinIO
(`automation-agent/src/Agent.Service/logs/agent-20260820.log`) está no histórico do Git. URLs pré-assinadas
vencem, mas vale conferir se aquela chave do MinIO ainda está em uso.

## 10. Riscos que continuam (aceitos ou a acompanhar)

- **Admin local vence tudo:** lê a senha do auto-logon e usa a chave do TPM por meio do serviço. O TPM impede a
  cópia, não o uso local. A defesa é ninguém ser admin nas máquinas de automação.
- **Acesso físico com auto-logon:** quem chega à máquina de tela usa a sessão do robô. A mitigação é local
  controlado e BitLocker; a solução completa é a sessão RDP local (evolução da seção 6.1).
- **PC de quem publica comprometido com a YubiKey conectada:** o atacante pode pedir assinaturas. O PIN e o toque
  reduzem o risco, não o eliminam.
- **Assinar não é revisar:** uma dependência maliciosa do PyPI, assinada por nós, passa. Por isso há revisão do lock
  e `pip-audit` no CI.
- **Portal invadido ainda pode:** segurar atualizações, escolher uma versão antiga acima do piso, deixar de mandar
  trabalho e ver ou alterar parâmetros e segredos das execuções. Ele não consegue rodar código que não assinamos.
- **Antivírus (Sophos):** binários novos, input sintético e prints tendem a gerar alerta. O anel piloto existe para
  pegar isso antes. Não criar exclusões amplas.
- **Automações da mesma máquina confiam umas nas outras:** todas rodam como o mesmo robô.

## 11. Decisões a confirmar

| # | Decisão | Recomendação | Alternativa |
|---|---|---|---|
| D1 | Onde fica a chave raiz e as de publicação | **2 YubiKey 5** (principal e reserva no cofre), PIN e toque a cada assinatura | DPAPI num PC dedicado, como o Biason Monitor: mais fácil e mais fraco |
| D2 | Assinatura das automações | **Automática até o último passo:** o CI monta e testa; quem publica assina com um comando e um toque | Chave de automações no CI do GitHub (ambiente protegido, com aprovação): 100% automático, o risco passa a ser o GitHub. **Nunca no Portal.** |
| D3 | Passar do piloto para todas | **Automático** depois de 24 h sem retorno à versão anterior e com execuções boas; pausa sozinho ao primeiro problema | Sempre com um clique |
| D4 | Máquinas de tela | **Dedicadas, com auto-logon do robô**, BitLocker e local controlado | Sessão RDP local (mais segura, bem mais complexa) |
| D5 | Sistema | **Só Windows no Agent v1**; Linux continua no modo direto | Linux junto (dobra o trabalho de instalação e de sessão) |
| D6 | Automações "instaladas" | **Viram pacote comum do Agent** nas máquinas Windows (a Integração Contábil migra na última fase) | Continuar no modo direto |
| D7 | Authenticode | **Certificado da CA interna** na v1 | OV comercial com token em hardware |
| D8 | Janela de manutenção padrão | **19h–7h, prazo máximo 72 h** | Outra janela por máquina |
| D9 | Máquina sem TPM | **Aceita como "identidade fraca"**, marcada na tela | Recusar o cadastro |
| D10 | Ferramenta do MSI | **WiX** (conferir a licença: a v6 cobra taxa de empresas) | MSI montado à mão, como o Monitor (frágil) |

## 12. Fases

Cada fase termina com testes reais, a saída deles, o que ficou faltando e uma **parada para aprovação**. Nenhuma
fase é declarada pronta com critério pendente.

| Fase | Entrega | Critério de aceite |
|---|---|---|
| **0. Desenho** (este documento) | Decisões D1–D10 respondidas; ADR nova em `docs/decisoes.md`. | Aprovação do usuário. |
| **1. Base do Portal** | Itens da seção 9; contratos completos (com os tipos novos: estado desejado, `atualizando`, ações); simulador de Agent em Python. | Um Agent simulado se cadastra, é aprovado, recebe uma oferta com itens, executa, manda eventos e prints autenticados, tudo pelo WebSocket, em teste automático. |
| **2. Confiança** | Formato do manifesto; ferramenta `publicar` (montar, assinar, enviar) com YubiKey; verificação no Portal (recusa sem assinatura) e uma biblioteca de verificação em C#; declaração de chaves e rotação. | Testes de ataque: chave errada, arquivo trocado, ZIP truncado, tamanho maior que o declarado, versão abaixo do piso, chave revogada. Rotação treinada. |
| **3. Agent mínimo** | Vigia e núcleo; cadastro com TPM e aprovação; conexão, heartbeat, capacidades; fila local; recuperação (Windows e watchdog); MSI e setup; `status.json`. Ainda não executa nada. | Em VM Windows descartável no CI: instala, se cadastra, é aprovado, reinicia e mantém a identidade, mata o processo e volta, desinstala sem resto. |
| **4. Autoatualização do Agent** | Artefatos e anéis no Portal; drenagem e janela; tarefa `AplicarVersao`; observação e volta automática; tela de versões. | Na VM: atualiza da 0.1 para a 0.2; uma 0.3 com defeito volta sozinha para a 0.2; energia cortada no meio da troca não quebra; versão sem assinatura é recusada. A partir daqui, cada versão chega às máquinas piloto sozinha. |
| **5. Execução segura** | Conta robô e auto-logon; host de sessão; Job Object; pipe seguro; Python assinado; venv por versão; oferta, commit, eventos, cancelar, parar depois do item; segredos na hora; prints cifrados; automação de certificação "eco". | Uma automação de tela e uma de navegador rodam numa máquina piloto real; cancelar mata a árvore; segredo nunca aparece em log; testes de pipe (cliente estranho, token repetido). |
| **6. Automações que se atualizam** | Estado desejado por máquina; preparo antecipado; navegadores do Playwright; anéis das automações; voltar versão em um clique; GitHub → CI → assinatura → piloto. | Uma versão nova vai do push à máquina piloto sem ninguém na máquina; execução em andamento termina na versão antiga; voltar versão funciona. |
| **7. Gerência e operação** | Catálogo de ações; diagnóstico; Event Log; ícone na bandeja (se aprovado); docs de cada tela; procedimento de chaves (perda, rotação, máquina roubada). | Cada ação testada com recusa de chave desconhecida, pedido vencido e intervalo mínimo. |
| **8. Piloto e migração** | 2–3 máquinas reais no piloto; levar a Integração Contábil para o Agent; anel estável; tirar o registro antigo. | Uma semana de piloto sem intervenção manual; nenhuma regressão na Integração Contábil. |

## 13. Como vamos testar o que é difícil de testar

- **Lógica sem Windows:** verificação de assinatura, piso de versão, máquina de estados da atualização,
  reconciliação do estado desejado. Testes de unidade com relógio falso (`TimeProvider`) e plataforma injetada.
- **Contratos:** Portal e Agent testados contra os mesmos exemplos de `contracts/`, sem cópia de schema à mão.
- **Portal de ponta a ponta:** simulador de Agent em Python pelo WebSocket, com banco descartável.
- **Agent de ponta a ponta:** Portal simulado com HTTPS e CA de teste.
- **Instalação e atualização reais:** VMs Windows descartáveis no CI do GitHub. Elas instalam o MSI, se cadastram,
  atualizam, voltam, sofrem kill e reinício, e desinstalam. Só removem o que o próprio teste instalou e recusam
  rodar se já houver um Agent na máquina (padrão do Biason Monitor).
- **Ataques:** pacote alterado, assinatura de outra chave, versão abaixo do piso, cliente estranho no pipe, token de
  pipe reutilizado, duas instâncias com a mesma identidade, segredo tentando sair em log.
- **Nunca na máquina de trabalho do usuário** nem em máquina de produção sem autorização. Testes em pasta
  temporária, nunca na pasta real.

## 14. Stack e padrões do código

- **Plataforma:** .NET 10 LTS (C#), self-contained, x64. Hospedagem por serviço Windows. Sem biblioteca de
  criptografia de terceiros: `System.Security.Cryptography` (ECDSA P-256, provedor de plataforma para o TPM).
- **Peças:** WebSocket do próprio .NET; SQLite (`Microsoft.Data.Sqlite`) para a fila de saída e a de entrada;
  Python do `python-build-standalone` com `uv`, ambos como artefatos assinados.
- **Onde fica:** `agent/` na raiz do repositório, ao lado do Portal, para contratos e testes andarem juntos.
- **Código:**
  - legível: um passo por linha, nomes claros (o oposto das linhas densas do Biason Monitor);
  - `nullable` ligado e avisos tratados como erro;
  - versão do produto num único lugar (no Monitor, cada versão mexia em 21 arquivos);
  - chamadas nativas só com busca de DLL em `System32`.

## 15. Do Biason Monitor: o que levar e o que não repetir

**Levar a ideia:**
- manifesto assinado com chave fora do servidor;
- tarefa SYSTEM de argumento fixo e serviço em `LocalService`;
- recuperação do Windows mais watchdog;
- cadastro com prova privada gravada antes do pedido e código de conferência;
- fila com confirmação por id e quarentena do que vier inválido;
- publicação imutável com o ponteiro gravado por último;
- CA fixada só para a central;
- `status.json` público;
- testes de instalador em VM descartável.

**Não repetir:**
- credencial de 90 dias sem renovação;
- versão escrita à mão em vários arquivos;
- SID e endereços fixos no código;
- MSI montado à mão;
- uma URL da central dentro do MSI (aqui vai como propriedade do instalador);
- sem rollout por anel;
- espera aleatória curta entre tentativas: muitas máquinas tentam ao mesmo tempo;
- linhas de código densas.

## 16. Fontes

- Atualização: [TUF: segurança](https://theupdateframework.io/docs/security/), [Uptane](https://uptane.org/learn-more/design),
  [Elastic Agent: upgrades](https://github.com/elastic/elastic-agent/blob/main/docs/upgrades.md),
  [GitHub runner: SelfUpdater](https://github.com/actions/runner/blob/main/src/Runner.Listener/SelfUpdater.cs),
  [Omaha/Chrome updater](https://chromium.googlesource.com/chromium/src/+/main/docs/updater/functional_spec.md),
  [Fleet: atualizações com TUF](https://fleetdm.com/guides/fleetd-updates).
- Robôs e sessão: [UiPath: sessões Windows](https://docs.uipath.com/robot/standalone/2026.10/admin-guide/windows-sessions.md),
  [Power Automate Desktop: sem pessoa](https://learn.microsoft.com/en-us/power-automate/desktop-flows/run-unattended-desktop-flows),
  [auto-logon](https://learn.microsoft.com/en-us/troubleshoot/windows-server/user-profiles-and-logon/turn-on-automatic-logon).
- Windows: [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects),
  [segurança de named pipes](https://learn.microsoft.com/en-us/windows/win32/ipc/named-pipe-security-and-access-rights),
  [isolamento do AppContainer](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation),
  [provedores de chave (TPM)](https://learn.microsoft.com/en-us/windows/win32/seccertenroll/cng-key-storage-providers),
  [busca de DLL no .NET 10](https://learn.microsoft.com/en-us/dotnet/core/compatibility/interop/10.0/native-library-search).
- Python: [pip: instalação segura](https://pip.pypa.io/en/stable/topics/secure-installs/),
  [uv](https://docs.astral.sh/uv/pip/compile/), [python-build-standalone](https://docs.astral.sh/python-build-standalone/),
  [Playwright: navegadores](https://playwright.dev/python/docs/browsers).
- Assinatura de código: [requisitos do CA/B Forum](https://cabforum.org/working-groups/code-signing/requirements/),
  [Artifact Signing](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart),
  [YubiKey 5.7](https://docs.yubico.com/hardware/yubikey/yk-tech-manual/5.7-firmware-specifics.html).

## Pendências de verificação

- P1: a Domínio roda sem admin? Se exigir elevação, a automação de tela sem pessoa não funciona do jeito da
  seção 6.1.
- P2: ECDSA P-256 no Microsoft Platform Crypto Provider nas máquinas da Biason (testar numa máquina piloto).
- P3: comportamento do Sophos com binários novos, Python e input sintético (testar no piloto, em modo auditoria).
- P4: quantas máquinas têm TPM 2.0 (Windows 11 exige; Windows 10 pode não ter).
- P5: o Chromium do Playwright dentro de um Job Object sem permissão de escapar (testar).
