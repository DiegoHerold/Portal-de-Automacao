# Agent novo: desenho e plano

Status: **aprovado em 27/11/2026**. Fase 1 aprovada em 27/11/2026. Fase 2 aprovada em 30/11/2026 sem a publicação
real, que espera uma assinatura do Azure ([manual](../microsoft-login-e-publicacao.md)); o login com Microsoft já
funciona. Fase 3 aprovada em 30/11/2026. Fase 4 entregue em 30/11/2026 (aceite automatizado); aguardando a aprovação e a
criação da raiz e da chave neste PC.

Base: o Agent antigo foi apagado em 26/11/2026 a pedido do usuário. Este plano partiu de cinco levantamentos feitos
no mesmo dia: o que o Portal já oferece ao Agent, o Biason Monitor (referência interna, só de ideias), e pesquisa de
boas práticas em atualização segura, execução segura no Windows e produtos parecidos (GitHub Actions runner,
Elastic Agent, Fleet, UiPath, Azure Pipelines agent, Power Automate Desktop). As decisões vieram das perguntas
feitas ao usuário em 27/11.

## 1. O que queremos

1. **Instalar é simples:** baixou, instalou, o Agent conecta e o administrador aceita a máquina no Portal. Ninguém
   cuida de chave ou token na máquina.
2. **O Agent se atualiza sozinho**, sem ninguém ir até a máquina, e volta sozinho para a versão anterior se a nova
   não funcionar.
3. **As automações se instalam e se atualizam sozinhas**: uma versão nova publicada chega às máquinas certas,
   primeiro nas de teste, depois em todas.
4. **Tudo gerenciado pelo Portal**, inclusive publicar: o Portal diz o que cada máquina deve ter, a máquina conta o
   que tem, e a tela mostra a diferença e o andamento.
5. **Sem comprometer a segurança**: um Portal invadido **não** consegue mandar código para as máquinas. Uma
   automação com defeito não derruba o Agent nem enxerga o que não é dela.
6. **Plano B:** se o Agent falhar numa máquina, as automações continuam pelo modo direto, que não depende dele.

## 2. Decisões de 27/11

| # | Assunto | Decisão | Em vez de |
|---|---|---|---|
| D1 | Onde fica a chave que assina as versões | **Mudou em 30/11/2026:** não há assinatura do Azure; a chave fica **no PC de quem monta, cifrada com senha**, e o `montar.ps1` assina cada versão (o Portal recebe pronta e só distribui; Portal invadido continua sem publicar código). Antes: **Azure Key Vault**. Só a **conta Microsoft de publicação**, com o Authenticator, consegue usar. A chave nunca sai do cofre. | PC dedicado, YubiKey, arquivo DPAPI, chave no GitHub |
| D2 | Como se publica | **Pelo Portal:** botão Publicar → login da conta Microsoft (pedido de novo a cada publicação) → o Key Vault assina aquela versão. Vale para o Agent e para as automações. | Código por e-mail ou SMS gerado pelo Portal (o próprio Portal confere, então um Portal invadido pula o código) |
| D3 | Quem publica | Só o usuário, no começo. | Duas pessoas |
| D4 | Chave raiz | Arquivo cifrado com senha longa, num **pendrive guardado no cofre**. Serve só para declarar ou trocar as chaves do Key Vault, uma vez por ano ou numa emergência. | Sem reserva |
| D5 | Assinatura que o Windows reconhece (Authenticode) | Certificado da **CA interna** da Biason. | Certificado comercial OV |
| D6 | Máquinas | Todas Windows 11. Até 10 no começo, até cerca de 50 depois. Ninguém é admin nelas. | — |
| D7 | Máquina sem TPM | Aceita como **"identidade fraca"**, marcada na tela. | Recusar |
| D8 | Tipos de máquina | **Dedicadas** (o robô entra sozinho) e **PCs de funcionários**. | Só dedicadas |
| D9 | O que roda no PC de funcionário | Segundo plano com a pessoa trabalhando; tela sem ninguém conectado; tela assistida na sessão da pessoa. | — |
| D10 | Pessoa chega com o robô na tela | **A pessoa tem prioridade:** o robô termina o item atual e sai, e o resto volta para a fila. | Robô termina tudo |
| D11 | Segredos no modo assistido | Só os marcados **"pode ir para sessão de funcionário"**, opção desligada por padrão. | Nenhum ou todos |
| D12 | Programas de terceiros | O Agent **não instala**. Só instala o que é dele: automações, Python e navegadores. | Lista aprovada como SYSTEM |
| D13 | Domínio e programas de tela | Rodam sem admin (confirmado). | — |
| D14 | Primeira instalação | Manual, com admin, máquina a máquina. | GPO, Intune, Biason Monitor |
| D15 | Rede | Só de dentro da rede, pelo nome do nginx no .81. | Exposição na internet |
| D16 | Passar do piloto para todas | **Automático após 24 h** sem problema; pausa sozinho ao primeiro problema. | Um clique |
| D17 | Quando o Agent troca de versão | **A qualquer hora, com a máquina livre**; prazo máximo de 72 h. | Janela 19h–7h |
| D18 | Tipos de automação | **Tipo A** (executada pelo Agent) e **tipo B** (modo direto, independente do Agent). A Integração Contábil é tipo B e serve de modelo para o tipo A. | Só um tipo |
| D19 | Cadastro direto pelo Agent | **Automático:** o Agent pede um código preso à máquina e à automação; a automação gera a própria chave e guarda no cofre dela. | Aprovar cada uma |
| D20 | Plano B | **Cadastro direto pronto e parado**; a troca para o modo direto é um clique no Portal. | Automática; ou cadastro só na hora |
| D21 | O que o Agent executa | Python de tela, Python com navegador, Python em segundo plano, PowerShell e `.exe`. | — |
| D22 | Ao mesmo tempo | **Tela sozinha**; segundo plano em paralelo até um limite por máquina (padrão 2). | Sempre uma por vez |
| D23 | Certificado A1 | **Nenhuma automação recebe o arquivo.** A TI instala na conta do robô e, para o assistido, na da pessoa; a automação só seleciona no navegador. | Arquivo em memória |
| D24 | Antivírus | Sophos, administrado pelo usuário no Sophos Central. Liberação pela assinatura, sem excluir pastas. | — |
| D25 | Onde testar | **Neste PC do usuário**, tudo, inclusive conta robô e auto-logon (autorizado em 27/11). Antes de cada instalação aqui, pedir. | VM ou máquina separada |
| D26 | Sistema | Agent v1 só para Windows. Linux continua pelo modo direto (tipo B). | Linux junto |

## 3. Regras de segurança (não se negociam)

| # | Regra | Por quê |
|---|---|---|
| S1 | **Duas autoridades.** O Portal decide *o quê, onde e quando*. A **chave de publicação** assina *o que existe*. Ela fica no Azure Key Vault e só a conta Microsoft de publicação a usa. O Agent só instala ou executa o que tem assinatura válida **e** foi pedido pelo Portal. | É o modelo do Uptane e do Chrome: comprometer só o servidor não basta. O GitHub runner confia só no servidor e é o contraexemplo. |
| S2 | **Menor privilégio.** O serviço roda como `LocalService` com SID próprio, nunca como `LocalSystem`. A automação roda numa conta própria sem admin (`biason-robo`), ou na conta da pessoa no modo assistido. O que exige admin vai para tarefas SYSTEM de argumento fixo, instaladas só pelo MSI. | O Agent antigo rodava como LocalSystem. No Biason Monitor esse desenho funciona em campo. |
| S3 | **Nada de comando livre.** O Portal só manda mensagens do contrato e chaves de um **catálogo fechado** de ações, compilado no Agent. Nunca script, caminho ou linha de comando. | Um Portal invadido não vira um console remoto. |
| S4 | **Nenhuma porta de entrada.** Só conexões de saída, HTTPS com a CA interna fixada para o endereço do Portal, sem ignorar erro de certificado, com respostas e mensagens limitadas em tamanho. | Regra do usuário e da arquitetura (ADR-018). |
| S5 | **Segredo só na hora e só na memória.** O segredo é pedido depois do `execution.commit` e entregue pelo pipe da execução. Nunca em variável de ambiente, argumento, arquivo ou log. | A linha de comando vai para o log de auditoria do Windows, e o Credential Manager é legível por qualquer processo do mesmo usuário. |
| S6 | **Prints e logs nunca em claro.** Quem grava é o serviço, numa pasta com ACL fechada e cifrada. São apagados quando o Portal confirma o recebimento, e há um prazo máximo local. | Regra do usuário: prints e logs contêm dados de clientes. |
| S7 | **Falha fechada.** Na dúvida (assinatura, versão, hash, identidade), recusa e avisa o Portal com um código fixo. | Recusar uma oferta não é falha da automação (AGENTS.md). |
| S8 | **Queda de energia em qualquer passo não quebra a máquina.** Toda troca é por pasta nova com troca de ponteiro, e todo estado é gravado de forma atômica. | Atualização no campo sem ninguém por perto. |

## 4. Visão geral

```
                                                         Máquina Windows 11 (dedicada ou PC de funcionário)
Portal (Linux, .81)                                      ┌───────────────────────────────────────────────┐
┌──────────────────────────────┐   WebSocket (saída)   │ Serviço "Portal Biason"   (LocalService)         │
│ Fleet: máquinas, anéis,      │◄─────────────────────►│  ├─ Vigia (estável, instalado pelo MSI)       │
│   estado desejado, versões   │   HTTPS (downloads)    │  │    sobe o núcleo, confere a saúde, volta   │
│ Catalog: versões assinadas   │◄──────────────────────│  │    para a versão anterior se precisar      │
│ Dispatch: oferta→commit      │                        │  └─ Núcleo (versions\<v>\, se atualiza)       │
│ Telemetry: eventos, prints   │                        │       conexão, cadastro, estado desejado,     │
│ Storage: artefatos assinados │                        │       downloads, verificação, fila local      │
│ Tela Publicar                │                        │                                               │
└──────┬──────────────▲────────┘                        │ Host de sessão (robô, ou a pessoa no assistido)│
       │ hash da      │ assinatura                      │  └─ lança cada automação num Job Object       │
       │ versão       │                                 │       ⇄ pipe com ACL e token da execução      │
┌──────▼──────────────┴────────┐                        │                                               │
│ Azure Key Vault              │                        │ Tarefas SYSTEM fixas: aplicar versão do Agent,│
│ chaves do Agent e conteúdo;  │                        │   manter a conta robô, abrir a sessão do robô │
│ só a conta Microsoft de      │                        │   (PC de funcionário)                         │
│ publicação assina            │                        └───────────────────────────────────────────────┘
└──────────────────────────────┘
       ▲ o CI do GitHub monta, testa e envia o pacote ao Portal
```

### Peças do Agent

| Peça | Roda como | Muda com que frequência | Papel |
|---|---|---|---|
| **Vigia** (`Biason.Agent.Service`) | Serviço Windows, `LocalService` com SID próprio | Raramente; só pelo MSI | Sobe o núcleo da versão apontada; confere se ele ficou saudável; volta o ponteiro em caso de falha; recebe a recuperação do Windows (5, 15 e 60 s) e o watchdog. |
| **Núcleo** (`Biason.Agent.Core`) | Processo filho do vigia, mesma conta | A cada versão | Conexão e protocolo; cadastro; estado desejado; downloads e verificação; fila local (SQLite); servidor dos pipes das execuções. |
| **Host de sessão** (`Biason.Agent.Session`) | Conta `biason-robo`; no modo assistido, a conta da pessoa | Junto com o núcleo | Lança as automações na sessão, cada uma num Job Object, e informa o núcleo. No assistido, mostra o aviso "robô trabalhando" com o botão Parar. |
| **Ajudante elevado** (`Biason.Agent.Elevated`) | Tarefas SYSTEM de argumento fixo | Só pelo MSI | Faz o que exige admin: copiar uma versão já verificada para Program Files, criar e manter a conta robô e a senha dela, aplicar ACLs e, no PC de funcionário, abrir e fechar a sessão do robô. Confere a assinatura de novo, por conta própria. |
| **Instalador** (MSI + `PortalBiasonSetup.exe`) | Admin, uma vez | Raramente | Instala o vigia, o ajudante, a raiz de confiança e a primeira versão do núcleo. Recebe o endereço do Portal como propriedade. Não leva identidade nem credencial. |

### Pastas e permissões

| Pasta | Conteúdo | Quem escreve | Quem lê |
|---|---|---|---|
| `Program Files\Biason\Agent\` | vigia, ajudante, raiz de confiança | MSI (Admins/SYSTEM) | todos |
| `Program Files\Biason\Agent\versions\<v>\` | núcleo e host de sessão de cada versão | ajudante elevado | todos |
| `ProgramData\Biason\Agent\estado\` | identidade, fila, ponteiro da versão, estado desejado aplicado | serviço | serviço, SYSTEM, Admins |
| `ProgramData\Biason\Agent\recebidos\` | downloads ainda não verificados | serviço | serviço, SYSTEM, Admins |
| `ProgramData\Biason\Agent\runtimes\<python-v>\`, `navegadores\<v>\` | Python e navegadores do Playwright, verificados | serviço | + robô e pessoa do assistido (leitura e execução) |
| `ProgramData\Biason\Agent\automacoes\<chave>\<versao>\` | código e venv de cada versão, somente leitura | serviço | + robô e pessoa do assistido (leitura e execução) |
| `ProgramData\Biason\Agent\execucoes\<tentativa>\` | pasta de trabalho da execução | serviço cria; quem executa escreve | serviço e só a conta daquela execução |
| `ProgramData\Biason\Agent\artefatos\` | prints e logs cifrados, até o envio | serviço | serviço |
| `ProgramData\Biason\Agent\status\` | `status.json` público, sem segredos | serviço | todos (leitura) |

O MSI cria todas as pastas com ACL explícita e sem herança, e confere o dono antes. Isso evita que alguém
pré-crie a pasta em `ProgramData` e fique com permissão nela.

## 5. Publicação e confiança

### 5.1 Chaves

```
Chave raiz (arquivo cifrado com senha longa, num pendrive no cofre)
  └─ assina a "declaração de chaves" (validade de 1 ano)
       ├─ chave do Agent     (Azure Key Vault) → versões do Agent e do ajudante
       └─ chave de conteúdo  (Azure Key Vault) → automações, Python, uv e navegadores
```

- **A chave raiz** só aparece para declarar ou trocar as chaves do Key Vault: na montagem, uma vez por ano (para
  renovar a declaração) e numa emergência. O Agent vem com a chave pública dela.
- **Por que duas chaves no cofre:** cada uma tem um estrago diferente se for usada indevidamente. A de conteúdo roda
  código como o robô; a do Agent roda código como serviço e chega ao ajudante SYSTEM. Separar permite cortar uma sem
  mexer na outra.
- **Perder o pendrive** não para nada: as chaves do Key Vault continuam valendo até a declaração vencer. Nesse
  prazo, cria-se uma raiz nova e reinstala-se o MSI com ela. Por isso o pendrive fica no cofre e a senha, separada.
- O TUF completo (com metadados que expiram e precisam ser reassinados a cada duas semanas) fica de fora. Para até
  50 máquinas e um Portal só, o custo de operar é alto e o ganho é pequeno. Ver riscos na seção 12.

### 5.2 Publicar pelo Portal

1. A versão nova chega ao Portal: o CI do GitHub monta, testa e envia; ou alguém faz o upload.
2. A tela **Publicar** mostra o que vai ser assinado:
   - o tipo (Agent, automação, runtime);
   - a chave e a versão;
   - o commit do GitHub;
   - o hash do manifesto.
3. Clicar em **Publicar** abre o login da **conta Microsoft de publicação**. O login é sempre pedido de novo, com o
   Authenticator.
4. Com esse login, o Portal recebe um token curto (10 minutos), que só serve para assinar. Ele pede ao Key Vault a
   assinatura do hash do manifesto e descarta o token.
5. **Cada assinatura fica registrada no Azure, fora do Portal**, e gera um e-mail de alerta. Uma assinatura que você
   não fez aparece na hora.

**Por que não um código por e-mail ou SMS:** quem gera e confere esse código é o próprio Portal. Um Portal invadido
simplesmente pula a conferência. Na conta Microsoft, quem confere é a Microsoft, e a chave fica no Key Vault, fora do
Portal.

**Limite honesto:** se o Portal estiver invadido **no momento** em que você publica, nos 10 minutos do token, ele
pode trocar o que está sendo assinado. Ele depende de você publicar naquela hora; não consegue agir sozinho a
qualquer momento. O alerta por e-mail e o histórico do Azure mostram cada assinatura feita.

### 5.3 Manifesto assinado

Cada artefato (versão do Agent, runtime, navegador, pacote de automação) tem um manifesto JSON canônico assinado com
ECDSA P-256. Ele leva:
- tipo, chave e versão;
- SHA-256 e tamanho de cada arquivo;
- `versao_minima`: abaixo dela, nenhuma máquina aceita a versão (é o piso contra versões antigas);
- data de publicação, id da chave que assinou e o commit de origem;
- **no pacote de automação**: o hash do lock de dependências e de cada wheel. Assim ninguém troca código e
  dependências separadamente.

O Agent confere assinatura, tamanho e hash **antes de abrir** qualquer ZIP e confere de novo antes de executar. O
ajudante elevado faz a mesma conferência por conta própria antes de copiar para Program Files. O Agent não precisa de
acesso ao Azure: ele só confere a assinatura com as chaves públicas da declaração.

### 5.4 Versões

- **Não voltar para versão antiga:** o Agent guarda a maior versão já instalada e o piso. Uma ordem do Portal abaixo
  do piso é recusada.
- **Voltar para a anterior é permitido** quando é a última versão boa, que ainda está no disco e já foi verificada.
- **Uma versão ruim se resolve indo para frente:** publica-se uma versão corrigida (maior) ou sobe-se o piso.
- **Versão publicada é imutável.** Republicar o mesmo número com outro conteúdo é recusado.

### 5.5 Authenticode (assinatura que o Windows reconhece)

É diferente da assinatura de atualização e não a substitui:
- **Certificado de assinatura de código emitido pela CA interna da Biason**, com a chave também no Key Vault.
- O CI do repositório do Agent assina MSI, `.exe` e `.dll` usando o login federado do GitHub, sem senha guardada,
  e só a partir da `master`.
- No Sophos Central, a liberação é por esse certificado, sem exclusão de pastas.
- Um certificado comercial OV só entra se o Sophos ou o Smart App Control exigirem.

## 6. Cadastro e identidade da máquina

Para quem instala: **baixou, instalou com admin, aprovou no Portal.** Não há chave nem token para cuidar.

1. **Instalador único.** O mesmo `PortalBiasonSetup.exe` serve para qualquer máquina. Ele não leva código,
   credencial nem identidade.
2. **Na primeira partida**, o núcleo gera um par de chaves ECDSA P-256 **no TPM** (Microsoft Platform Crypto
   Provider), que não sai da máquina. Sem TPM, a chave fica em software e o Portal marca a máquina como
   **"identidade fraca"**.
3. **Pedido de cadastro:** o núcleo manda nome da máquina, chave pública, versão, se tem TPM e um **código de
   conferência** curto, derivado da chave. A entrada é limitada: HTTPS, corpo pequeno, limite por origem e teto de
   pedidos pendentes. Ela não dá acesso a nada.
4. **Em Máquinas**, o pedido aparece como **pendente**. O admin:
   - confere o código, que a máquina também mostra (no `status.json` e no instalador);
   - escolhe ou cria a máquina e diz se é **dedicada** ou **PC de funcionário** (aqui se grava `agents.machine_id`,
     que hoje nunca é gravado);
   - aprova ou recusa. Tudo é auditado.
5. **Depois de aprovada**, cada conexão começa com um **desafio assinado** pela chave da máquina, que vira um token
   de sessão curto. É o mesmo mecanismo do modo direto, reaproveitado. Não existe credencial que nunca expira.
6. **Revogar ou pôr em quarentena** pelo Portal corta as sessões na hora.
7. **Clone de disco:**
   - com TPM, a chave não funciona em outra máquina e o clone precisa de cadastro novo;
   - sem TPM, o Portal detecta duas instâncias com a mesma identidade e põe as duas em quarentena.

O registro antigo por token `reg_` (rota pública, Agent nasce habilitado, credencial sem validade) sai.

## 7. Onde e como as automações rodam

### 7.1 Conta robô

> **Substituído pelo ADR-037 (01/12/2026):** não há conta robô nem auto-logon. As automações rodam na conta de quem
> instalou o Portal Biason (quem usa o computador), e os certificados já estão na máquina; o Agent não mexe neles. O
> host de sessão sobe no logon dessa pessoa. O texto abaixo fica como registro do desenho anterior.

- **Conta `biason-robo`** em cada máquina:
  - usuário padrão, sem admin;
  - senha longa e aleatória, criada e trocada pelo ajudante elevado;
  - sem logon pela rede nem por RDP vindo de fora.
- **Nenhuma automação pede elevação.** O Windows bloqueia input de um processo comum para uma janela elevada. A
  Domínio roda sem admin (D13).
- **Nunca depender de sessão RDP desconectada.** Com a tela bloqueada ou desconectada, o Windows descarta mouse e
  teclado sintéticos e os prints saem pretos.

### 7.2 Máquina dedicada

- O robô entra sozinho no console (auto-logon), sem protetor nem bloqueio de tela.
- BitLocker ligado e a máquina num local controlado.
- O host de sessão inicia no logon do robô (tarefa agendada com token interativo). O serviço **não** usa
  `WTSQueryUserToken`, que exigiria rodar como SYSTEM.
- Roda os três jeitos: tela, navegador e segundo plano.

### 7.3 PC de funcionário

| Jeito | Quando | Conta | Tela |
|---|---|---|---|
| **Segundo plano** | A qualquer hora, inclusive com a pessoa trabalhando | Robô, sem tela (tarefa em lote) | Nenhuma: navegador sem janela, arquivos, APIs |
| **Tela sem ninguém** | Ninguém conectado e fora do "horário da pessoa" (padrão: 7h–19h em dias úteis, ajustável por máquina) | Robô, numa sessão aberta pelo Agent | Console |
| **Assistido** | A pessoa pede pelo Portal e está conectada naquele PC | A própria pessoa | A sessão dela |

- **Abrir a sessão do robô na tela de login:**
  - não usa auto-logon, que entraria como robô a cada vez que o PC ligasse;
  - a técnica (provedor de credenciais próprio ou sessão local criada pelo Agent, como fazem o UiPath e o Power
    Automate) é escolhida com um protótipo no início da Fase 6 (pendência P4);
  - em qualquer caso, a peça roda como SYSTEM, tem código mínimo e só muda pelo MSI.
- **A pessoa tem prioridade:**
  - quando ela tenta entrar, o robô termina o item atual e sai, em até 5 minutos (ajustável);
  - os itens que faltam voltam para a fila e podem ir para outra máquina;
  - passado o prazo, o item é interrompido e retomado depois, com o "continuar de onde parou" das automações.
- **Assistido:**
  - só roda se quem pediu no Portal é a mesma pessoa conectada no PC (vínculo entre o usuário do Windows e o do
    Portal);
  - mostra na tela um aviso "robô trabalhando, não mexa" com o botão Parar;
  - recebe só os segredos marcados "pode ir para sessão de funcionário" (D11). A pessoa conectada pode ler da
    memória o que foi entregue, por isso a marcação começa desligada.
- **Certificados A1:** a TI instala na conta do robô e, para o assistido, na conta da pessoa. Nenhuma automação
  recebe o arquivo (D23).

### 7.4 Cada execução (tipo A)

1. **Oferta → aceite ou recusa → commit**, como já está no Portal. O Agent só inicia depois do
   `execution.commit` e renova o lease durante a execução. Se a primeira renovação falhar, não inicia.
2. **Preparo:**
   - pasta de trabalho nova, acessível só à conta daquela execução;
   - **Python próprio da versão pedida**, nunca o do PATH, chamado com `-I` e `._pth`;
   - venv da versão da automação já pronto e somente leitura;
   - PowerShell e `.exe` vêm como pacotes assinados, como os outros; o PowerShell é chamado com `-NoProfile` e o
     script verificado.
3. **Job Object** com:
   - `KILL_ON_JOB_CLOSE`, sem permissão de escapar do job;
   - limite de memória e de número de processos;
   - tempo máximo.
   Cancelar mata a árvore inteira. A conta separada é a fronteira de segurança de verdade; AppContainer não serve
   para automação de tela.
4. **Pipe da execução:**
   - nome aleatório, primeira instância exclusiva, recusa clientes remotos;
   - ACL só para o serviço e a conta da execução;
   - token de uso único no primeiro quadro;
   - confere o PID do cliente.
   O contrato `automation-events/v1` continua o mesmo, nos dois modos.
5. **Segredos** só na hora:
   - o SDK pede pelo pipe;
   - o serviço pede ao Portal com escopo daquela tentativa;
   - o valor volta pelo pipe;
   - o serviço guarda os valores entregues para **mascarar** logs e saídas antes de enviar.
6. **Prints e logs:** o SDK manda os bytes pelo pipe, o serviço cifra e grava, envia ao Portal e apaga quando o
   Portal confirma.
7. **Ao mesmo tempo:** automação de tela ocupa a máquina sozinha (ADR-019); as de segundo plano rodam em paralelo até
   o limite da máquina (padrão 2).
8. **Limpeza no fim:** a pasta de trabalho e o perfil temporário do navegador. Todas as automações do robô rodam
   como a mesma conta, então o isolamento entre elas é por máquina, não por automação.

O modo agente ganha o que o modo direto já tinha: segredos, e-mail pelo Portal, "parar depois do item" e os itens do
job. Desde a Fase 1, os parâmetros e os itens vêm por HTTPS depois do commit, com a sessão do Agent, pela mesma função
do modo direto; a oferta leva só a contagem (`input_summary`).

## 8. Dois tipos de automação e o plano B

| | Tipo A: executada pelo Agent | Tipo B: modo direto |
|---|---|---|
| Quem lança | O Agent, a cada job | A própria automação (tarefa do Windows), sem depender do Agent |
| Com quem fala | Só com o Agent local, pelo pipe | Direto com o Portal, por HTTPS, com identidade própria |
| Quando usar | Padrão nas máquinas com Agent | Sem Agent (Linux, servidor), ou como plano B quando o Agent falha |
| Exemplo | Automações novas; a Integração Contábil como teste do tipo A | A Integração Contábil hoje |

- **O mesmo pacote roda nos dois tipos.** O SDK já fala os dois modos com o mesmo contrato de eventos (ADR-018). A
  Integração Contábil é o modelo: continua tipo B em produção e serve de exemplo para provar o tipo A.
- **O Agent ajuda no tipo B quando está presente:**
  - instala e atualiza o pacote como qualquer outro;
  - faz o cadastro direto sozinho: pede ao Portal um código preso àquela máquina e automação e o entrega à
    automação, que gera a própria chave, guarda no cofre dela e se registra;
  - o Portal aprova sozinho, porque o código foi pedido por um Agent já aprovado (mesma regra da ADR-023).
  O tipo B nunca depende do Agent para rodar.
- **Plano B, com cadastro pronto e troca com um clique (D20):**
  1. Ao instalar uma automação de tipo A, o Agent também deixa pronto o cadastro direto dela, parado.
  2. Uma tarefa do Windows da conta robô roda o SDK "em espera". Ele consulta o Portal a cada poucos minutos com a
     credencial direta da automação e não pega trabalho.
  3. Se o Agent falhar, um clique no Portal liga o modo direto daquela automação naquela máquina, e o SDK em espera
     passa a pegar os jobs.
  4. Quando o Agent volta, outro clique devolve para o tipo A.
  - O plano B roda a última versão instalada; atualizar fica para quando o Agent voltar.
  - **Limite:** vale para máquina dedicada e para segundo plano. Tela em PC de funcionário depende do Agent para
    abrir a sessão do robô.

## 9. Estado desejado: o Portal manda, a máquina converge

O Portal guarda, para cada máquina, uma **revisão do estado desejado**:

```
máquina MAQ194 — revisão 42
  tipo: dedicada            anel: piloto
  agent: 1.6.0
  runtimes: python 3.13.9 (uv 0.9.x)
  navegadores: chromium do playwright 1.5x
  automações: integracao-contabil 2.3.0 (tipo B), conferencia-fiscal 1.1.0 (tipo A)
  horário da pessoa: —      simultâneas em segundo plano: 2
```

- O núcleo informa no heartbeat a **revisão aplicada** e o estado de cada item: `ok`, `baixando`, `verificando`,
  `preparando`, `aguardando_maquina_livre`, `aplicando`, `em_observacao`, `voltou_para_anterior` ou `falhou` com
  código.
- O Portal só manda uma revisão nova quando ela muda.
- Cada passo é **idempotente**: aplicar a mesma revisão duas vezes não faz nada na segunda.

### 9.1 Automações

- **Pacote imutável por versão.** O venv é montado numa pasta nova (o pip do próprio runtime, `--require-hashes
  --no-index --only-binary :all:`, a partir das wheels que vêm no pacote assinado; ADR-035), testado com import, e só
  então marcado como pronto.
- **O pacote leva o SDK.** Atualizar a automação atualiza o SDK junto, e o `atualizar_sdk.ps1` deixa de existir.
- **Execução em andamento termina na versão em que começou;** as próximas usam a nova (regra do UiPath). Por isso
  automação não precisa esperar a máquina ficar livre.
- **Preparo antecipado:** as versões das automações ligadas à máquina são preparadas antes, para a execução não
  esperar download.
- **Voltar a versão** é um clique no Portal: aponta para a anterior, que ainda está na máquina.
- **Do GitHub à máquina:**
  1. push no GitHub; o Portal já marca "há versão nova";
  2. o CI monta o pacote (código, lock com hashes, wheels `win_amd64`), roda os testes e o `pip-audit`, e envia ao
     Portal;
  3. você clica em Publicar e entra com a conta Microsoft (seção 5.2);
  4. a versão vai para o anel piloto;
  5. depois de 24 h sem problema, vai sozinha para todas (D16).

### 9.2 O Agent

1. O núcleo baixa a versão nova para `recebidos\` e confere a assinatura.
2. **Espera a máquina ficar livre** (estado "drenando"):
   - recusa ofertas novas com o código `AGENT_UPDATING` (na tela, "atualizando");
   - deixa terminar o que está rodando;
   - a qualquer hora, assim que estiver livre (D17);
   - se em 72 h não ficar livre, pede "parar depois do item" e aplica.
3. A tarefa SYSTEM `AplicarVersao` (argumento fixo):
   - confere a assinatura de novo;
   - copia para `versions\<v>\`;
   - troca o ponteiro.
4. O vigia reinicia **só o núcleo**: o serviço não para, nenhum arquivo em uso é sobrescrito e a pessoa no PC não
   percebe.
5. **Período de observação (cerca de 15 min):**
   - o núcleo novo conecta ao Portal informando a versão nova em até 5 min;
   - não cai;
   - passa no auto-teste com a automação de certificação "eco", assinada.
   Se falhar, o vigia volta o ponteiro e informa `voltou_para_anterior`.
6. **O Portal pausa o anel sozinho** no primeiro retorno à versão anterior.
7. **Versão mínima:** o Portal não oferece trabalho a um Agent abaixo dela, e a tela mostra quem está atrasado.

O próprio **vigia** e o **ajudante** só mudam por um MSI novo, aplicado pela mesma tarefa SYSTEM. É o caminho mais
raro e mais arriscado, testado à parte.

### 9.3 Anéis

| Anel | Máquinas | Recebe |
|---|---|---|
| `piloto` | 2 ou 3 máquinas variadas: uma dedicada de tela, um PC de funcionário, uma com Playwright | Versões novas assim que publicadas. |
| `estavel` | todas as outras | Depois de 24 h sem problema no piloto (D16). |

Com até 50 máquinas, percentual não ajuda: anel com nome é mais claro. Cada máquina pode ter uma versão fixa, para
exceções.

## 10. Gerência pelo Portal

**Catálogo fechado de ações.** O Portal manda só a chave; o que cada ação faz está compilado no Agent.

| Ação | O que faz |
|---|---|
| `verificar_agora` | Antecipa a conferência do estado desejado. |
| `drenar` / `retomar` | Para de aceitar ofertas, ou volta a aceitar. |
| `reiniciar_nucleo` | O vigia reinicia o núcleo. |
| `limpar_versoes_antigas` | Apaga versões sem uso, mantendo a atual e a anterior. |
| `enviar_diagnostico` | Manda logs do Agent, sem segredos e sem prints, e o estado local. |
| `cancelar_execucao`, `parar_apos_item` | O que já existe, mais o "parar depois do item" no modo agente. |
| `ligar_modo_direto` / `voltar_ao_agent` | Plano B por automação e máquina (seção 8). |
| `reiniciar_sessao_robo` | Sai e entra de novo com o robô. Desligado por padrão, com confirmação. |

**Telas** (seguindo ADR-020 e `docs/telas/maquinas.md`):
- **Máquinas:** por máquina, tipo, anel, versão do Agent (atual e desejada), andamento da atualização, automações e
  versões instaladas com o tipo (A ou B), identidade forte ou fraca, último sinal, e o botão de cada ação.
- **Cadastro:** pedidos pendentes com o código de conferência.
- **Publicar:** versões que chegaram e esperam assinatura, com o que vai ser assinado e o histórico de assinaturas.
- **Versões do Agent:** histórico, notas, em quais máquinas está, e botões para pausar ou promover o anel.

### 10.1 Janela da máquina (decidido em 30/11/2026)

A janela do Portal Biason deixa de só informar: vira uma área de trabalho compacta, como o Obsidian ou o VS Code com
as suas pastas, onde quem está na máquina vê, dispara e controla as automações. **Ela não controla o serviço** (ninguém
é admin nas máquinas, D6): tudo o que ela faz é um pedido ao Portal, com o login e as permissões da pessoa.

**Três níveis, pelas permissões que o Portal já tem:**

| | Quem | O que vê e faz |
|---|---|---|
| Sem login | qualquer pessoa na máquina | situação (conectado, código de conferência, último sinal), o que roda agora (etapa, progresso, previsão), cada automação com a última situação; **Parar** só quando o robô está na sessão da própria pessoa (Fase 6). Sem logs, sem prints, sem caminhos. |
| Com login | quem tem permissão na automação | **Executar** com o formulário daquela automação (campos da aba Entradas e itens, com os padrões); **Parar**, **Parar depois do item**, **Retomar** (Controlar); **Pendências** com o botão para continuar; fila e próximos agendamentos da máquina; logs e prints só com "Ver telas e logs". Só aparecem as automações que a pessoa vê no Portal. |
| Admin da máquina | quem gerencia Máquinas no Portal | além disso: adicionar e publicar pasta local, abrir pasta, versões instaladas, diagnóstico. |

- **O login é o do Portal** (Entrar com Microsoft, ou e-mail, senha e código), conferido pelo Portal. A sessão da
  janela vale 15 minutos e fecha ao fechar a janela; tirar a permissão no Portal vale na hora; tudo vai para a
  auditoria com o nome da pessoa. Nada de senha local da máquina (seria compartilhada, nunca trocada e adivinhável
  sem limite). Sem conexão com o Portal, a janela só mostra a parte sem login.
- **Executar passa pelo Portal**, mesmo sendo para a própria máquina: o Portal confere com as mesmas regras do botão
  Executar (obrigatórios, formato, itens ativos, permissão) e põe na fila presa a esta máquina. Histórico, auditoria
  e fila continuam sendo um só.
- **Só esta máquina:** a janela lista, executa e controla apenas as automações ligadas àquela máquina e as execuções
  que rodam nela. Outras máquinas e a fila geral ficam no Portal.
- **Como é feita:** a casca é nativa (WinForms, a do ícone de hoje) e mostra a parte sem login a partir do
  `status.json`, mesmo sem o Portal. A parte com login é uma página compacta do próprio Portal dentro de um WebView2
  (já vem no Windows 11, não pesa no instalador): reaproveita a janela Executar, as entradas, os itens, as pendências e
  as permissões, sem um segundo formulário para manter. A página só fala com o Portal; a casca só aceita dela um
  catálogo fechado de pedidos (escolher pasta, abrir pasta, rodar pasta local) e só da origem do Portal.
- **Pouco espaço:** janela estreita; lista em linhas finas com ponto de cor; o detalhe e o formulário abrem no lugar;
  busca com Ctrl+K; o ícone na bandeja mostra o que roda e tem Executar e Parar.

**Pastas locais (Fase 5b).** Além das automações que vêm do Portal (assinadas, só leitura, rodam pela conta robô e
por ordem do Portal), o admin da máquina pode **adicionar uma pasta** do computador, sem copiar, como o VS Code abre
uma pasta. A automação da pasta se cadastra no Portal como "local em MAQ65 · sem assinatura", manda os seus campos e
itens ao conectar (o formulário aparece sozinho) e fala com o Portal pelo Agent, sem token para configurar. **Ela só
roda por quem está na máquina, na conta da pessoa** (botão Rodar ou o próprio terminal): o Portal nunca manda rodar
código sem assinatura (S1). **Publicar esta pasta** empacota a pasta como versão nova, que segue o caminho da seção 5;
assinada, ela passa a ser "do Portal" e a pasta continua como a cópia de trabalho.

**Na máquina:**
- `status.json` público, sem segredos, para o suporte;
- log do Windows (Event Log) próprio;
- logs JSONL com tamanho e prazo limitados.

## 11. O Portal precisa ser arrumado primeiro

Encontrado no levantamento de 26/11. Era pré-requisito, porque um Agent novo não funcionaria de ponta a ponta. **Tudo corrigido na Fase 1** (27/11), com teste.

| Problema | Onde | Correção |
|---|---|---|
| Nenhum caminho grava `agents.machine_id`, e a fila só enxerga Agent com máquina | `fleet`, `dispatch/.../sqlalchemy_queue_view.py` | A aprovação do cadastro liga o Agent à máquina (seção 6). |
| A oferta do modo agente não leva os itens do job | `dispatch/.../scheduler.py` | Parâmetros e itens vêm por HTTPS depois do commit (`/agent-gateway/attempts/{id}/input`), como no modo direto. |
| Rotas `/agents` (tokens, credenciais, atualização) só exigem login | `fleet/api/routes.py` | Permissão por papel, como em Máquinas. |
| Upload de artefato sem autenticação: o id da sessão é a credencial | `storage/api/routes.py` | O upload exige a sessão do Agent que abriu. |
| Download do pacote por URL com token na query, sem identificar o Agent | `catalog/api/imports.py` | O download exige a sessão do Agent; o pacote só vale com a assinatura. |
| Credencial de Agent sem validade; registro público sem aprovação | `fleet/.../registration.py` | Cadastro com aprovação e desafio assinado (seção 6). |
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

## 12. Riscos que continuam (aceitos ou a acompanhar)

- **Conta Microsoft de publicação invadida** (senha e Authenticator): permite assinar. Mitigações:
  - Authenticator com confirmação por número;
  - acesso condicional;
  - alerta a cada assinatura;
  - troca das chaves do cofre pela raiz.
- **Portal invadido na hora da publicação:** nos 10 minutos do token, pode trocar o que você aprova (seção 5.2).
  Mitigação: o alerta e o histórico do Azure mostram cada assinatura.
- **Portal invadido fora da publicação ainda pode:**
  - segurar atualizações;
  - escolher uma versão antiga acima do piso;
  - deixar de mandar trabalho;
  - ver ou alterar parâmetros e segredos das execuções.
  Ele não consegue rodar código que não assinamos.
- **Admin local vence tudo:** lê a senha do robô e usa a chave do TPM por meio do serviço. O TPM impede a cópia, não o
  uso local. A defesa é ninguém ser admin nas máquinas (D6).
- **Acesso físico à máquina dedicada:** quem chega a ela usa a sessão do robô. Mitigações: local controlado e
  BitLocker.
- **PC de funcionário:**
  - no assistido, a pessoa pode mexer na tela e ler os segredos marcados;
  - a peça que abre a sessão do robô roda como SYSTEM na tela de login, por isso tem código mínimo e só muda pelo MSI.
- **Assinar não é revisar:** uma dependência maliciosa do PyPI, assinada por nós, passa. Por isso há revisão do lock
  e `pip-audit` no CI.
- **Antivírus (Sophos):** binários novos, input sintético e prints tendem a gerar alerta. O anel piloto e a
  liberação pelo certificado existem para isso. Não criar exclusões amplas.
- **Automações do robô na mesma máquina confiam umas nas outras:** todas rodam como o mesmo robô.
- **Plano B:** o cadastro direto parado é mais uma credencial na máquina, no cofre do robô (D20).
- **Testes neste PC (D25):** instalação, conta robô e auto-logon no PC de trabalho podem atrapalhar. Mitigações:
  - pedir antes de cada instalação;
  - a desinstalação de teste remove tudo o que o teste criou, inclusive a conta robô e o auto-logon;
  - nunca tocar no que o teste não criou.

## 13. Fases

Cada fase termina com testes reais, a saída deles, o que ficou faltando e uma **parada para aprovação**. Nenhuma
fase é declarada pronta com critério pendente. Nenhuma fase mexe na Integração Contábil em produção sem pedido.

### Fase 0 — Desenho (este documento)

- **Entrega:** decisões de 27/11 (seção 2) e a ADR-024 em `docs/decisoes.md`.
- **Aceite:** aprovação do usuário.

### Projeto do console local da máquina

A reconstrução parte do desenho aprovado em 27/11 e do comportamento atual em
[Janela da máquina](../telas/janela-da-maquina.md). A janela continua limitada à própria
máquina. O Portal mantém o estado global e o Agent informa o que observa localmente.
A casca WinForms hospeda a interface React instalada, no WebView2. Durante a migração,
as funções online continuam acessíveis pela janela atual, com a sessão restrita à máquina.

#### Visão geral

```text
PORTAL BIASON · PC-FISCAL-01       Agent em execução · Portal indisponível
Visão geral │ Execução em andamento                     [ Parar ]
Automações  │ Importação fiscal                         [ Abrir ]
Execuções   │ Etapa  Conferir notas      Item  Nota 1482
Diagnóstico │ Decorrido  04:23           Progresso  63%
            │ Últimas linhas de log
            │ 10:31:08  Lote recebido
            │ 10:31:11  Conferindo nota 1482
            │ Sincronização pendente
            │ Fila da máquina · Últimas execuções
```

A execução vem antes de fila, histórico e contadores. Com execuções simultâneas, cada
cartão identifica a tentativa e tem seu próprio botão **Parar**. No detalhe, a ação fica
no cabeçalho fixo. Quando indisponível, aparece desabilitada com motivo ao lado. Ao
confirmar, o texto identifica a execução selecionada. O cartão exibe **Parando…**
até a confirmação do núcleo.

**Automações** mantém busca, origem, vínculo de pasta, última execução e ações existentes.
**Execuções** oferece histórico e detalhe na janela, com filtros por situação, período e
automação e carregamento por partes. **Diagnóstico** reúne estados do serviço e da
conexão, versão, código da máquina com **Copiar** e sincronização.

Use a identidade do ADR-020 com Arial, tokens Biason e temas claro e escuro. Em janela
estreita, a navegação usa ícones Lucide com rótulos acessíveis e o conteúdo vira uma
coluna. O foco segue navegação, cabeçalho da execução, ações e detalhes. Mudanças de
estado têm texto além da cor. Anuncie mudanças como **Parando…** sem mover o foco nem
anunciar cada linha de log. Referências de padrões de navegação, avisos, progresso e
confirmação. [WinUI Gallery](https://github.com/microsoft/WinUI-Gallery) ·
[Fluent UI React](https://fluent2.microsoft.design/components/web/react) ·
[Conteúdo local no WebView2](https://learn.microsoft.com/microsoft-edge/webview2/concepts/working-with-local-content)

#### Matriz de estados

| Situação | Texto na janela e comportamento |
| --- | --- |
| Portal indisponível, Agent responde | **Portal indisponível.** A navegação continua acessível. Após a integração local, mostre dados e ações que o núcleo autorizar. Para ações do Portal, mostre **Reconecte ao Portal para usar esta ação.** |
| Serviço confirmado parado | **Agent parado.** Mostre **O Agent precisa estar em execução para acompanhar ou parar processos nesta máquina.** Mantenha o estado do Portal separado. |
| Serviço sem resposta, estado desconhecido | **Sem resposta do Agent.** Mostre **Não foi possível consultar a execução nesta máquina.** Desabilite o controle local. |
| Eventos aguardando envio ou confirmação | **Sincronização pendente.** Identifique o resultado local como pendente até a confirmação do Portal, inclusive após reconectar. |
| Consulta local autorizada e vazia | **Nenhuma execução ativa nesta máquina.** Exiba fila e histórico quando disponíveis. |
| Permissão ausente ou vencida | **Sua conta não tem acesso a estes dados** ou **Seu acesso local expirou. Reconecte ao Portal.** Remova detalhes e logs já carregados e bloqueie as ações afetadas. |

#### Dados e ações

| Dado ou ação | Origem e acesso | Indisponibilidade |
| --- | --- | --- |
| Nome, versão, código e estado do serviço | Casca e observação local. Disponível à conta que abriu a janela. | **Código indisponível** com Copiar desabilitado. Só mostre **Agent parado** com confirmação. |
| Conexão e sincronização | Estado informado pelo núcleo. Estado geral visível à conta local. Detalhe por execução exige acesso à tentativa. | **Conexão com o Portal desconhecida** ou **Não foi possível consultar a sincronização**. |
| Tentativas, etapa, item, decorrido e progresso | Núcleo, com autorização efetiva de leitura da conta Windows para a máquina e a tentativa. Dados globais vêm do Portal. | **Etapa não informada**, **Tempo indisponível** e **Progresso não informado** conforme o campo. Oculte item quando ausente e estimativas quando indisponíveis. |
| Logs, imagens e avisos | Logs locais disponibilizados pelo núcleo dentro da retenção e com mascaramento. Logs e imagens online usam a permissão **Ver telas e logs**. Avisos e detalhes seguem o acesso à execução. | **Logs indisponíveis nesta máquina** ou **Sem acesso a telas e logs**. Imagens do Portal dependem da conexão. |
| Fila, contadores, histórico e filtros | Portal, com sessão da máquina e permissões da automação. O histórico local tem o alcance da retenção do núcleo e exige leitura autorizada. | **Fila indisponível sem conexão com o Portal**. Identifique **Histórico desta máquina** e indique quando o período solicitado exceder os dados disponíveis localmente. |
| Parar uma tentativa | Hoje, Portal. Na etapa 4, núcleo valida a identidade da conta Windows, a permissão de controle, seu escopo e validade. O Portal reconcilia o resultado. | **Sem permissão para parar esta execução**, **Acesso local expirado** ou **Agent indisponível**. Durante **Parando…**, bloqueie novo pedido. |
| Cancelar fila, Continuar e Encerrar | Portal, com **Parar e retomar execuções**. | Mostre o motivo de bloqueio por conexão ou permissão. |
| Catálogo, Executar, Rodar e Rodar num terminal | Portal para catálogo, permissões, entradas e pedido de execução. **Executar** exige permissão de executar. Pasta usa confirmação nativa e vínculo da conta Windows, com o fluxo de admissão vigente. | **Conecte-se ao Portal para executar** ou **Pasta não ligada nesta conta**, com **Apontar a pasta** no fluxo autorizado. |
| Adicionar, atualizar, tirar, apontar e abrir pasta | Portal e seletor Windows. Adicionar, atualizar e tirar exigem **Gerenciar máquinas**. Apontar e abrir preservam o fluxo da conta e o vínculo da pasta. | **Pasta indisponível nesta conta** ou **Reconecte ao Portal para gerenciar esta pasta**. |
| Assinar pasta | Portal para aprovação da automação e manifesto. A primeira configuração exige administrador. Casca recebe a senha em diálogo nativo. | **Reconecte ao Portal para assinar** ou **Sem permissão para assinar esta pasta**. |
| Entrar, renovar sessão e sair | Fluxos atuais do Portal e da casca, com sessão limitada à máquina e lembrete protegido pela conta Windows. | **Portal indisponível para entrar**. Ao sair, remova o acesso na janela e informe quando a confirmação do Portal estiver indisponível. |

A conta Windows identifica a pessoa perante o núcleo. O acesso a dados operacionais
locais depende da autorização que será definida e validada na etapa 3. A etapa 4 faz
a validação equivalente para controle. No modo direto, mostre os dados que o Portal
disponibilizar. O controle local exige uma tentativa gerenciada pelo núcleo.

#### Ordem de migração e reaproveitamento

1. **Etapa 2** instala a navegação, a Visão geral e o Diagnóstico básico. Reaproveita
   `AreaDeTrabalho.cs`, `PaginaDoPortal.cs`, tokens do Portal e componentes Button,
   Card, StatusBadge, Modal e Spinner. Mantém o acesso online ao painel atual, login
   e sessão, catálogo e formulários, fila, histórico, detalhes e ações de pasta.
2. **Etapa 3** migra o acompanhamento e o histórico local sobre o canal autenticado do
   Agent. Reaproveita `ConexaoComONucleo.cs`, `ServidorDaJanela.cs`, a apresentação
   de `acompanhar-execucao.tsx` e `execution-log-viewer.tsx`, com dados obtidos pelo
   canal local para as observações e pelo Portal para informações globais.
3. **Etapa 4** migra **Parar** para tentativas sob controle do núcleo. Mantém online
   **Cancelar** na fila, **Continuar**, **Encerrar** e o controle das execuções que o
   núcleo não gerencia.
4. **Etapa 5** verifica a instalação e a atualização, incluindo login, lembrete, sair,
   busca, filtros, histórico e detalhe, `executar-automacao.tsx`, `publicar-pasta.tsx`,
   abertura, vínculo, atualização, remoção, execução e assinatura de pastas. Testa
   também a navegação offline e a parada de uma tentativa real.

### Fase 1 — Portal pronto para o Agent

Só Portal; nada é instalado em máquina.
1. Contratos completos em `contracts/`:
   - os que faltam: `agent.connect`, `agent.command.ack`, `agent.sync_state`, `portal.ack/error/disconnect`;
   - os novos: cadastro, estado desejado, código `AGENT_UPDATING` e ações;
   - testes dos dois lados contra os mesmos exemplos.
2. Simulador de Agent em Python, pelo WebSocket real e com banco descartável.
3. Cadastro novo:
   - pedido pendente com chave pública e código de conferência;
   - aprovação em Máquinas escolhendo ou criando a máquina, o que grava `agents.machine_id`;
   - desafio assinado que vira token curto;
   - revogar ou pôr em quarentena corta na hora;
   - sai o registro `reg_`.
4. As correções da seção 11.
5. Tipo da máquina (dedicada ou PC de funcionário), horário da pessoa e limite de simultâneas no cadastro da
   máquina.
6. Documentos das telas mudadas (`docs/telas/agent.md`, `docs/telas/maquinas.md`).

- **Aceite:**
  - o Agent simulado se cadastra, fica pendente, é aprovado, recebe uma oferta, aceita, recebe o commit, busca a
    entrada (parâmetros e itens) e o pacote, e manda eventos e prints autenticados;
  - um Agent revogado cai na hora;
  - as rotas de Agents recusam quem não tem permissão;
  - a suíte inteira passa.
- **Precisa de você:** só a aprovação.
- **Entregue em 27/11/2026:**
  - contratos reescritos (protocolo 1.0) e validados na entrada e na saída do gateway;
  - cadastro com código de conferência de 10 caracteres digitado pelo administrador;
  - desafio assinado e sessão de 10 min; quarentena e revogação cortam a conexão em menos de 0,2 s;
  - apagar a máquina revoga o Agent dela;
  - todas as correções da seção 11;
  - telas Máquinas e Agents;
  - simulador de Agent em `backend/tools/agent_simulado/` e teste de aceite contra um Portal de verdade
    (`backend/tests/db/test_agent_ponta_a_ponta.py`). Decisões registradas na ADR-025.

### Fase 2 — Publicação segura pelo Portal

1. Formato do manifesto e da declaração de chaves em `contracts/`.
2. Ferramenta da raiz (roda do pendrive, em qualquer PC): cria a raiz cifrada e assina a declaração das chaves do
   Key Vault.
3. Azure:
   - cofre com as duas chaves (Agent e conteúdo);
   - permissão de assinar só para a conta de publicação;
   - Authenticator obrigatório;
   - token de 10 minutos;
   - alerta por e-mail a cada assinatura.
4. Portal:
   - tela Publicar (seção 5.2);
   - recusa servir artefato sem assinatura válida;
   - histórico de assinaturas.
5. Verificação da assinatura em C# (para o Agent) e em Python (para o simulador e o Portal), testadas contra os
   mesmos exemplos.
6. Ensaio de troca das chaves do cofre pela raiz.

- **Aceite:**
  - testes de ataque recusados: sem assinatura, chave errada, arquivo trocado, ZIP truncado, tamanho maior que o
    declarado, versão abaixo do piso, chave fora da declaração, assinatura de outra versão reaproveitada;
  - uma publicação real com a conta Microsoft;
  - o Portal não consegue assinar sem o seu login.
- **Precisa de você:**
  - uma assinatura do Azure, ou autorização para criar;
  - escolher a conta Microsoft que publica e ligar o Authenticator nela;
  - um pendrive para a raiz.
- Se o Azure demorar, a Fase 3 pode vir antes desta. A Fase 4 precisa das duas.

- **Entregue em 27/11/2026:** login "Entrar com Microsoft" (pedido pelo usuário junto com a Fase 2);
  publicação assinada pelo Key Vault com login de novo no botão Publicar; declaração de chaves e
  ferramenta da raiz (`tools/raiz/`); o pacote só vai ao Agent com a cadeia completa conferida;
  conferência em Python e em C# (`agent/`) pelos mesmos vetores (`contracts/release/v1/`). Falta a
  publicação real, que depende da configuração no Entra e no Azure. ADR-026.

### Fase 3 — Agent mínimo: instala, conecta, é aprovado

1. Solução .NET 10 em `agent/`, com vigia e núcleo.
2. Identidade no TPM (P1), com o caminho da identidade fraca.
3. Cadastro pendente e aprovação.
4. Conexão, heartbeat e capacidades.
5. Fila local em SQLite.
6. Recuperação pelo Windows e pelo watchdog.
7. `status.json`, Event Log e logs.
8. Pastas com ACL.
9. MSI (WiX, licença conferida antes, P7) e `PortalBiasonSetup.exe`.
10. Authenticode pela CA interna.

Ainda não executa automação.

- **Aceite, neste PC:**
  - instala e aparece pendente com o código;
  - você aprova;
  - reinicia o PC e mantém a identidade;
  - processo morto volta sozinho;
  - desinstalar não deixa resto;
  - o mesmo com identidade de software (fraca);
  - um clone é detectado.
- **Precisa de você:**
  - autorizar a instalação aqui, com admin;
  - liberar no Sophos Central o certificado da CA interna.
- **Entregue em 30/11/2026** (ADR-028):
  - `agent/src/Biason.Agent.Core` (núcleo), `Biason.Agent.Service` (vigia, o serviço) e `Biason.Agent.Comum`
    (registro JSONL e Event Log, gravação atômica);
  - identidade no TPM como chave de máquina com permissão só do serviço (P1 confirmada neste PC, TPM 2.0); sem
    TPM, chave em software cifrada pela DPAPI da máquina (fraca);
  - cadastro pendente com o código no `status.json`; sessão por desafio e renovação antes de vencer; WebSocket com
    a CA fixada; `agent.connect`, sinal de vida, capacidades; todo comando confirmado (a oferta é recusada com
    `CAPABILITY_UNAVAILABLE`, porque ainda não executa); fila local em SQLite com reenvio pelo mesmo id;
  - cada código de fechamento com a sua espera; o `4000` volta uma vez depois de 10 min com a mesma instância, e é
    assim que o clone aparece (`contracts/protocol/v1/close-codes.json`, `reconectar: depois`);
  - vigia com Job Object (o núcleo morre junto), reinício em 1/5/15/60 s e "travado" pela marca `estado\vivo`;
  - MSI (WiX 5.0.2, MS-RL, sem taxa: P7) e `PortalBiasonSetup.exe`, montados por `agent/build/montar.ps1`;
  - testes: 33 de unidade do núcleo (contra `contracts/`) e 4 de ponta a ponta com o núcleo e o vigia de
    verdade contra um Portal de verdade (`backend/tests/db/test_agent_dotnet.py`): cadastro, aprovação,
    reinício com a mesma identidade, revogação em 1,5 s, clone em quarentena, TPM, núcleo morto de volta em 6 s.
- **Acrescentado em 30/11/2026, a pedido** (ADR-029): o ícone na bandeja (`Biason.Agent.Bandeja`: situação, código
  de conferência e Abrir o Portal; o fim do instalador abre a janela com o código) e o instalador para baixar no Portal
  (vem no projeto, em `agent/instalador/`; Máquinas e Agents baixam). Na instalação de aceite: como LocalService, o Windows recusa chave de máquina
  no TPM; a chave é do usuário do serviço com permissão só dele, e a desinstalação pede ao próprio serviço para
  apagá-la (`sc control PortalBiason 200`).
- **Instalação de aceite neste PC (30/11):** instalou, ficou pendente, aprovado em Máquinas, conectou; núcleo morto
  volta em 8 s, serviço reiniciado em 3 s, serviço morto o Windows sobe de novo em 9 s; atualização 0.1.0 → 0.1.1
  manteve a identidade.
- **Em 30/11/2026, a pedido** (ADR-030): o Agent passa a se chamar **Portal Biason** na máquina (serviço
  `PortalBiason`, pastas, ícone, `PortalBiasonSetup.exe`), para não confundir com o Biason Monitor; e fica **leve**: as
  peças usam o .NET 10 instalado (cerca de 5 MB instalados e Setup de 3,5 MB, contra 290 MB e 93 MB), e o Setup
  instala o .NET 10 Desktop Runtime se faltar. A mesma versão por cima passou a ser atualização (antes era recusada
  como "outro Agent").
- **Aceite em 30/11 (continuação):** reiniciar o PC (o serviço e o ícone voltaram sozinhos, com a mesma identidade);
  desinstalar (nada sobrou, nem a chave do TPM).
- **Aceite concluído em 30/11 com o Portal Biason 0.2.0:** identidade fraca instalada, aprovada em Máquinas,
  conectada e desinstalada sem resto (nem a chave em software).
- **Falta, com você (não trava a Fase 4):** o certificado de assinatura de código da CA interna (Authenticode) e a
  liberação no Sophos (P2); levar o Portal das Fases 1 a 3 para o .81, para onde o instalador aponta.

### Fase 4 — O Agent se atualiza sozinho

1. Versões do Agent e anéis no Portal.
2. Versão desejada por máquina.
3. Download e verificação.
4. Drenagem: recusa com `AGENT_UPDATING`, espera a máquina livre, prazo de 72 h.
5. Tarefa `AplicarVersao`.
6. O vigia troca o núcleo.
7. Observação e auto-teste "eco".
8. Volta sozinho para a anterior.
9. Pausa do anel, versão mínima e promoção automática em 24 h.
10. Tela Versões do Agent.

- **Aceite:**
  - de 0.1 para 0.2 sozinho;
  - uma 0.3 com defeito volta sozinha para a 0.2 e pausa o anel;
  - processo morto em cada passo da troca não quebra (falha injetada, sem cortar a energia deste PC);
  - versão sem assinatura e versão abaixo do piso são recusadas.
- A partir daqui, cada versão do Agent chega às máquinas piloto sozinha.
- **Entregue em 30/11/2026** (ADR-031):
  - **Publicar, neste PC:** `tools/publicacao/publicacao.py` cria a chave `agent` (cifrada com senha, em
    `%USERPROFILE%\Portal Biason - chaves`, nunca no repositório), monta o pedido de declaração para a raiz e assina
    cada versão: ZIP do núcleo (sempre igual para os mesmos arquivos) e manifesto com cada arquivo. O
    `agent\build\montar.ps1 -Publicar` faz isso e grava `agent/versoes/<versão>/`; o instalador passa a levar a raiz
    (`confianca\raiz.pem`).
  - **Portal (Fleet):** lê `agent/versoes/`, confere cada pasta pela cadeia inteira e mostra a recusada com o motivo;
    anel por máquina (`piloto` ou `estavel`); versão nova válida entra no piloto; promoção sozinha em 24 h com pelo
    menos uma máquina nela, ou pelo botão; pausa pelo botão ou na primeira volta para a anterior; estado desejado por
    máquina (`agent.desired_state`) com revisão e reenvio na conexão; o andamento de cada máquina; rotas do Agent para
    baixar o manifesto e o pacote com a sessão; tarefa de 5 em 5 min para o que muda sozinho (`git pull`, as 24 h).
  - **Na máquina:** o núcleo baixa, confere com a raiz pinada, o piso e a sequência, extrai numa pasta parcial,
    confere cada arquivo e pede a troca; recusa ofertas com `AGENT_UPDATING` enquanto troca; conta cada passo ao
    Portal. O vigia confere a versão antes de cada partida, troca o ponteiro, observa (conectar em 5 min, 15 min de
    pé) e volta para a anterior se a versão cair, travar ou não conectar. Nunca volta de versão por ordem do Portal.
  - **Desvio do plano:** sem tarefa SYSTEM `AplicarVersao` nem cópia para Program Files; as versões ficam em
    `ProgramData\Portal Biason\versoes\`, só o serviço escreve e o vigia só sobe o que confere. O auto-teste "eco" e
    a espera pelas execuções (prazo de 72 h) ficam para a Fase 5, quando o Agent executar automações.
  - **Aceite automatizado** (`backend/tests/db/test_agent_atualizacao.py`, vigia e núcleo de verdade contra um Portal
    de verdade): de 0.8.0 para 0.9.1 sozinho em 18 s; a 0.9.2 quebrada caiu na observação, voltou para a 0.9.1 e o
    Portal pausou a versão (o piloto voltou para a 0.9.1); a assinada pela chave de conteúdo ficou recusada no Portal e
    não foi a máquina nenhuma; processo morto em cada passo da troca (baixado, extraído, movido, pedido e, no vigia,
    ponteiro) e a máquina sempre chegou à 0.9.1, sem pasta parcial nem download sobrando. Recusa sem assinatura válida
    e abaixo do piso no próprio Agent: testes de unidade (`agent/tests/Biason.Agent.Core.Tests/VersoesTests.cs`).
- **Falta, com você:**
  - criar a raiz (`tools/raiz/README.md`), a chave do Agent e a declaração (`tools/publicacao/README.md`), enviar a
    declaração em Configurações > Publicação e fazer o commit de `contracts/release/v1/raiz/raiz.pem`;
  - montar o instalador de novo com a raiz (`montar.ps1 -ParaOProjeto`) e instalar nas máquinas piloto;
  - publicar a primeira versão (`montar.ps1 -Publicar`), fazer o commit e levar ao .81 (`git pull`).

### Fase 5 — Executar automações (tipo A) em máquina dedicada

1. ~~Conta `biason-robo` e auto-logon.~~ A conta de quem instalou, e o host de sessão no logon dela (ADR-037).
2. Host de sessão.
3. Job Object e pipe seguro.
4. Python assinado (`python-build-standalone`) e venv por versão, com o pip do próprio runtime (ADR-035).
5. PowerShell e `.exe` como pacotes.
6. Oferta, commit, eventos, cancelar e parar depois do item.
7. Segredos na hora, com máscara.
8. Prints cifrados.
9. ~~Certificados A1 pela conta do robô (P6).~~ Já estão na máquina; o Agent não mexe neles (ADR-037).
10. Limite de simultâneas.
11. Automação de certificação "eco".
12. Janela da máquina (seção 10.1): parte sem login, login do Portal, Executar com as entradas de cada automação,
    controlar, pendências, fila e logs pela permissão.

- **Aceite, neste PC como dedicada:**
  - rodam uma automação de tela, uma de navegador, uma de segundo plano e uma PowerShell;
  - cancelar mata a árvore;
  - segredo nunca aparece em log;
  - cliente estranho no pipe e token repetido são recusados;
  - duas de segundo plano rodam juntas, e a de tela roda sozinha;
  - pela janela, você entra, executa uma automação com as entradas dela e ela roda nesta máquina; para pela janela;
  - sem login a janela não mostra log nem print; quem não tem permissão não vê a automação; sem o Portal, só mostra.

- **Etapa 1 entregue em 30/11/2026** (ADR-034): oferta, commit, lease, entrada, pacote conferido, pasta da tentativa,
  host de sessão com Job Object, eventos, prints e arquivos, cancelar e parar depois do item, PowerShell e `.exe`; a
  `entrada` assinada no manifesto; assinatura das automações neste PC. Aceite automatizado
  (`backend/tests/db/test_agent_execucao_dotnet.py`, núcleo e host de verdade contra um Portal de verdade, na conta de
  quem roda os testes): PowerShell assinado roda de ponta a ponta; cancelar derruba a árvore inteira.
- **Etapa 2 entregue em 01/12/2026** (ADR-035): Python assinado (`tools/publicacao assinar-runtime`, em
  `agent/runtimes/python/<versão>/`), a versão pedida pelo pacote assinado (`.python-version`), venv por versão só com as
  wheels do pacote e `python -I -B`; o SDK fala pelo pipe da tentativa. Aceite automatizado no mesmo arquivo: uma
  automação Python assinada roda de ponta a ponta no venv da versão, e a segunda execução não monta o venv de novo.
- **Etapa 3 entregue em 01/12/2026** (ADR-036): segredos e e-mail no modo agente pelo pipe e pelas rotas da tentativa,
  com máscara no núcleo; prints pelo pipe, cifrados até o envio; "parar depois do item" no modo agente; o eco
  (`agent/eco`), com o montador de pacote Python. Aceite automatizado: o eco roda dois jobs juntos na máquina (venv
  montado uma vez), o segredo chega ao Portal, ao log do Agent e à fila só como `***`, a auditoria registra o Agent, o
  e-mail fica registrado, os dois prints chegam e a pasta cifrada some; parar depois do item termina o item e para.
- **Etapa 4 entregue em 01/12/2026** (ADR-037): sem conta robô; o instalador grava a conta de quem instalou
  (`ContaQueExecuta`), o vigia passa o SID ao núcleo, o host de sessão vem no instalador e sobe no logon (e pelo
  ícone), e as pastas `automacoes`, `runtimes`, `execucoes` e `cifrados` nascem com as permissões certas. Conferido
  instalado neste PC: o host sobe na sessão de `BIASON\diego` e o serviço aceita; o Agent segue conectado.
- **Etapa 5 entregue em 01/12/2026** (ADR-038): a janela da máquina (`/janela/{agent_id}` no Portal, WebView2 no
  ícone, só a origem do Portal, certificado pela CA fixada). Executar preso à máquina; Parar como no Painel. Aceite
  automatizado: `test_janela_da_maquina.py`, `janela-da-maquina.spec.ts` e o certificado pela CA fixada; na máquina,
  com a CA de teste, a janela chega ao Portal, e sem ela recusa.
- **Fechamento em 01/12/2026** (ADR-039): P3 resolvida (Chromium do Playwright no Job Object, cancelar derruba todos);
  os venvs saíram para `ambientes\<hash>` (caminho curto: o Playwright passava do limite de 260 do Windows); o eco é o
  auto-teste da observação: o Portal o manda preso à máquina que entra em observação, o núcleo grava o resultado e o
  vigia volta para a anterior se ele falhar (sem eco publicado, segue como antes).
- **Fase 5 aprovada pelo usuário em 01/12/2026**, com o Agent atualizado neste PC (pasta `ambientes`, auto-teste,
  janela). Fica com ele, para o aceite:
- **Pendente:** o aceite rodando automações neste PC instalado (precisa da chave `conteudo`, do Python e do
  eco assinados) e a janela contra um Portal com o frontend (o de teste em `localhost:8443` só tem a API). O navegador
  ainda não é um artefato assinado (`navegadores\<v>\`): hoje a automação aponta o `PLAYWRIGHT_BROWSERS_PATH` para um
  Chromium já na máquina.

### Fase 5b — Pastas locais na janela

1. Adicionar pasta (admin da máquina): o arquivo de identificação da automação, sem copiar.
2. Cadastro "local nesta máquina · sem assinatura", com campos e itens mandados ao conectar.
3. Rodar na conta da pessoa, pelo botão ou pelo terminal, falando com o Portal pelo Agent.
4. Publicar esta pasta: empacota e manda como versão nova, que espera a assinatura.

- **Aceite:** uma pasta deste PC aparece na janela e no Portal, roda pelo botão com as entradas dela, e o Portal
  não consegue mandá-la rodar; publicada e assinada, passa a rodar pelo Portal na conta de quem usa o computador
  (ADR-037: sem conta robô nem auto-logon).
- **Feita em 01/12/2026, esperando aprovação (ADR-040):** a janela virou uma área de trabalho só; as quatro partes
  acima, com o Rodar também num terminal. A pasta local só roda Python (com o SDK). Testado de ponta a ponta com o
  núcleo de verdade e uma janela simulada no pipe; falta instalar neste PC e rodar com a janela de verdade.

### Fase 6 — PCs de funcionários

1. Protótipo da abertura da sessão do robô na tela de login (P4) e escolha da técnica.
2. Segundo plano como robô, sem tela, com a pessoa trabalhando.
3. Tela sem ninguém: abre a sessão do robô fora do horário da pessoa e fecha no fim.
4. Prioridade da pessoa: termina o item, sai e devolve o resto para a fila, com prazo máximo.
5. Assistido:
   - host de sessão na sessão da pessoa;
   - vínculo do usuário do Windows com o do Portal;
   - "Rodar no meu PC";
   - aviso na tela com o botão Parar;
   - só segredos marcados.

- **Aceite, neste PC como PC de funcionário:**
  - o segundo plano roda com você trabalhando, sem nada na tela;
  - com você desconectado, o robô entra, roda e sai;
  - quando você entra no meio, o robô termina o item e sai;
  - o assistido roda só para você e só com segredo marcado.

### Fase 7 — Automações que se atualizam e plano B

**Preparo de pacote e runtime:** o Portal vincula a versão assinada às máquinas selecionadas e distribui o estado desejado. O Agent informa o andamento por versão. Para Python, prepara o runtime assinado e o venv antes de receber uma execução da automação.

1. Estado desejado por máquina: automações, runtimes e navegadores.
2. Preparo antecipado.
3. Anéis das automações e voltar versão em um clique.
4. GitHub → CI (monta, testa, `pip-audit`) → Portal → Publicar → piloto → 24 h → todas.
5. Execução em andamento termina na versão dela.
6. Tipo B gerido pelo Agent: instala, atualiza e faz o cadastro direto automático.
7. Plano B: cadastro direto pronto e parado, SDK em espera, troca com um clique.

- **Aceite:**
  - uma versão vai do push à máquina piloto sem ninguém na máquina;
  - uma execução em andamento termina na versão antiga;
  - voltar versão funciona;
  - com o Agent parado, um clique faz a automação seguir pelo modo direto, e outro clique volta.

### Fase 8 — Gerência e operação

1. Catálogo de ações (seção 10).
2. Diagnóstico sem segredos.
3. Telas e documentos.
4. Procedimentos escritos para:
   - renovação anual da declaração;
   - troca das chaves do cofre;
   - perda do pendrive ou da conta Microsoft;
   - troca de celular do Authenticator;
   - máquina roubada.

- **Aceite:** cada ação testada com recusa de chave desconhecida, pedido vencido e intervalo mínimo.

### Fase 9 — Piloto e migração

1. Piloto com uma máquina dedicada e um PC de funcionário reais.
2. Integração Contábil:
   - como tipo B gerido pelo Agent;
   - como teste do tipo A, fora da produção até você pedir.
3. Anel estável.
4. Remover o registro antigo e o `atualizar_sdk.ps1`.

- **Aceite:** uma semana de piloto sem intervenção manual e nenhuma regressão na Integração Contábil.

## 14. Como vamos testar o que é difícil de testar

- **Lógica sem Windows:** verificação de assinatura, piso de versão, máquina de estados da atualização,
  reconciliação do estado desejado. Testes de unidade com relógio falso (`TimeProvider`) e plataforma injetada.
- **Contratos:** Portal e Agent testados contra os mesmos exemplos de `contracts/`, sem cópia de schema à mão.
- **Portal de ponta a ponta:** simulador de Agent em Python pelo WebSocket, com banco descartável.
- **Agent de ponta a ponta:** Portal simulado com HTTPS e CA de teste.
- **Instalação, atualização e execução reais: neste PC (D25).**
  - Antes de cada instalação, pedir.
  - O instalador de teste recusa rodar se já houver um Agent que ele não instalou.
  - A desinstalação de teste remove só o que o teste criou.
  - Queda de energia é simulada matando processos em cada passo, nunca cortando a energia deste PC.
- **Ataques:** pacote alterado, assinatura de outra chave, versão abaixo do piso, cliente estranho no pipe, token de
  pipe reutilizado, duas instâncias com a mesma identidade, segredo tentando sair em log.
- **Arquivos de teste em pasta temporária, nunca na pasta real.** Nada em máquina de produção sem autorização.

## 15. Stack e padrões do código

- **Plataforma:** .NET 10 LTS (C#), x64, usando o .NET 10 Desktop Runtime instalado no Windows (o Setup instala se
  faltar; ADR-030). Hospedagem por serviço Windows. Sem biblioteca de
  criptografia de terceiros: `System.Security.Cryptography` (ECDSA P-256, provedor de plataforma para o TPM). O Agent
  não fala com o Azure.
- **Peças:** WebSocket do próprio .NET; SQLite (`Microsoft.Data.Sqlite`) para a fila de saída e a de entrada;
  Python do `python-build-standalone` com `uv`, ambos como artefatos assinados.
- **Publicação:** o Portal chama o Key Vault pela API REST com o token curto da conta de publicação; não guarda
  credencial do Azure.
- **Onde fica:** `agent/` na raiz do repositório, ao lado do Portal, para contratos e testes andarem juntos.
- **Código:**
  - legível: um passo por linha, nomes claros (o oposto das linhas densas do Biason Monitor);
  - `nullable` ligado e avisos tratados como erro;
  - versão do produto num único lugar (no Monitor, cada versão mexia em 21 arquivos);
  - chamadas nativas só com busca de DLL em `System32`.

## 16. Do Biason Monitor: o que levar e o que não repetir

**Levar a ideia:**
- manifesto assinado com chave fora do servidor;
- tarefa SYSTEM de argumento fixo e serviço em `LocalService`;
- recuperação do Windows mais watchdog;
- cadastro com prova privada gravada antes do pedido e código de conferência;
- fila com confirmação por id e quarentena do que vier inválido;
- publicação imutável com o ponteiro gravado por último;
- CA fixada só para a central;
- `status.json` público;
- testes de instalador que recusam rodar se já houver um agente na máquina.

**Não repetir:**
- credencial de 90 dias sem renovação;
- chave de assinatura num arquivo DPAPI de um PC;
- versão escrita à mão em vários arquivos;
- SID e endereços fixos no código;
- MSI montado à mão;
- uma URL da central dentro do MSI (aqui vai como propriedade do instalador);
- sem rollout por anel;
- espera aleatória curta entre tentativas: muitas máquinas tentam ao mesmo tempo;
- linhas de código densas.

## 17. Fontes

- Atualização: [TUF: segurança](https://theupdateframework.io/docs/security/), [Uptane](https://uptane.org/learn-more/design),
  [Elastic Agent: upgrades](https://github.com/elastic/elastic-agent/blob/main/docs/upgrades.md),
  [GitHub runner: SelfUpdater](https://github.com/actions/runner/blob/main/src/Runner.Listener/SelfUpdater.cs),
  [Omaha/Chrome updater](https://chromium.googlesource.com/chromium/src/+/main/docs/updater/functional_spec.md),
  [Fleet: atualizações com TUF](https://fleetdm.com/guides/fleetd-updates).
- Publicação: [Azure Key Vault: chaves](https://learn.microsoft.com/en-us/azure/key-vault/keys/about-keys),
  [Entra ID: validade de tokens](https://learn.microsoft.com/en-us/entra/identity-platform/configurable-token-lifetimes).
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
- Assinatura de código: [requisitos do CA/B Forum](https://cabforum.org/working-groups/code-signing/requirements/).

## Pendências de verificação

| # | O quê | Até quando |
|---|---|---|
| P1 | ECDSA P-256 no Microsoft Platform Crypto Provider deste PC | **Resolvida em 30/11:** funciona (TPM 2.0). No .NET 10 só a chave com nome; a temporária dá NTE_BAD_FLAGS. |
| P2 | Sophos com binários novos, Python e input sintético, liberado pelo certificado | Fases 3 e 5 |
| P3 | Chromium do Playwright dentro de um Job Object sem permissão de escapar | **Resolvida em 01/12:** sobe no Job Object do host de sessão (o sandbox dele cria os jobs próprios dentro), o print chega e "cancelar agora" derruba todos os processos (`test_agent_execucao_dotnet.py`). |
| P4 | Como abrir a sessão do robô na tela de login do Windows 11, sem auto-logon (protótipo) | Início da Fase 6 |
| P5 | Assinatura do Azure, conta Microsoft de publicação e Authenticator | Antes da Fase 2 |
| P6 | Seleção do certificado A1 no Chromium do Playwright com o certificado na conta do robô | Fase 5 |
| P7 | Licença do WiX (a v6 cobra taxa de empresas) | **Resolvida em 30/11:** WiX 5.0.2, MS-RL, sem taxa nem aceite. A 6 e a 7 pedem a taxa (OSMF). |
| P8 | O Key Vault aceita a chamada direto do navegador, ou o Portal repassa o token curto | Fase 2 |
