# Janela da máquina

O aplicativo do Portal Biason (o Agent) na própria máquina (Fase 5c, ADR-041): só as automações e execuções daquela
máquina. Menu à esquerda (**Início**, **Automações**, **Execuções**) e a vista à direita; a execução abre dentro da
janela. Não está no menu do Portal: abre pelo ícone do Portal Biason ou por `PortalBiason.Icone.exe --janela`
(ADR-033, ADR-040).

## O que aparece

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
- **Assinar esta pasta** (menu **…**, para quem aprova a automação): a janela lê a pasta (cada arquivo e o
  `automation.yaml`), o Portal monta o manifesto (tipo `pasta`, versão `<versão>-pasta.N`), a janela confere que ele é
  desta pasta agora e da entrada do `automation.yaml`, mostra o que vai assinar e pede a **senha da chave numa caixa
  dela** (a senha nunca passa pela página nem pelo Portal). **Na primeira vez** (só administrador), a pessoa cria a
  **senha de assinatura** (16 caracteres ou mais, com três tipos, ou 24 ou mais, digitada duas vezes): a janela cria a
  raiz e as chaves `agent` e `conteudo` cifradas com ela em `%USERPROFILE%\Portal Biason - chaves\`, a raiz assina a
  declaração de chaves e o Portal guarda as duas; a assinatura da pasta segue sem pedir a senha de novo. Faltando 30
  dias para a declaração vencer, a mesma senha a renova. Assinada, aparece o selo **pasta local · assinada <versão>** e o **Portal pode pedir a pasta** (Fila,
  Executar do Portal, agendamento), mas só nesta máquina e só enquanto os arquivos forem os assinados.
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

- Tela: `frontend/src/app/janela/[agentId]/page.tsx`, `frontend/src/components/janela/janela-da-maquina.tsx`,
  `frontend/src/components/janela/publicar-pasta.tsx`, `frontend/src/lib/casca.ts` (os pedidos à janela). O
  formulário é `frontend/src/components/automacao/executar-automacao.tsx` (com `maquinaId` e, na pasta local,
  `confirmarLocal`).
- Janela (casca): `agent/src/Biason.Agent.Bandeja/AreaDeTrabalho.cs` (faixa de cima e os pedidos da página),
  `PaginaDoPortal.cs` (o WebView2), `PastasLocais.cs` (as pastas e o pacote do Publicar), `RodadasLocais.cs` (o
  comando confirmado e o processo) e `ConexaoComONucleo.cs` (o pipe `PortalBiason.Janela`). No núcleo,
  `agent/src/Biason.Agent.Core/Execucao/ServidorDaJanela.cs`.
- Pedidos da página à janela (`chrome.webview.postMessage {id, pedido, dados}`, só da origem do Portal): `casca`,
  `pastas`, `escolher_pasta`, `lembrar_pasta`, `esquecer_pasta`, `abrir_pasta`, `ler_pasta`, `rodar_pasta`,
  `empacotar_pasta`.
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
  - `POST /janela/{agent_id}/pastas/{id}/assinatura/pedido` (`{manifesto, arquivos}`) — a versão de pasta e o pedido
    de assinatura; `POST /janela/{agent_id}/pastas/{id}/assinatura` (`{versao_id, envelope}`) — confere a cadeia e
    publica. `GET /janela/{agent_id}` traz `assinada` e `pode_assinar` em cada pasta local.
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
  `agent/tests/Biason.Agent.Core.Tests/PaginaDoPortalTests.cs`, `PastasLocaisTests.cs` e `RodarPastaLocalTests.cs`.
