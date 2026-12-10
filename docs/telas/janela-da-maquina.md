# Janela da máquina

O aplicativo do Portal Biason abre pelo ícone da bandeja, pelo atalho **Portal Biason** no menu Iniciar ou por
`PortalBiason.Icone.exe --janela`. Para desinstalar: Configurações > Aplicativos > Aplicativos instalados >
**Portal Biason**, ou botão direito no atalho do Iniciar > Desinstalar.
O console instalado abre sem login e sem rede com **Visão geral**, **Automações**, **Execuções**, **Assinar versões**
e **Diagnóstico**.
O ícone da bandeja, da janela e do instalador é a marca do Portal Biason, o "B" em blocos (ADR-053), com o ponto
da situação no canto. O menu lateral traz a marca no topo, o número de execuções em andamento em **Execuções** e, no
rodapé, a máquina, a versão e a situação do Agent. O cabeçalho mostra o nome da máquina sobre o título da aba e
separa a conexão com o Portal do acesso da conta, com entrada direta em **Diagnóstico**.
O menu lateral fica compacto em janelas estreitas. Em janelas largas, Automações mostra a lista ao lado da ficha de
execução. Em janelas estreitas, a ficha tem botão de volta à lista. Diagnóstico mostra a saúde da máquina, a conta,
o código de conferência em destaque com **Copiar**, a máquina, a versão, a identidade, o último sinal e o endereço
do Portal.

**Visão geral** abre com o resumo da máquina: nome, situação do Agent e do Portal, versão, atalhos e quatro números
(em andamento, na fila, automações disponíveis para a conta e inventário local de pacotes e pastas). Sem Portal, os
números que dependem dele mostram "—" e o motivo, e o aviso de conexão aparece no resumo. Abaixo ficam as execuções
ativas (etapa, item, duração, progresso em destaque, as últimas linhas do log com o nível em cor e **Parar** ao lado
do nome), a atividade recente (as últimas cinco tentativas encerradas nesta máquina) e a saúde da máquina (Agent,
Portal, conta e identidade, cada uma em ordem ou com atenção).
**Execuções** mostra tentativas ativas, tentativas recentes observadas pelo núcleo, a fila da máquina e até 30
execuções do histórico do Portal nos últimos 30 dias.
O console sinaliza eventos pendentes de sincronização. Os logs locais já passam pelo mascaramento do núcleo e são
exibidos enquanto aguardam confirmação do Portal. O histórico online oferece o alcance do Portal.
Tentativa encerrada com erro mostra **O que deu errado** (a mensagem que foi ao Portal) e a **Etapa onde parou** (a
primeira que terminou com erro); sem linhas pendentes, o log indica que já está no Portal.

**Automações** mostra os pacotes preparados no Agent e as pastas vinculadas à conta Windows. Com sessão ativa
no Portal, também reúne as automações disponíveis para a máquina, com busca por nome e os detalhes de cada formulário.
**Executar** preenche os valores iniciais definidos na automação, permite buscar itens por nome ou código e
mantém a seleção quando a busca muda. O formulário solicita os parâmetros aplicáveis e
mostra as recusas de validação nos respectivos campos. A janela pede confirmação do caminho e do comando
para uma pasta sem assinatura. O Portal recebe o pedido para esta máquina e o Agent valida a admissão. A confirmação
do pedido oferece um atalho para **Execuções**.
Sem conexão, o inventário e as observações autorizadas do Agent continuam disponíveis. Novos pedidos
dependem do Portal.

**Assinar versões** lista as versões que o **Publicar automação** do Portal deixou esperando assinatura (do GitHub
ou de uma pasta enviada pelo navegador), só das automações que a conta pode aprovar: a automação, a versão, a origem
(repositório, tag ou ramo e o commit curto) e quando foi criada, cada uma com **Assinar**. Sem nenhuma, aparece
"Nenhuma versão esperando assinatura". **O Portal nunca assina**: a assinatura acontece neste PC, com a chave de
conteúdo guardada em `%USERPROFILE%\Portal Biason - chaves\` e a senha dela.

Ao clicar em **Assinar**, a página manda à janela só o número da versão. A janela:

1. Consulta a situação das chaves no Portal. Se a chave deste PC ainda não está declarada (ou a declaração vence em
   30 dias), um **administrador** digita a senha de assinatura (na primeira vez, cria a senha, digitada duas vezes):
   a janela cria o que falta, a raiz assina a declaração de chaves e o Portal a recebe (ADR-043). Quem não é
   administrador recebe a explicação do que falta. Se a raiz do Portal foi criada em outro PC, a janela não cria
   outra: diz para assinar naquele PC.
2. Pede ao Portal o manifesto da versão e confere, antes de pedir a senha: o hash do manifesto é o do manifesto que
   veio, o tipo é automação, o SHA-256 do pacote, a versão e o commit são os da versão listada. Se algo não bate, nada
   é assinado e a página mostra o motivo.
3. Mostra numa caixa do Windows o que vai assinar: a automação, a versão, o repositório, a tag ou o ramo, o commit
   inteiro, o SHA-256 e o tamanho do pacote, o número de arquivos, como a automação roda, o hash do manifesto e até
   quando o pedido vale. Só com o **Sim** continua.
4. Pede a senha da chave numa caixa dela (a senha nunca passa pela página nem pelo Portal), abre a chave e confere
   que ela é uma das chaves de conteúdo declaradas no Portal. Senha errada pode ser digitada de novo, até cinco vezes.
5. Assina o manifesto e manda o envelope ao Portal, que confere a cadeia e o pacote e publica a versão.

A página mostra o desfecho (assinada, cancelada ou recusada com o motivo do Portal ou da conferência) e atualiza a
lista. Cancelar em qualquer caixa não manda nada ao Portal. Uma assinatura por vez; cada uma pede a senha.

**Assinar esta pasta** (a pasta local assinada, ADR-042) **não está ligada na janela atual**: o console instalado não
tem esse botão e a janela não atende os pedidos `assinar_pasta` e `preparar_assinatura` da interface web legada, que
o Agent não abre mais. O código de conferência da pasta (`AssinaturaDaPasta.ConferirComAPasta`) e as rotas do Portal
continuam, sem uso pela janela.

**Pedir cadastro de novo** (ADR-054): quando o Agent foi **revogado** ou o cadastro foi **recusado** no Portal, a
Visão geral e o Diagnóstico mostram um cartão com esse botão, sem precisar reinstalar nem entrar na conta. O Agent
apaga a chave antiga (o Portal não aceita mais aquela chave), cria outra, guarda o mesmo id da instalação e manda um
pedido novo. O código novo aparece em Diagnóstico, com **Copiar**; quem aprova em Máquinas confere esse código, e o
Portal já sugere a máquina em que ela estava. Aprovado, pendente ou desabilitado não têm o botão.
**Desabilitado no Portal**: o Agent não recebe sessão (`403 AGENT_DISABLED`), mostra "Desabilitado no Portal" e
tenta de novo com espera crescente, até 1 minuto, até alguém clicar em **Habilitar** em Agents.

### Por dentro do console instalado

O botão **Pedir cadastro de novo** manda `recadastrar` ao núcleo pelo pipe da janela. O núcleo só aceita revogado ou
recusado e responde `pedido` ou `indisponivel`; a troca da chave e o `POST /api/v1/agent-gateway/enrollment` são do
núcleo.

A casca consulta `GET /janela/{agent_id}`, `GET /janela/{agent_id}/execucoes`,
`GET /automations/{id}/formulario` e `GET /automations/{id}/itens`, e envia o pedido por
`POST /automations/{id}/itens/pedir-execucao`. A sessão e o destino do pedido ficam na casca.
A aba de automações permite preencher os parâmetros do pedido. A definição do formulário é mantida pelo Catálogo.

**Assinar versões** pede à casca `versoes_para_assinar` (a casca consulta `GET /janela/{agent_id}/versoes-para-assinar`)
e `assinar_versao` com `{versao_id}`. Para assinar, a casca usa `GET /janela/{agent_id}/assinatura`, `POST
/janela/{agent_id}/assinatura` (só quando um administrador declara ou renova as chaves), `GET
/janela/{agent_id}/versoes-para-assinar` (a origem da versão), `POST /janela/{agent_id}/versoes/{id}/assinatura/pedido`
e `POST /janela/{agent_id}/versoes/{id}/assinatura` com `{envelope}`. A resposta à página é `ok` (assinada), `cancelada`,
`recusada` (com a mensagem), `sem_acesso` ou `indisponivel`; nunca leva a senha, a chave nem o envelope.

Para ver dados offline, confirme a conta em **Diagnóstico** enquanto o Portal estiver disponível. O núcleo consulta o Portal
para autorizar a leitura das tentativas desta máquina e associa as permissões ao SID da conta Windows. Ver detalhes
exige **Ver execuções**. Ver logs também exige **Ver telas e logs**. Enquanto o console acompanha execuções com uma sessão válida,
o núcleo reconsulta essas permissões. Offline, o último acesso vale por até 15 minutos desde a consulta.
Sair da sessão e reiniciar o núcleo apagam o acesso local. Quando o serviço está indisponível ou a autorização
vence, a janela retira os detalhes e pede uma nova consulta.

Se o Portal pedir verificação adicional, use o código de seis dígitos enviado ao e-mail da conta. O console
mostra quando o Portal recusa as credenciais ou o código e volta ao login quando a tentativa precisa recomeçar.

**Parar** no console exige a permissão **Parar e retomar execuções** para a tentativa e um lease ainda válido.
O Agent registra quem pediu, encerra a árvore de processos e mostra **Parando…** até confirmar o desfecho local.
Se o Portal estiver indisponível, a confirmação aguarda sincronização. Quando o Portal já tiver encerrado a
tentativa, a janela exibe a situação oficial junto ao desfecho observado nesta máquina.

O Agent abre a interface instalada. Em caso de falha do WebView2 local, a casca mostra a situação da máquina.
O Portal continua disponível separadamente e recebe os dados sincronizados pelo Agent.

## Interface web legada

As seções abaixo documentam a rota legada do Portal durante a migração. O Agent não a abre.

- **Faixa de cima (da janela):** a marca, "PORTAL BIASON · <máquina>", a situação, o **código desta máquina** com
  Copiar e a versão. Sem conexão ou sem aprovação, no lugar da página aparece o cartão da situação.
- **Início:** "Olá, <nome>", os números (rodando agora, na fila, concluídas e com falha nos últimos 30 dias), o que
  roda agora (etapa, item, progresso, previsão, log, **Parar** e **Abrir**), a fila desta máquina com **Cancelar** e as
  últimas execuções (abrem dentro da janela). Sem automação nenhuma, um cartão diz de onde elas vêm e oferece
  **Adicionar pasta**.
- **Automações:** busca e o filtro **Todas / Do Portal / Pastas locais**; cada automação com o selo (assinada ou pasta
  local · sem assinatura), a última execução aqui e **Executar** (do Portal) ou **Rodar** (pasta local), e o menu
  **…** (rodar num terminal, abrir a pasta, atualizar do `automation.yaml`, ver as execuções, tirar desta máquina).
  Clicar abre a automação: o que roda dela, a fila dela e as execuções dela nesta máquina.
- **Execuções:** o histórico desta máquina, com **Todas / Concluídas / Com falha / Canceladas** (com as contagens), o
  período (7, 30, 90 dias ou 1 ano), a automação e **Carregar mais**. Cada linha mostra a situação, quando, quanto
  durou e de onde veio (Executar, Rodar da pasta local, Agendamento, Webhook…).
- **Execução aberta:** a tela de acompanhar do Portal (situação, decorrido, falta, término previsto, progresso,
  etapas com estimativa e tempo real, telas e logs para quem pode ver), com **Parar**, **Continuar** e **Encerrar**,
  sem as saídas para outras telas do Portal (detalhes técnicos, pendências).
- **Assinar esta pasta** (menu **…**): a página legada ainda pede à janela `preparar_assinatura` e `assinar_pasta`,
  mas a janela atual não atende esses pedidos (desde o console instalado, 04/12/2026). **Não funciona hoje**; a
  assinatura que funciona é a de versões publicadas pelo Portal, em **Assinar versões** do console instalado.
- **Pasta local:** **Rodar** e **Rodar num terminal** usam o formulário do Executar; antes de pedir, a janela mostra uma
  caixa do Windows com a pasta e o comando, e só com o **Sim** a execução sai. Pasta que esta conta do Windows não tem
  ligada: "pasta não ligada nesta conta" e **Apontar a pasta**. (Publicar pelo Importar do Catálogo saiu da janela: a
  sessão dela não cria automações.)
- No estreito, o menu fica só com os ícones.

## Quem pode

- **Login da janela** (`/login?janela=<agent_id>`, um cartão "Entrar nesta máquina"): **Entrar com a conta do
  Windows** (o gerenciador de contas do Windows; muitas vezes sem senha) e **Entrar pelo navegador** (o navegador do
  sistema), quando o Portal tem o registro do Agent no Entra (`MICROSOFT_AGENT_CLIENT_ID`); e e-mail e senha (com o
  código, se pedir). O login web da Microsoft e "Esqueci a senha" não aparecem na janela.
- **A sessão da janela é só desta máquina** (claim `janela`): o Portal nega, por padrão, qualquer outra tela, máquina
  ou automação (403 `SESSAO_DA_JANELA`), mesmo para um administrador; Executar pela janela só pede para esta máquina. A
  sessão do Portal da mesma pessoa não muda.
- Cada automação aparece pelas permissões dela: ver execuções ou executar; **Executar**/**Rodar** com "Executar";
  **Parar**, **Cancelar** e **Continuar** com "Parar e retomar execuções".
- **Adicionar pasta**, **Atualizar** e **Tirar** pedem "Gerenciar máquinas".
- **Assinar versões** lista e assina só as versões das automações que a conta pode **aprovar**. Declarar ou renovar as
  chaves deste PC no Portal (a primeira assinatura neste PC) é só de **administrador**.
- A pasta local **só roda por quem está na máquina**: o Portal não consegue mandá-la rodar (nem pela Fila, nem pelo
  Executar do Portal, nem por webhook), e o Agent recusa a execução local que ninguém confirmou na janela
  (`LOCAL_NOT_CONFIRMED`).
- **Fica conectada (ADR-044):** depois do primeiro login, a janela guarda um lembrete do Portal cifrado pela conta do
  Windows (DPAPI, em `%LOCALAPPDATA%\Portal Biason\sessoes\`; a página continua em modo privado e não guarda nada) e
  entra sozinha ao abrir, por 30 dias desde o último uso. Cada lembrete vale uma vez (o Portal devolve outro), só para
  esta máquina; trocar a senha invalida. **Sair** esquece o lembrete no Portal e no PC.

## Na máquina

- A página roda num WebView2 (que já vem no Windows 11). **Do Portal, só abre a página desta máquina
  (`/janela/<agent>`) e o login** (`/login`, `/login/microsoft`): qualquer outra tela do Portal, mesmo trocada por dentro
  pelo roteador da página, volta na hora para a janela da máquina. O resto do Portal é no navegador. Também abre as
  páginas de login da Microsoft (`login.microsoftonline.com`, `login.microsoft.com`), para o "Entrar com Microsoft";
  outro endereço é cancelado com um aviso e janela nova não abre. A página da janela não tem links para outras telas do
  Portal. O login Microsoft só fecha se o retorno configurado no
  Portal for o próprio endereço dele em HTTPS (no servidor, é). Sem DevTools e sem menu do navegador.
- O certificado do Portal vale se o Windows confia nele ou se a cadeia fecha na CA do Portal que veio no instalador,
  para o mesmo nome. Senão, ou sem conexão, a janela diz que não foi possível abrir o Portal (ou que o certificado
  não confere) no lugar da página.
- Os caminhos das pastas ficam só neste computador (`%LOCALAPPDATA%\Portal Biason\pastas.json`, por Agent); o Portal
  guarda só o nome da pasta. A página não escolhe caminho: quem escolhe é a pessoa, no seletor de pastas do Windows.
- A pasta local roda **na conta de quem usa o computador**, com o Python da pasta (`.venv` ou `venv`) ou o do
  computador (`py -3`, `python`). Só Python (`python-module` ou `python-function`, com o SDK). Os eventos vão pelo SDK
  ao Agent, que os manda ao Portal: a execução aparece no Portal com logs, prints e histórico, como as outras.

## Por dentro

- Console local: `frontend/agent-console/` (`console.tsx` com o menu, `assinar-versoes.tsx` com **Assinar versões**)
  e `agent/src/Biason.Agent.Bandeja/ConsoleLocal.cs`. Compila com `node frontend/scripts/compilar-console.cjs <pasta>`.
  O instalador coloca `index.html`, `console.js` e `console.css` em `console\` junto do ícone.
  O WebView2 carrega a página por host virtual, com o diretório instalado como origem dos arquivos.
  Só o documento local pode pedir atualização de estado, cópia do código, catálogo ou operações de sessão.
  A casca consulta o estado do serviço no Windows e lê a situação da conexão do `status.json`.
- A leitura usa o pipe autenticado da janela e o [contrato local v1](../../contracts/agent-window/v1/README.md).
  Durante a sessão online, o núcleo valida a leitura em `POST /janela/{agent_id}/leitura-local`, com os
  identificadores das tentativas observadas.

- Tela: `frontend/src/app/janela/[agentId]/page.tsx`, `frontend/src/components/janela/janela-da-maquina.tsx`,
  `frontend/src/components/janela/publicar-pasta.tsx`, `frontend/src/lib/casca.ts` (os pedidos à janela). O
  formulário é `frontend/src/components/automacao/executar-automacao.tsx` (com `maquinaId` e, na pasta local,
  `confirmarLocal`).
- Janela (casca): `agent/src/Biason.Agent.Bandeja/AreaDeTrabalho.cs` (faixa de cima, os pedidos da página e as
  caixas do Windows da assinatura), `ConsoleLocal.cs` (o WebView2 local e os pedidos aceitos), `AcessoDoConsole.cs`
  (a sessão da janela no Portal), `AssinaturaDaVersao.cs` (a conferência do pedido, o texto da confirmação e o
  caminho do **Assinar**), `AssinaturaDaPasta.cs` (a chave de conteúdo, o hash e a assinatura do manifesto, e a caixa
  da senha), `ConfiguracaoDaAssinatura.cs` (a raiz, as chaves e a declaração, ADR-043), `PastasLocais.cs` (as pastas
  vinculadas), `RodadasLocais.cs` (o comando confirmado e o processo) e `ConexaoComONucleo.cs` (o pipe
  `PortalBiason.Janela`). No núcleo, `agent/src/Biason.Agent.Core/Execucao/ServidorDaJanela.cs`.
- Pedidos do console instalado à casca (`chrome.webview.postMessage {acao, consulta, ...}`, só do documento local):
  `estado`, `copiar_codigo`, `listar`, `logs`, `parar`, `catalogo`, `entrar`, `codigo`, `sair`, `opcoes`, `windows`,
  `catalogo_portal`, `historico_portal`, `formulario`, `itens`, `executar`, `recadastrar`, `versoes_para_assinar` e
  `assinar_versao` (`{versao_id}`).
- Pedidos da página legada à janela (`chrome.webview.postMessage {id, pedido, dados}`): `casca`, `pastas`,
  `escolher_pasta`, `lembrar_pasta`, `esquecer_pasta`, `abrir_pasta`, `ler_pasta`, `rodar_pasta`, `empacotar_pasta`,
  `preparar_assinatura` e `assinar_pasta`. A janela atual não abre essa página nem atende esses pedidos.
- API:
  - `GET /janela/{agent_id}` — a máquina, as automações que ela roda e que a pessoa vê (com o que pode fazer em cada
    uma), as pastas locais dela (`locais`), se a pessoa gerencia máquinas (`pode_gerenciar`), o que roda, a fila e as
    últimas execuções aqui (`ultimas`). Esta máquina roda a automação quando o Agent está habilitado e a versão
    publicada mais recente está assinada, ou quando há instância direta aprovada dela aqui. 404 se o Agent não existe,
    foi revogado ou não tem máquina.
  - `POST /janela/{agent_id}/pastas` (`{pasta, manifesto}`) — registra ou atualiza a pasta local: automação
    `<chave>-local-<máquina>`, "<nome> (local · <máquina>)", entrada `local`, versão publicada sem pacote. 422 se o
    `automation.yaml` não vale.
  - `DELETE /janela/{agent_id}/pastas/{automation_id}` — tira a pasta desta máquina (a automação é arquivada).
  - `POST /automations/{id}/itens/pedir-execucao` com `maquina_id` — o Executar preso à máquina; com `local: true`, o
    Rodar da pasta local (só da pasta desta máquina; 422 em outra máquina, sem máquina ou vindo de webhook/pendência).
  - `GET /janela/{agent_id}/assinatura` — a raiz, a declaração vigente (com as chaves públicas), a próxima sequência e
    `pode_configurar` (administrador); `POST /janela/{agent_id}/assinatura` (`{raiz_pem, declaracao}`) — sem raiz no
    Portal, grava a raiz depois de conferir que a declaração é dela; depois, só recebe a declaração (ADR-043).
  - `GET /janela/{agent_id}/versoes-para-assinar` — `{pronta, versoes}`: `pronta` diz se o Portal tem a raiz e uma
    declaração válida com chave de conteúdo; cada versão traz `versao_id`, `automation_id`, `automacao`, `versao`,
    `repositorio`, `commit`, `tag`, `ramo`, `pacote_sha256` e `criada_em` (só das automações que a pessoa aprova).
  - `POST /janela/{agent_id}/versoes/{id}/assinatura/pedido` (sem corpo) — o pedido de assinatura (vale 24 h): o
    manifesto, `hash_do_manifesto`, `chaves_declaradas`, `expira_em` e o resumo. `POST
    /janela/{agent_id}/versoes/{id}/assinatura` (`{envelope}`) — confere a cadeia e o pacote e publica
    (`situacao: "assinada"`). As recusas vêm como `{erro, codigo, motivo}`. Pedem "aprovar" a automação.
  - `POST /janela/{agent_id}/pastas/{id}/assinatura/pedido` (`{manifesto, arquivos}`) e `POST
    /janela/{agent_id}/pastas/{id}/assinatura` (`{versao_id, envelope}`) — a assinatura da pasta local; existem no
    Portal, mas a janela atual não as usa (veja **Assinar esta pasta**).
  - `GET /janela/{agent_id}/execucoes` (`situacao`, `automacao`, `dias`, `antes`, `limite`) — o histórico desta máquina,
    com o resumo do período.
  - `POST /auth/login` e `POST /auth/codigo` com `janela` — o login da janela; `POST /auth/microsoft/janela`
    (`{id_token, janela}`) — a conta do Windows ou o navegador; `GET /auth/opcoes` traz `janela_microsoft` (o
    locatário e o registro público do Agent) quando configurado. O login da janela devolve `lembrete`;
    `POST /auth/janela/renovar` (`{lembrete, janela}`) troca por uma sessão nova (e outro lembrete) e
    `POST /auth/janela/esquecer` (`{lembrete}`) o invalida (Sair).
  - `GET /execucoes/{id}/acompanhar|logs|avisos|imagens/...` e `POST /fila/execucoes/{id}/parar|continuar|encerrar` —
    as do Portal, que a sessão da janela só usa para execuções desta máquina.
  - `POST /fila/execucoes/{id}/parar` — Parar (o mesmo da Fila).
  - `GET /painel/avisos` — atualiza a página quando algo muda.
- Testes: `backend/tests/db/test_janela_da_maquina.py`, `backend/tests/db/test_agent_execucao_dotnet.py` (a pasta
  local de ponta a ponta com o núcleo de verdade), `frontend/e2e/janela-da-maquina.spec.ts`,
  `agent/tests/Biason.Agent.Core.Tests/ConfiancaDoPortalTests.cs`, `PastasLocaisTests.cs`, `RodarPastaLocalTests.cs`,
  `AssinarVersaoTests.cs` (a conferência do pedido, cancelar, chave não declarada e o envelope que o Agent aceita) e
  `ConfigurarAssinaturaTests.cs`; no Portal, `backend/tests/db/test_publicar_por_rascunho.py` (a janela lista, pede o
  manifesto e assina).
