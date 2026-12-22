# Portal Biason (o Agent do Portal de Automações, .NET 10)

O Execution Plane do Portal de Automações, para Windows 11. Na máquina ele se chama **Portal Biason** (serviço,
ícone, pastas e instalador); não tem relação com o Biason Monitor. Plano e fases: `docs/agent/plano.md`.

Ele instala, se cadastra, é aprovado, fica conectado e **se atualiza sozinho** (Fase 4): a versão nova, assinada no
PC de quem monta (`tools/publicacao`), chega às máquinas pelo anel (piloto primeiro, todas 24 h depois), é conferida
com a raiz que veio no instalador e, se cair ou não conectar, volta sozinha para a anterior. Prepara as versões que o
Portal distribui (baixa, confere a assinatura e os requisitos da máquina, monta o Python e as dependências) e executa
automações na sessão de quem instalou, pelo host de sessão (Fase 5). Sem host de sessão pronto, a oferta de trabalho é
recusada com `CAPABILITY_UNAVAILABLE` (ou `AGENT_UPDATING` durante a troca), que não é falha da automação.

**Leve:** as peças usam o **.NET 10 instalado no Windows** (Desktop Runtime) e ocupam cerca de 5 MB; o
`PortalBiasonSetup.exe` tem cerca de 3,5 MB e instala o .NET 10 sozinho quando a máquina não tem (baixa da Microsoft,
cerca de 60 MB, uma vez; numa máquina sem internet, ponha o `windowsdesktop-runtime-10.0.15-win-x64.exe` ao lado do
Setup).

| Projeto | Executável | O quê |
|---|---|---|
| `src/Biason.Agent.Service` | `PortalBiason.Servico.exe` | O **vigia**: o serviço `PortalBiason` (LocalService com SID próprio). Sobe o núcleo num Job Object (se o vigia morrer, o núcleo morre junto) e o reinicia em 1, 5, 15 e 60 s se cair, ou se parar de marcar `estado\vivo` por 90 s. Qual núcleo: o do instalador (`versao-atual.txt`) ou a versão baixada que o ponteiro (`estado\versao.json`) aponta, **conferida antes de cada partida** (assinatura e cada arquivo); versão nova fica em observação (conectar ao Portal em 5 min, 15 min de pé) e volta para a anterior se cair, travar ou não conectar. Comando 200 (`sc control PortalBiason 200`): apaga a chave do TPM (desinstalação). |
| `src/Biason.Agent.Core` | `PortalBiason.Nucleo.exe` | O **núcleo**: identidade, cadastro, sessão por desafio assinado, WebSocket com o Portal, sinal de vida, capacidades, comandos, a fila local (SQLite) e a atualização: guarda o estado desejado (`agent.desired_state`), baixa a versão pedida, confere com a raiz pinada, o piso e a sequência, prepara em `versoes\` e pede a troca ao vigia (sai com o código 3), contando cada passo ao Portal. |
| `src/Biason.Agent.Bandeja` | `PortalBiason.Icone.exe` | O **ícone** perto do relógio, para quem entrou no Windows (sem admin). A cor diz a situação (verde conectado, âmbar esperando ou sem conexão, vermelho revogado ou em quarentena, cinza parado); um clique (ou `--janela`) abre a **área de trabalho** da máquina: uma janela só, com a faixa da situação, do **código de conferência** (com Copiar) e da versão, e embaixo a página do Portal num WebView2 (só a origem do Portal, certificado pela CA fixada) ou, sem conexão ou aprovação, o cartão da situação (ADR-033/038/040, `docs/telas/janela-da-maquina.md`). Nela ficam as **pastas locais** (ver "Janela e pastas locais"). `--captura <arquivo.png> [--status <status.json>]` desenha a janela sem a página, para os testes de tela. Avisa quando a máquina fica pendente, é aprovada, revogada ou vai para quarentena. Lê o `status.json` e inicia o host de sessão; não controla o serviço. |
| `src/Biason.Agent.Session` | `PortalBiason.Sessao.exe` | O **host de sessão** (Fase 5): sobe no logon e roda na sessão da conta que executa (a de quem instalou, ADR-037) e lança cada automação num Job Object, a pedido do núcleo, pelo pipe da sessão. Ver "Host de sessão" abaixo. |
| `src/Biason.Agent.Comum` | | O que as peças usam igual: registro (JSONL com tamanho e prazo, e o log "Portal Biason" do Windows), gravação atômica de arquivo e o pipe da sessão (`Sessao\`: protocolo e o servidor que o núcleo sobe). |
| `src/Biason.Agent.Confianca` | | Conferência das publicações assinadas (`contracts/release/v1`) e o código de conferência e a mensagem assinada do cadastro (`contracts/enrollment/v1`). Sem dependência de terceiros. |
| `installer/Biason.Agent.Msi` | `PortalBiason.msi` | O MSI (WiX 5.0.2). Exige o .NET 10 Desktop Runtime. |
| `installer/Biason.Agent.Setup` | `PortalBiasonSetup.exe` | Instala o .NET 10 se faltar, depois o MSI, e passa o endereço do Portal. |
| `marca/` | `portal-biason.ico` | A marca do Portal Biason ("B" em blocos, ADR-053): `portal-biason.svg` é a fonte; `node agent/marca/gerar-icone.cjs` gera o `.ico` (do `.exe`, do MSI e do Setup) e o logo da tela do Setup. |
| `installer/confianca/portal-ca.pem` | | A Biason Intranet Root CA (a que assina o certificado do Portal no .81): a única em que o Agent confia para falar com o Portal. |
| `versoes/<versão>/` | | As versões publicadas (`nucleo.zip` + `manifesto-assinado.json`), gravadas por `montar.ps1 -Publicar`. O Portal lê daqui. |
| `tests/` | | xUnit contra os vetores e exemplos de `contracts/` (lidos do repositório, sem cópia). |

A versão do produto e as regras de compilação (nullable, avisos como erro) ficam só em `Directory.Build.props`.

## Na máquina

| Onde | O quê |
|---|---|
| `C:\Program Files\Portal Biason\` | `PortalBiason.Servico.exe`, `PortalBiason.Icone.exe` (e as bibliotecas deles), `versao-atual.txt`, `confianca\portal-ca.pem`, `confianca\raiz.pem` (a raiz que confere as versões novas) e `versions\<v>\PortalBiason.Nucleo.exe` (o núcleo do instalador) |
| `C:\ProgramData\Portal Biason\estado\` | `identidade.json` (onde está a chave e o cadastro; sem segredo), `fila.db`, `vivo`, `versao.json` (o ponteiro: atual, anterior, observação e as versões que voltaram), `estado-desejado.json`, `atualizacao.json` (revisão aplicada, piso, sequência vista) e, só na identidade fraca, `chave-software.bin` (cifrada pela DPAPI da máquina). Só o serviço, SYSTEM e Administradores. |
| `C:\ProgramData\Portal Biason\versoes\<v>\` | As versões que o Agent baixou: `nucleo\`, o envelope assinado e a declaração com que foi aceita. Fica a atual e a anterior. Mesma permissão de `estado\`. |
| `C:\ProgramData\Portal Biason\status\status.json` | Situação, código de conferência, `agent_id`, máquina, instância, último sinal. Qualquer usuário lê. |
| `C:\ProgramData\Portal Biason\logs\` | `nucleo-AAAAMMDD.jsonl` e `vigia-AAAAMMDD.jsonl` (até 10 MB por arquivo, 100 MB e 14 dias no total; aviso e erro sempre com `dados`, e o mesmo aviso repetido em 60 s vira uma linha com a contagem, ADR-069) |
| `C:\ProgramData\Portal Biason\{automacoes,runtimes}\` | Pacotes, venvs e o Python (Fase 5). O serviço altera; os usuários leem e executam. |
| `C:\ProgramData\Portal Biason\configuracoes\<chave>\configuracao.json` | A configuração da automação nesta máquina (Fase 4), preservada entre versões. O serviço altera; os usuários leem. Na máquina que chegou à 0.4.0 só pela atualização automática (sem o instalador criar a pasta), fica em `automacoes\.configuracoes\<chave>\`, com a mesma permissão. |
| `C:\ProgramData\Portal Biason\{execucoes,cifrados}\` | A pasta de cada execução (só o serviço e a conta que executa) e os prints cifrados até o envio (só o serviço). |
| `C:\ProgramData\Portal Biason\{backups,transferencias}\` | Agent 0.5.0, dados das automações: `backups\<chave>\<id>.backup` (com a descrição `.json` ao lado) e `transferencias\<operação>\` (o arquivo exportado ou recebido, apagado no `descartar`; o dump enviado pelo Portal, apagado no fim do `restaurar`). Cada pasta só o serviço e a conta que executa. Ver "Dados das automações". |
| `HKLM\SOFTWARE\Portal Biason` | `PortalUrl`, `ContaQueExecuta`, `PortaDeTransferencia` (DWORD, opcional; padrão 47650) e, se instalado assim, `Identidade=software` |
| `HKLM\...\CurrentVersion\Run` | "Portal Biason": o ícone; "Portal Biason Sessao": o host de sessão (`sessao\PortalBiason.Sessao.exe`). Sobem para quem entrar no Windows |
| Log do Windows "Aplicativo", origem "Portal Biason" | partida, cadastro pendente com o código, conectado, revogado, quarentena, quedas do núcleo |

Situações do `status.json`: `iniciando`, `cadastrando`, `pendente`, `conectando`, `conectado`, `sem_conexao`,
`recusado`, `quarentena`, `revogado`, `substituido`, `protocolo_incompativel`, `erro`, `parado`, `atualizando`,
`desabilitado` (aprovado, mas desabilitado no Portal: `403 AGENT_DISABLED` na sessão). Revogado ou recusado: a janela
oferece **Pedir cadastro de novo** (chave nova, mesma instalação; `docs/telas/janela-da-maquina.md`).

## Host de sessão

O núcleo roda no serviço (LocalService) e não consegue abrir processo na sessão de quem executa. O
`PortalBiason.Sessao.exe` roda nessa sessão, conecta ao pipe `\\.\pipe\PortalBiason.Sessao` e lança por ele.

**Quem executa (ADR-037):** a conta de quem instalou o Portal Biason, sem conta robô nem auto-logon; os certificados já
estão na máquina e o Agent não mexe neles. O instalador grava `HKLM\SOFTWARE\Portal Biason\ContaQueExecuta` (quem rodou
o Setup, ou `CONTA_QUE_EXECUTA=DOMINIO\usuario` na linha de comando, que também serve para trocar). O vigia traduz para o
SID (e guarda a última tradução em `estado\conta-que-executa.sid`, para quando o domínio estiver fora) e passa
`--contas-que-executam` ao núcleo. O host sobe pelo `HKLM\...\Run` no logon de quem entrar (e o ícone o inicia logo
depois de instalar); o núcleo só aceita o host dessa conta. Sem a pessoa conectada, automação de tela é recusada
(`INTERACTIVE_SESSION_UNAVAILABLE`).

- **Pipe** (`Comum\Sessao\ServidorDaSessao`): primeira instância exclusiva, recusa clientes remotos, ACL com controle
  total só para o dono (em produção, o SID do serviço `NT SERVICE\PortalBiason`), leitura e escrita para as contas
  permitidas e acesso negado à rede. O núcleo confere quem conectou pelo token (SID permitido; o `ola` tem de bater com
  o SID e a sessão do token). Um host por sessão do Windows; o novo substitui o antigo.
- **O host confere o servidor** antes de mandar qualquer coisa: o dono do pipe tem de ser o SID esperado e, se der para
  abrir o processo do servidor, o token dele também.
- **Mensagens** (uma linha JSON, até 64 KB): `ola` → `ok`/`erro`; `lancar` → `lancado`/`falhou` (códigos fixos:
  `FORA_DAS_PASTAS_PERMITIDAS`, `EXECUTAVEL_NAO_ENCONTRADO`, `FALHA_AO_CRIAR`, `LIMITE_INVALIDO`, `PEDIDO_INVALIDO`,
  `PASTA_DE_TRABALHO_INVALIDA`); `saida` (até 8 KB por linha, 200 linhas/s); `parar`; `terminou` (`normal`, `parado`,
  `tempo`, `memoria`, `processos`); `vivo` a cada 15 s, 45 s de silêncio derrubam.
- **Cada lançamento**: o executável tem de estar, depois de resolver junções e links, em `ProgramData\Portal
  Biason\automacoes`, `ProgramData\Portal Biason\runtimes` ou ser o PowerShell do Windows; sobe suspenso, entra num Job
  Object (`KILL_ON_JOB_CLOSE`, sem escape, limite de memória e de processos, tempo máximo) e só então anda; ambiente
  mínimo (nada do host) e só os canos de saída herdados. Parar, estourar um limite ou o principal terminar encerram a
  árvore inteira. Se a conexão com o núcleo cair, ou o host morrer, todos os jobs morrem junto.

```
PortalBiason.Sessao.exe [--config PortalBiason.Sessao.json] [--pipe <nome>] [--servidor-esperado <SID>]...
                        [--pasta-permitida <caminho>]... [--logs <pasta>]
```

Logs em `%LOCALAPPDATA%\Portal Biason\sessao\logs\sessao-AAAAMMDD.jsonl` (sem argumentos nem valores do ambiente). Os
testes (`tests/Biason.Agent.Session.Tests`) sobem o servidor e o host de verdade num pipe de nome único, como o
usuário atual.

## Inventário e conferência antes de preparar

Fase 3 (ADR-058). Só quando o estado desejado traz o recurso `inventario` (Portal da Fase 4 em diante), o núcleo manda o perfil da máquina (`agent.profile.updated`, até 256 KB) ao conectar, a cada 6 h,
quando chega uma revisão nova do estado desejado, quando uma versão termina de ser preparada e quando o Portal pede as
capacidades (`agent.capabilities.request`); pedidos seguidos viram um envio só (15 s). O Portal cruza o perfil com os
requisitos das automações antes de distribuir (`Core\Inventario\`, `Core\Requisitos\`).

- **O que vai:** hostname, Windows (nome, versão e build), arquitetura, processador, memória, discos fixos, se a máquina
  tem área de trabalho (Server Core não tem) e o `inventario`: programas instalados (o Uninstall do `HKLM` nas duas
  visões, sem componentes do sistema nem atualizações; até 800), executáveis do App Paths (só o nome e a versão do
  arquivo), runtimes (o Python que o Portal Biason preparou e, da máquina, Python, .NET, .NET Desktop, Java, Node.js,
  Windows PowerShell e PowerShell 7), navegadores (Chrome, Edge, Firefox), drivers ODBC, serviços (o início e, se der,
  o estado), as automações preparadas (e se estão prontas), a conta do serviço, se ela é administradora e o espaço
  livre na pasta de dados.
- **O que nunca vai:** nada do perfil de quem usa a máquina (só o `HKLM`), nenhum caminho (executável em pasta de
  usuário fica de fora), nenhum nome de pessoa (a conta do serviço só sai se for do Windows, como `LOCAL SERVICE`;
  senão, "outra conta") e nenhum conteúdo de arquivo. Passou do limite: sai o fabricante dos programas, depois o fim das
  listas maiores.
- **Conferência antes de preparar:** a versão que traz `requisitos` no estado desejado é conferida com o inventário (de
  no máximo 5 min): os programas obrigatórios pelas regras de detecção e a faixa de versão (`contracts/desired-state/v1`;
  componente sem regras não barra), o modo `tela` ou `navegador` precisa de área de trabalho e cada acesso (`host:porta`
  ou URL) precisa abrir conexão TCP em 5 s (nada é enviado). Faltou algo: o item fica `nao_atende`, com os motivos em
  português (até 20, por exemplo "Achado excel.exe 15.0...: a versão não cabe em >=16."), e não é preparado; a próxima
  volta confere de novo. Sem `requisitos`, prepara como antes.
- **Andamento ao Portal** (`agent.desired_state.status`), a cada mudança: `verificando`, `baixando` (com o progresso,
  no máximo a cada 10 s por item), `preparando`, `ok`, `falhou` (com o código) e `nao_atende`.
- **Download que cai continua de onde parou:** o que chegou fica em `recebidos\<tipo>-<chave>@<versão>.parcial`, e a
  próxima volta pede `Range: bytes=N-` (206 acrescenta; 200 recomeça do zero). Tamanho, SHA-256 e a cadeia são
  conferidos do mesmo jeito; o parcial sai depois de preparado ou se não conferir (e o parado há mais de 7 dias, no
  próximo download).

## Implantação em dez etapas

Fase 4 (ADR-060, `contracts/desired-state/v1/README.md`, "Implantação (Fase 4)"). Cada versão de automação do estado
desejado passa por `diagnostico`, `download`, `integridade`, `ambiente`, `pre_instalacao`, `dependencias`,
`configuracao`, `testes`, `registro` e `disponivel` (`Core\Versoes\PreparoAntecipado.cs`, `Core\Implantacao\`).
O que é contado depende de `recursos` no estado desejado (guardado em `estado\recursos.json`): com `implantacao`, o
andamento leva `etapa`, os estados `testando` e `aguardando_configuracao`, e sai o `agent.implantacao.relatorio` (no
máximo um a cada 2 s; o progresso do download, a cada 10 s); sem ele (Portal antigo), o andamento é o do contrato
básico. O que a máquina faz é o mesmo nos dois casos.

- **Reaproveita** o que ainda vale: pacote já extraído (os arquivos são conferidos de novo), venv marcado como pronto,
  testes aprovados com a mesma configuração.
- **Configuração:** os `valores` do estado desejado vão para `configuracoes\<chave>\configuracao.json`; os campos
  vêm de `.portal/automacao.json` do pacote assinado (o `automation.yaml` lido pelo Portal). Obrigatório sem valor nem
  padrão: `aguardando_configuracao` com `configuracao:<chave>` nos motivos. A marca da configuração é o SHA-256 do
  JSON com as chaves em ordem; mudou, refaz configuração, testes e registro. As execuções recebem o caminho em
  `PORTAL_CONFIGURACAO_ARQUIVO`.
- **Testes de prontidão:** só na versão Python com o SDK (`schema_version` 1.2 ou `testes.prontidao`); sem eles,
  `testes.aplicavel: false` com o motivo e a versão fica disponível. Rodam pelo host de sessão, na conta que executa,
  sem janela: `python -I -B -X utf8 -c <partida> <resultado.json> prontidao <pasta> --json --configuracao <arquivo>
  --evidencias <pasta>` no venv da versão (a partida é o `-m portal_automacoes` com a saída num arquivo), em
  `execucoes\prontidao-<hash>\`, com 2 GB e 64 processos. Tempo: o dos testes mais 2 min, entre 5 min e 1 h.
  Aprovada só com código 0, `pronto: true` e todo obrigatório `aprovado`; o resto é `reprovada` com `READINESS_FAILED`
  e a versão não fica disponível (de novo só depois de 30 min, ou se a configuração mudar). Sem host de sessão, com
  execução na máquina ou na troca de versão do Agent, a etapa fica `aguardando`; enquanto os testes rodam, ofertas novas
  são recusadas com `AGENT_OVERLOADED`.
- **Registro:** `estado\implantacoes.json` (só o serviço) guarda cada versão (`disponivel`, `reprovada`, `nao_testada`
  ou `aguardando_configuracao`), a marca da configuração testada e o resultado dos testes. Oferta de versão que não está
  disponível, ou com a configuração diferente da testada, é recusada com `IMPLANTACAO_PENDENTE` (sem o recurso,
  `PACKAGE_PREPARATION_FAILED`).
- **Log:** `implantacao.configuracao`, `implantacao.configuracoes_reserva`, `implantacao.testes`,
  `implantacao.testes_nao_rodaram`, `implantacao.reprovada`, `implantacao.aguardando_configuracao` e
  `implantacao.registro_ilegivel`; só as chaves da configuração, nunca os valores.
- **Do commit ao lançamento (0.5.3, ADR-089):** confirmado o lease, a entrada da tentativa e as variáveis de ambiente
  são pedidas ao Portal enquanto o pacote e o Python são conferidos; manifesto e declaração de chaves vão juntos. O log
  `execucao.preparo` diz, em milissegundos desde o commit, quando terminou cada passo (`lease_ms`, `pacote_ms`,
  `python_ms`, `entrada_ms`, `ambiente_ms`, `conferencia_ms`, `lancada_ms`).

## Dados das automações

Agent 0.5.0 (`contracts/dados/v1`, ADR-071 e ADR-072; `Core\Dados\`). O Portal coordena as operações nos dados
persistentes de cada automação (backup, restauração, cópia, troca da máquina principal, migração) por passos
`agent.dados.pedido`; o Agent responde o ack `received`, roda o passo fora do tratamento do comando e conta as etapas e o
fim em `agent.dados.andamento` pela fila de saída. O conteúdo dos dados nunca passa pelo Portal nem vai ao log.

- **Um passo por vez em cada automação**; o mesmo `passo` pedido de novo recebe o mesmo andamento final, sem rodar de
  novo. Os passos ficam em `estado\dados.json` (só o serviço; 500 passos, 30 dias); o passo que ficou no meio quando o
  núcleo parou vira `falhou` (`DADOS_ROTINA_FALHOU`) na próxima partida.
- **Rotinas do SDK** (`RotinasDeManutencao.cs`): só as que a versão declara em `manutencao` do `automation.yaml`, como os
  testes de prontidão: `python -I -B -X utf8 -c <partida> <resultado.json> manutencao <ação> <pasta> --json [opções]`
  no venv da versão instalada, pelo host de sessão, na conta que executa, sem janela, com `PORTAL_PASTA_DE_DADOS`,
  `PORTAL_CONJUNTO_DE_DADOS`, `PORTAL_ESTRUTURA_DOS_DADOS` e as variáveis de ambiente da automação (pedidas ao Portal
  como para os testes). Vale só código 0 com `ok: true` no resultado `biason-manutencao/1`.
- **Restaurar, inicializar e migrar** sobre dados que existem: restaurar e inicializar só com `substituir`; antes, um
  backup de proteção em `backups\<chave>\`. Enquanto gravam, as ofertas da automação são recusadas com
  `DADOS_BLOQUEADOS`. A pasta `dados-das-automacoes\<chave>\` nunca é apagada pelo Agent.
- **Bloqueio** (`bloquear`/`desbloquear`, ou `dados.bloqueio` no estado desejado): fica em `estado\dados.json` e
  sobrevive à partida. Com ele, a oferta é recusada com `DADOS_BLOQUEADOS`; papel `usa_principal` com a principal fora,
  ou a última conferência dos dados reprovada, com `DADOS_INDISPONIVEIS` (recusa não é falha; o job volta à fila).
- **Implantação:** na etapa `configuracao`, com o item `dados` no estado desejado, o Agent roda `validar` (se a versão
  declara) com a identidade esperada. Sem dados, outra identidade ou outra estrutura: `aguardando_configuracao` com
  `dados:sem_dados`, `dados:identidade` ou `dados:estrutura`; bloqueio ou principal fora: aguarda sem marcar a versão
  (`dados:bloqueado`, `dados:principal_indisponivel`). A marca do registro inclui o conjunto, a identidade, a
  estrutura, o papel e o tipo: mudou, refaz `configuracao`, `testes` e `registro` (sem refazer o venv).
- **Transferência entre Agents** (`biason-transferencia/1`, `ProtocoloDaTransferencia.cs`, `RemetenteDaTransferencia.cs`,
  `DestinatarioDaTransferencia.cs`): no `exportar`, a rotina de backup grava em `transferencias\<operação>\`, o
  serviço mede o SHA-256 e abre a porta **47650/TCP** (TLS 1.2/1.3, certificado ECDSA P-256 gerado para a operação,
  uma conexão por vez) até a validade, o fim ou o `descartar`; o andamento conta endereços, porta e a impressão
  SHA-256 do certificado. No `receber`, o outro Agent só aceita esse certificado, responde ao desafio com a prova
  `hex(HMAC-SHA256(chave = os 32 bytes do token base64url, desafio ‖ UTF-8(operacao_id) ‖ UTF-8(impressão em hex
  minúsculo)))` (o token nunca vai na conexão), grava em `.parcial`, retoma de onde parou se a conexão cair (algumas
  vezes, com espera crescente, dentro da validade) e confere o SHA-256 inteiro (`DADOS_INTEGRIDADE`, apagando o
  parcial). Antes confere o espaço livre (o dobro; `DADOS_SEM_ESPACO`).
- **Dump enviado pelo Portal** (`restaurar` com `origem.tipo = envio`, ADR-075): o Agent baixa de
  `GET /api/v1/agent-gateway/dados/operacoes/{operacao_id}/envio` com a sessão dele para
  `transferencias\<operação>\envio.dump` (primeiro em `.parcial`), até `tamanho` bytes, com o espaço livre conferido
  antes (a regra do `receber`), e confere o tamanho e o SHA-256 do pedido (`DADOS_INTEGRIDADE`, apagando). O Portal
  sem o arquivo (venceu ou já foi usado) ou sem sessão: recusado com `DADOS_ORIGEM_INACESSIVEL`; o Portal não
  respondeu: falhou com o mesmo código (dá para pedir o passo de novo). O arquivo sai no fim do passo, dando certo ou não.
- **Porta:** `--porta-de-transferencia <n>` no núcleo, ou o DWORD `PortaDeTransferencia` em `HKLM\SOFTWARE\Portal Biason`
  (o vigia repassa). 0 só nos testes (volta da máquina, porta livre).
- **Firewall (MSI 0.5.1):** duas regras de entrada, só a porta 47650/TCP, escopo `LocalSubnet`, perfis domínio e
  particular (`WixToolset.Firewall.wixext` 5.0.2). A regra não depende do caminho do núcleo (as versões que chegam
  sozinhas ficam em `ProgramData\Portal Biason\versoes`). Porta trocada por `PortaDeTransferencia` precisa de regra
  nova feita pela TI. Nenhuma outra regra é mexida. Sem a regra (MSI anterior), o `receber` da outra máquina falha com
  `DADOS_TRANSFERENCIA_FALHOU`.
- **Pastas:** o MSI 0.5.1 cria `dados-das-automacoes`, `quarentena`, `backups` e `transferencias` com escrita só do
  serviço. No MSI 0.5.0 a raiz do `ProgramData\Portal Biason` é só de leitura para o serviço: sem a pasta de topo, o
  núcleo usa `estado\pastas\<nome>` (`PastasDoServico.cs`) e continua nela depois (os dados não "somem" quando um MSI
  novo cria a de topo).
- **Log:** `dados.pedido`, `dados.passo_concluido`, `dados.passo_falhou`, `dados.passo_interrompido`,
  `dados.rotina_falhou`, `dados.bloqueado`, `dados.transferencia_aberta`, `dados.transferencia_queda`,
  `dados.transferencia_integridade`; nunca o token, valores de variáveis nem conteúdo.

## Janela e pastas locais

A página da janela pede à janela um catálogo fechado de coisas da máquina (`AreaDeTrabalho.cs`, só da origem do
Portal): escolher, ler, ligar, abrir e tirar uma pasta (`PastasLocais.cs`; os caminhos ficam só em
`%LOCALAPPDATA%\Portal Biason\pastas.json`, por Agent), rodar e empacotar.

**Rodar uma pasta local (ADR-040):** a janela mostra numa caixa do Windows a pasta e o comando, tirado do `entrypoint` do
`automation.yaml` (só Python, com o `.venv` da pasta ou o Python do computador), e só com o **Sim** passa a
confirmação ao núcleo pelo pipe `\\.\pipe\PortalBiason.Janela` (`ConexaoComONucleo.cs`; as mesmas contas e a mesma
conferência pelo token do pipe da sessão). O núcleo (`ServidorDaJanela.cs`) aceita a oferta local (`automation.local`
na oferta, sem pacote) só com essa confirmação, que vale uma vez por 2 minutos; sem ela recusa com
`LOCAL_NOT_CONFIRMED`. Depois do commit, a tentativa corre como as outras (lease, entrada, pasta da tentativa, canal do
SDK, prints, fim), mas quem lança é a janela, com o comando confirmado, na conta de quem usa o computador
(`RodadasLocais.cs`): `rodar` → `lancado`/`falhou` → `saida` → `terminou`; `parar` derruba a árvore. "No terminal" abre
um console na pasta. O pipe da janela tem outro nome nos testes: `--pipe-da-janela`.

**Assinar versões saiu da janela no 0.5.0 (ADR-070):** quem assina as versões e os runtimes é o Portal, com a chave
de conteúdo dele e a senha digitada uma vez por publicação (ADR-066). A janela só acompanha; `AssinaturaDaVersao.cs`,
`AssinaturaDaPasta.cs` e `ConfiguracaoDaAssinatura.cs` saíram, com os testes deles.

**Assinar esta pasta (ADR-042) não está ligada na janela atual:** desde o console instalado (04/12/2026), a janela não
atende `assinar_pasta` nem `preparar_assinatura`, e a página legada que os pedia não é mais aberta. Assinar uma pasta
nova não existe mais (ADR-070). Rodar uma pasta que já
foi assinada continua: para uma oferta `pasta_assinada`, o núcleo busca o envelope (`attempts/{id}/pasta/manifesto`),
confere a cadeia com a raiz embutida e manda à janela `{arquivos, entrada}`; a janela confere cada arquivo e roda a
entrada assinada, sem confirmação.

**Publicar esta pasta:** a janela zipa a pasta (sem `.git`, ambientes, caches e `.env`, até 50 MB) e a página manda pelo
Importar .zip do Catálogo: vira uma versão nova, que só roda pelo Portal depois de assinada.

## Instalar

```
PortalBiasonSetup.exe                                 (endereço padrão: o Portal da intranet)
PortalBiasonSetup.exe PortalUrl=https://outro.portal
msiexec /i PortalBiason.msi PORTAL_URL=https://portaldeautomacoes.intranet.biason.net [IDENTIDADE=software]
```

Depois de instalado, o **Portal Biason** aparece no menu Iniciar (abre a janela da máquina) e em Configurações >
Aplicativos > Aplicativos instalados, de onde se desinstala (ou botão direito no atalho do Iniciar > Desinstalar).

O instalador também se baixa no Portal, em **Máquinas → Instalar o Portal Biason numa máquina** e em **Agents**: é o
que está em `agent/instalador/`, gerado por `montar.ps1 -ParaOProjeto`. No fim do `PortalBiasonSetup.exe`, **Abrir**
mostra a janela com o código de conferência. Depois, a máquina aparece em **Máquinas → pedidos de cadastro**: confira o
código (na janela do ícone, no `status.json` ou no log do Windows) e aprove.

**Trocar de Portal** (por exemplo, do Portal de um PC para o do servidor): rode o instalador de novo com o endereço
novo (`msiexec /i PortalBiason.msi PORTAL_URL=https://...` ou `PortalBiasonSetup.exe PortalUrl=https://...`). Com o
mesmo instalador já instalado, o MSI reinstala sozinho quando o endereço muda: grava o novo e reinicia o serviço. Sem
`PORTAL_URL`, a atualização mantém o endereço gravado. O Portal novo que não conhece a máquina responde 401 e o Agent
pede cadastro novo com a mesma chave (aprove o código em Máquinas). O certificado do Portal precisa valer pelo Windows ou
pela CA do instalador. Portal fora do ar ou reiniciando (HTTP 5xx, inclusive do nginx) é tratado como sem conexão: o
Agent tenta de novo em segundos, não em 15 minutos.

A mesma versão ou uma maior por cima é atualização (mantém a identidade). O MSI recusa se faltar o .NET 10, ou se já
houver um serviço `PortalBiason` ou a pasta `ProgramData\Portal Biason` que ele não criou. A desinstalação apaga a
chave do TPM e a pasta de dados; a atualização mantém as duas.

## Montar o instalador

Instale as dependências do frontend com `npm ci` em `frontend/`. O instalador compila o console com Node.js
e leva os arquivos produzidos junto do executável da bandeja.

```
.\agent\build\montar.ps1 -ParaOProjeto [-Certificado <thumbprint>]
.\agent\build\montar.ps1 -Publicar [-VersaoMinima 0.3.0]                                 (versão nova para as máquinas)
.\agent\build\montar.ps1 -PortalCa C:\teste\ca.pem -PortalUrl https://localhost:8443      (montagem de teste)
```

O instalador leva a raiz de confiança (`contracts/release/v1/raiz/raiz.pem`, ou `-Raiz`); sem ela, o Agent não
aceita versão nova nenhuma, e o `-ParaOProjeto` recusa. O `-Publicar` assina o núcleo com a chave do Agent deste PC
(pede a senha; `tools/publicacao/README.md`) e grava `agent\versoes\<versão>\`: faça o commit e o Portal distribui.

Sai em `agent\artefatos\<versão>\` (fora do Git): `PortalBiason.msi` e `PortalBiasonSetup.exe`. Com `-ParaOProjeto`, o
Setup também vai para `agent\instalador\` com o `instalador.json`: é o que o Portal oferece para baixar (montagem com
Portal em `localhost` é recusada). A CA padrão é `installer\confianca\portal-ca.pem`. Sem `-Certificado`, os arquivos
saem sem assinatura Authenticode (o SmartScreen e o Sophos podem reclamar).

## Rodar e testar

```
dotnet build agent -warnaserror
dotnet test agent
```

O núcleo e o vigia também rodam em primeiro plano, sem instalar (é como os testes de ponta a ponta usam):

```
PortalBiason.Nucleo.exe --portal https://portal --ca ca.pem --dados C:\pasta [--raiz raiz.pem] [--identidade software] [--nome MAQUINA] [--console]
PortalBiason.Servico.exe --console --nucleo C:\...\PortalBiason.Nucleo.exe --dados C:\pasta --portal https://portal --ca ca.pem [--raiz raiz.pem]
                         [--conectar-em 300] [--observar-por 900]
PortalBiason.Nucleo.exe --apagar-identidade --dados C:\pasta      (o que a desinstalação faz)
```

Os dois param quando a entrada padrão fecha (é assim que o vigia pede para o núcleo parar) ou com Ctrl+C. Só nos
testes: `--falhar-em <passo>` mata o processo de repente naquele passo da troca, uma vez (núcleo: `baixado`,
`extraido`, `movido`, `pedido`; vigia: `ponteiro`).

Os testes de ponta a ponta compilam o núcleo e o vigia e os rodam contra um Portal de verdade (HTTPS com CA de teste,
banco descartável): `backend/tests/db/test_agent_dotnet.py` (cadastro e aprovação, reinício com a mesma identidade,
revogação, clone em quarentena, identidade no TPM e o vigia subindo o núcleo morto) e
`backend/tests/db/test_agent_atualizacao.py` (a atualização sozinha, a versão quebrada que volta e pausa o anel, a
versão mal assinada recusada e o processo morto em cada passo da troca).
