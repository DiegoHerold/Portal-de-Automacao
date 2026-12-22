# Configurações

As preferências de cada pessoa: o menu, os avisos que recebe, a senha e os navegadores confiáveis, a aparência. Também leva à integração com o GitHub, usada para publicar automações dos repositórios, e (só administrador) à publicação assinada.

Fica sempre no rodapé do menu, fora das categorias.

## O que aparece

Quatro abas à esquerda, e uma quinta, **Publicação**, só para administrador. A aba aberta fica no endereço (`/settings#menu`, `#notificacoes`, `#conta`, `#sistema`, `#publicacao`), então links e o sino levam direto a ela. A volta da Microsoft pode trazer mais coisa depois da aba (`#publicacao&pedido=...`): a tela lê e tira do endereço.

Em tela larga, o título e as abas ficam parados: só o conteúdo da aba rola, e cada aba abre do topo. No celular, a página rola inteira e as abas ficam numa linha acima do conteúdo.

### Menu e atalhos

- Todas as telas que o papel da pessoa abre, agrupadas como no menu, com uma frase do que cada uma faz e o link para abrir.
- Em cada tela, a chave **No menu / Fora do menu**.
- A contagem "N de M no menu" e o botão **Restaurar padrão**.
- A dica de que a ordem se muda arrastando no próprio menu (ou Alt+seta no item).
- Sem **Detalhes técnicos** (ADR-082): só as sete abas de trabalho, cada uma com "Sempre no menu" (sem a chave) e
  frases sem máquinas nem versões. A busca (⌘K) também só acha essas abas.

### Notificações

Ter acesso a uma informação não liga aviso dela (ADR-095). Cada pessoa escolhe, por acontecimento, **de quem**
receber e **por onde**. O perfil só decide quais acontecimentos aparecem para escolher.

- **E-mail para os avisos**: o endereço que recebe os e-mails desta pessoa (vazio: o e-mail da conta). Não há
  endereço geral de TI. Ao lado, o estado do envio: desligado ou incompleto no Portal (os avisos ficam só no sininho)
  ou ligado.
- Grupo **Execuções** (todos):
  - **Intervenção humana necessária**: uma execução ou item precisa de alguém (CAPTCHA, informação, documento,
    conferência). Um aviso por motivo e execução; o CAPTCHA (ADR-094) sai na hora e o e-mail traz o print da tela.
    De quem: Não receber, Minhas execuções e pendências atribuídas a mim, Automações selecionadas, Todas as
    automações às quais tenho acesso.
  - **Execução concluída**: terminou com sucesso ("48 itens processados").
  - **Execução com falha**: terminou com erro, parte dos itens com falha, tempo esgotado, perdida, ou foi encerrada
    pelo Portal. Um aviso só, com o resumo; nunca falha e concluída juntas. Cancelada por uma pessoa não avisa.
  - Para concluída e falha, "Minhas" é **Minhas execuções e agendamentos**: as que a pessoa pediu e as dos
    agendamentos que ela criou.
- Grupo **Administração e infraestrutura** (só aparece o que a pessoa pode usar):
  - **Resultado de distribuição** (quem distribui versões): um aviso por distribuição, concluída ou com pendências.
    De quem: Não receber, Distribuições iniciadas por mim, Todas as distribuições às quais tenho acesso.
  - **Máquina ou Agent indisponível** e **Fila sem processamento** (administradores e gestores): Não receber ou
    Receber alertas de infraestrutura. Máquina: um aviso por queda (desativada ou em manutenção não avisa).
    Fila: só quando há execuções esperando por um motivo anormal há 15 min; máquinas ocupadas não contam.
- Cada acontecimento tem **No portal** (sininho) e **Por e-mail**. "Não receber" desliga os dois; os dois desligados
  também valem como não receber.
- **Automações selecionadas** abre a lista das automações que a pessoa vê, com busca.
- **Salvar preferências** e **Restaurar padrão**.
- Padrão de quem nunca escolheu: Minhas para intervenção, concluída e falha (e distribuições iniciadas por mim, para
  quem distribui), só no portal; infraestrutura desligada. Vale igual para operador, gestor e administrador.

### Sininho de notificações (no topo, em todas as telas)

- O número mostra só as não lidas e some quando não há nenhuma. Atualiza na hora (aviso novo, lida, não lida),
  também em outra aba ou aparelho, e relê ao voltar a conexão.
- O painel tem **Notificações**, o atalho para estas preferências, **Fechar**, os filtros **Todas** e **Não lidas**,
  **Marcar todas como lidas**, a lista e **Carregar anteriores**.
- Cada aviso: ícone do tipo, título, resumo, há quanto tempo, a ação ("Ver pendência", "Ver execução"...) e o botão
  de marcar como lida ou não lida, sem abrir. Abrir um aviso marca só ele como lido. Abrir o painel não marca nada.
- Fecha pelo próprio sininho, pelo X, clicando fora, com Esc, ao abrir um aviso e ao mudar de tela.
- Ler um aviso não resolve a pendência nem mexe na execução ou na distribuição. Pendência já resolvida por outra
  pessoa aparece como **Já resolvida**; execução que já terminou, **Execução já encerrada**.
- Os avisos antigos saem sozinhos pela limpeza do sistema (Governança › Limpeza, "Notificações", 7 dias por padrão).

### Conta e aparência

- **Sua conta**: nome, e-mail e papel (só leitura; quem muda é quem gerencia Usuários).
- **Senha e acesso**:
  - **Trocar a senha**: senha atual, senha nova e repetir, com as regras mostradas enquanto se digita.
  - **Navegadores confiáveis**: onde a pessoa marcou "Confiar neste navegador", com desde quando e até quando vale, e o botão **Esquecer todos**.
- **Conta Microsoft** (só com o login Microsoft ligado no Portal):
  - não ligada: "Ligue a sua conta Microsoft da Biason para entrar no Portal com ela, sem senha nem código por e-mail." e o botão **Ligar conta Microsoft**;
  - ligada: "Ligada desde 27/11/2026" e "No login, use Entrar com Microsoft. Para desligar, fale com quem gerencia os usuários.";
  - na volta da Microsoft: o aviso "Conta Microsoft ligada" ou o motivo da recusa (conta já ligada a outra pessoa, conta já ligada a outra conta Microsoft, conta de outra organização, venceu, Microsoft fora do ar).
- **Aparência**: Claro ou Escuro.

### Sistema (só administrador)

- Endereço da API, o modo de autenticação (token JWT no cabeçalho) e o link **Gerenciar integração** do GitHub App (abre `/settings/integrations`).
- Só para o papel `admin` (como Publicação); para os outros a aba não aparece e `#sistema` abre Menu e atalhos.

### Publicação (só administrador)

A publicação assinada (Fase 2 do Agent novo): uma versão só vai para as máquinas com o manifesto assinado pelo Azure Key Vault, com uma chave que a raiz de confiança declarou (`contracts/release/v1`). Quem assina é a conta Microsoft de publicação, em Automações › Técnico › **Assinar e publicar** (ver [Automações](automacoes.md)).

Enxuta: mostra o que vence e quando renovar.

- **Aviso no topo**, só quando falta algo: o que falta no `.env` (só os nomes, nunca os valores) e "Raiz de confiança não criada" (enquanto `contracts/release/v1/raiz/raiz.pem` não existir, nada é publicado).
- **O que vence**, uma linha cada, com a data e a situação ("Em dia: faltam N dias"; "Renovar: faltam N dias" em âmbar a 30 dias do fim; "Venceu há N dias" em vermelho):
  - **Segredo do Login Microsoft** e **Segredo da Publicação**: os segredos dos dois registros no Entra. O Portal não lê a validade no Entra: a data vem do `.env` (`MICROSOFT_LOGIN_SEGREDO_VENCE_EM` e `MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM`, AAAA-MM-DD), posta junto com o segredo. Sem a data: "Data não informada"; fora do formato: o nome da variável; registro desligado: "Desligado".
  - **Declaração das chaves**: até quando vale a declaração assinada pela raiz do pendrive, "Nenhuma enviada", ou o código quando não vale (vencida, de outra raiz).
- **Como renovar um segredo no Entra** (fechado): novo segredo de 24 meses, trocar segredo e data no `.env`, reiniciar, testar e só então apagar o antigo.
- **Como renovar a declaração das chaves** (abre sozinho quando falta, venceu ou faltam 30 dias):
  1. **Preparar declaração**: leva ao login Microsoft da conta de publicação (pede a senha de novo); o Portal lê as duas chaves públicas do Key Vault e monta o pedido. Na volta, aparece "Pedido pronto" com **Baixar pedido-de-declaracao.json**. Desligado enquanto o `.env` estiver incompleto. Sem o Key Vault, a tela mostra o comando que gera o pedido no PC de quem monta o Portal Biason, com a chave guardada lá e a sequência seguinte (`python tools/publicacao/publicacao.py pedido --sequencia N`).
  2. **Assinar no pendrive**: o comando da ferramenta da raiz (`tools/raiz`), que mostra cada chave (papel e key_id) e pede confirmação e a senha.
  3. **Enviar declaração assinada**: escolhe o `declaracao.json`; o Portal confere com a raiz do repositório antes de valer. Aceita: "Declaração nº N valendo"; a mesma de novo: "já estava valendo"; recusada: o motivo (não é uma declaração, outra raiz, vencida, sequência não maior que a vigente).

O estado de cada versão (aguardando, assinada, sem assinatura) fica na própria automação, em Técnico › Versões.

## O que dá para fazer

- **Ligar ou desligar uma tela no menu**: vale na hora. A escolha (e a ordem) fica **neste navegador**. **Restaurar padrão** volta itens e ordem ao padrão. Uma tela fora do menu continua acessível por aqui.
- **Salvar preferências**: grava, por acontecimento, de quem e por onde. O Portal confere tudo de novo ao gerar cada aviso: o que a pessoa desligou não chega, e só chega o que ela pode ver.
- **Trocar a senha**: pede a senha atual. Regras da senha nova: 8 a 128 caracteres, não ser um caractere repetido, não conter o nome do e-mail, e ser diferente da atual. Ao trocar, os navegadores confiáveis e os links de senha pendentes deixam de valer, e chega um e-mail avisando da troca.
- **Esquecer todos** os navegadores: no próximo login, todos pedem o código por e-mail.
- **Ligar conta Microsoft**: leva à Microsoft, que pede para escolher a conta; na volta, o Portal grava a ligação e a pessoa passa a poder usar **Entrar com Microsoft** no login. Regras:
  - só a própria pessoa liga, já logada (o login com senha e código é o canal verificado). Quem tem o mesmo e-mail no Portal e na Microsoft nem precisa: o primeiro **Entrar com Microsoft** liga sozinho (ver [Login](login.md));
  - só conta da organização configurada no Portal;
  - uma conta Microsoft liga a uma pessoa só; uma pessoa tem uma conta Microsoft só. Para trocar, quem gerencia os usuários desliga e a pessoa liga de novo;
  - o pedido vale 10 minutos, uma vez, e só neste navegador;
  - vai para a auditoria (`conta_microsoft.ligada`; recusa: `conta_microsoft.ligacao_recusada`, com o motivo).
- **Aparência**: guarda o tema neste navegador.
- **Preparar declaração** (Publicação): o pedido de login vale 10 minutos, uma vez e só neste navegador; só a conta Microsoft do publicador (`PUBLICACAO_OID_DO_PUBLICADOR`) é aceita (outra conta: "não é a conta de publicação"). O pedido vai para a auditoria (`publicacao.declaracao_preparada`; recusa: `publicacao.login_recusado` ou `publicacao.declaracao_recusada`). Nenhum token da Microsoft fica guardado.
- **Enviar declaração assinada**: até 64 KB; vai para a auditoria (`publicacao.declaracao_recebida` ou `publicacao.declaracao_recusada` com o código).

## Integrações (GitHub)

Em `/settings/integrations`, o cartão **GitHub** lista as conexões usadas para publicar automações dos repositórios (Automações › Publicar automação, origem GitHub; e a importação antiga).

- Sem conexão: "Nenhuma conexão com o GitHub" e o botão **Conectar com token** (a ação principal). Com conexões, o mesmo botão fica no alto do cartão.
- **Conectar com token** (desde 09/12/2026; token *fine-grained*, só leitura): a tela mostra o passo a passo, com o link para criar o token no GitHub (github.com/settings/personal-access-tokens/new):
  1. **Resource owner**: a conta ou a organização dos repositórios;
  2. **Expiration**: uma validade (o Portal avisa 15 dias antes de vencer);
  3. **Repository access**: **Only select repositories**, com os repositórios das automações;
  4. **Repository permissions**: **Contents: Read-only**, nada além disso;
  5. **Generate token**, copiar o token (começa com `github_pat_`) e colar na tela, com um **Nome** para a conexão (ex.: Automações da Biason).
  - O Portal confere com o GitHub antes de gravar: de quem é o token, até quando vale e quantos repositórios enxerga. Token clássico (`ghp_`…) é recusado com o porquê (dá acesso a todos os repositórios); token errado, vencido ou revogado também. Token que não enxerga nenhum repositório entra, mas fica com a conferência em falha.
  - O token só vai no corpo do pedido, fica cifrado no banco (a mesma chave dos segredos, `GOVERNANCE_LOCAL_ENCRYPTION_KEY`) e nunca volta à tela; o campo é limpo depois de conectar.
- Cada conexão mostra:
  - o nome (ou o login), a conta (**Conta** ou **Organização** e o login) e como entrou: **Token**, **Pelo código** ou **GitHub App**;
  - a situação: **Ativa**, **Vence em breve** (15 dias ou menos), **Vencida**, **Falhou** (a última conferência deu erro) ou **Desativada**;
  - a validade (só no token): "Vale até dd/mm/aaaa · vence em N dias", "Venceu em …: troque o token" ou "Sem data de validade";
  - a última conferência e o que o GitHub disse (ex.: "Conferida há 2 h: 3 repositório(s) com acesso");
  - quantas automações publicam por ela ("N automações usam").
- Ações de cada conexão:
  - **Testar**: confere de novo com o GitHub (conta, validade e repositórios) e mostra o resultado. Não aparece na desativada.
  - **Trocar token** (só conexão por token): o token novo precisa ser da mesma conta do GitHub; de outra conta, é recusado com o porquê (as automações ligadas perderiam o acesso). As automações continuam ligadas à mesma conexão.
  - **Desativar**: pede confirmação e diz o que acontece (o Portal deixa de preparar versões por ela; as versões já publicadas continuam valendo; nada é apagado). **Reativar** volta a usar o mesmo token. Preparar pela conexão desativada é recusado ("reative em Configurações > Integrações > GitHub").
  - **Apagar** (lixeira): só aparece quando nenhuma automação usa a conexão; pede confirmação. Com automações ligadas, o backend recusa (409) e pede para desativar em vez de apagar. Para cancelar o token também no GitHub, apague-o em github.com/settings/personal-access-tokens.
- **Conectar pelo código (conta pessoal)** (o botão secundário, embaixo; desde 04/12/2026): a tela mostra um código grande, com **Abrir o GitHub** (github.com/login/device, em outra aba) e **Copiar código**. A pessoa entra com a conta dela no GitHub, digita o código e autoriza; a tela confere sozinha no ritmo que o GitHub pede e mostra a conta conectada. Código vencido (15 min) ou autorização recusada: a tela avisa e oferece **Pedir outro código**. A mesma conta de novo só troca o acesso guardado.
  - **Primeira vez, sem Client ID**: em vez do código, a tela mostra o passo a passo para registrar o Portal no GitHub uma vez (abaixo) e um campo para colar o **Client ID**. Salvou: já pede o código. Com o Client ID colado na tela, aparece **Trocar o Client ID**.
  - A conta enxerga os repositórios dela, os em que colabora e os das organizações de que faz parte. Organização com restrição a aplicativos de terceiros precisa aprovar o OAuth App (o GitHub mostra o pedido ao dono). Para revogar também no GitHub, use github.com/settings/applications.
- GitHub App (o caminho antigo, se configurado): o GitHub avisa o Portal (webhook) quando o App é desinstalado, suspenso ou reativado, e quando há `push` num repositório: as automações importadas daquela pasta e branch ficam marcadas com atualização disponível. Conta pelo código não tem webhook: a atualização aparece ao sincronizar a automação.

### Registrar o Portal no GitHub (conectar pelo código)

Feito uma vez, por quem administra o GitHub da empresa:

1. Abrir https://github.com/settings/applications/new (para a organização: Settings da organização > Developer settings > OAuth Apps > New).
2. **Application name**: Portal de Automações Biason. **Homepage URL**: o endereço do Portal. **Authorization callback URL**: `http://localhost` (não é usado no login por código).
3. **Register application**, marcar **Enable Device Flow** e salvar. Não precisa gerar Client secret.
4. Copiar o **Client ID** e colar na tela (fica no banco) ou pôr em `GITHUB_OAUTH_CLIENT_ID` no `.env` do backend (vale mais que o da tela; reiniciar o backend).

### Como criar e configurar o GitHub App (caminho antigo)

Só para quem quer webhook de `push`. Feito uma vez, por quem administra o GitHub da empresa e o servidor do Portal:

1. **Criar o App** no GitHub (Settings > Developer settings > GitHub Apps > New, na conta ou na organização que tem o repositório das automações):
   - **Homepage URL**: endereço do Portal.
   - **Setup URL**: `https://<backend>/api/v1/integrations/github/callback`, com "Redirect on update" marcado.
   - **Webhook**: ativo, apontando para `https://<backend>/api/v1/webhooks/github`, com um segredo forte.
   - **Permissões de repositório**: Contents e Metadata, só leitura.
   - **Eventos**: `push` e `installation`.
   - Instalação: só nesta conta, a não ser que outras contas também importem automações.
2. **Gerar a chave privada** (Private keys > Generate) e guardar o arquivo `.pem` com cuidado.
3. **Preencher o `.env` do backend**: `GITHUB_APP_ID` (App ID), `GITHUB_APP_SLUG` (final do endereço do App), `GITHUB_APP_PRIVATE_KEY` (conteúdo do `.pem` em uma linha, com `\n` no lugar das quebras) e `GITHUB_APP_WEBHOOK_SECRET` (o segredo do webhook). `GITHUB_APP_CLIENT_ID` e `GITHUB_APP_CLIENT_SECRET` não são usados. Reiniciar o backend.
4. **Conferir**: em `/settings/integrations`, a lista abre sem erro; **Conectar GitHub** abre a instalação real; depois de instalar, a conta aparece como Ativa.

Detalhes que o código confirma:

- Conexão por token: aceita só token *fine-grained* (`github_pat_`); o Portal guarda a validade que o GitHub informa e recalcula a situação a cada leitura. Testar grava o resultado (`ok`, `token_invalido`, `sem_acesso`, `sem_rede`, `erro`) com a mensagem.
- Conta pelo código: o token da pessoa fica cifrado no banco (a mesma chave dos segredos, `GOVERNANCE_LOCAL_ENCRYPTION_KEY`) e nunca volta à tela. O `device_code` do GitHub fica só no servidor, cifrado; a tela recebe só o código de digitar. O Portal não pergunta ao GitHub antes do intervalo pedido (`slow_down` aumenta o intervalo).
- GitHub App: o Portal guarda só o número da instalação e pede ao GitHub tokens de curta duração a cada uso. Sem `GITHUB_APP_ID` e `GITHUB_APP_PRIVATE_KEY`, as rotas do App respondem 400 ("não configurado"); sem `GITHUB_APP_SLUG`, não dá para montar o link de instalação.
- Com `GITHUB_APP_WEBHOOK_SECRET` preenchido, o webhook confere a assinatura de cada chamada e recusa a inválida (401). Sem ele, a assinatura não é conferida.
- Para trocar a chave privada: gere outra no GitHub, troque `GITHUB_APP_PRIVATE_KEY`, reinicie e revogue a antiga.

## Quem pode

- **Configurações** não tem funcionalidade: qualquer pessoa logada abre e muda as próprias preferências, a senha e os navegadores.
- **Conta Microsoft**: qualquer pessoa ativa liga a própria (usuário de conta de serviço não). Desligar é em Usuários, com `usuarios.gerenciar`.
- **Menu e atalhos** mostra só as telas que o papel da pessoa abre (na visão simples, só as abas de trabalho; regra
  `abaAcessivel` em `frontend/src/lib/permissions.ts`, a mesma da guarda das rotas e da busca).
- Os avisos **Máquina ou Agent indisponível** e **Fila sem processamento** só aparecem para os papéis `admin` e `manager`; **Resultado de distribuição**, para quem gerencia máquinas e publica versões de alguma automação. O backend recusa (`422`) evento fora do perfil.
- **Integrações**: a página abre para qualquer pessoa logada, mas listar, conectar, testar, trocar o token, desativar, reativar e apagar exigem `automacoes.gerenciar` (sem ela, a lista mostra o erro do backend).
- **Publicação**: só o papel `admin` vê a aba e usa as rotas (`403` para os outros). Preparar a declaração exige também a conta Microsoft do publicador.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/settings/page.tsx`, `frontend/src/components/settings/settings-panel.tsx`, `frontend/src/components/settings/areas-do-portal.tsx`, `frontend/src/components/settings/notificacoes.tsx`, `frontend/src/components/settings/senha-e-acesso.tsx`, `frontend/src/components/settings/conta-microsoft.tsx`, `frontend/src/components/settings/publicacao.tsx` e `frontend/src/lib/publicacao.ts`; integrações em `frontend/src/app/(dashboard)/settings/integrations/page.tsx`, `frontend/src/components/settings/github-integrations-panel.tsx` e `frontend/src/components/settings/github-conexoes.tsx` (conectar com token, a linha de cada conexão e Trocar token; situações em `frontend/src/lib/status.ts`) (backend: `backend/modules/catalog/api/github_integrations.py`, `backend/modules/catalog/infrastructure/github_conexao.py`, `backend/infrastructure/github/device.py` e `client.py`)
- Preferências locais: `frontend/src/lib/menu.ts` (itens e ordem do menu), `frontend/src/components/theme/theme-provider.tsx` (tema), `frontend/src/lib/auth.ts` (navegador confiável)
- API:
  - `GET /notificacoes/preferencias` — `{grupos [{id, titulo, eventos [{evento, nome, descricao, abrangencias [{valor, rotulo}], escolha {abrangencia, portal, email, automacoes}, configurada}]}], automacoes [{id, nome}], email_da_conta, email_destino, envio_por_email}`.
  - `PUT /notificacoes/preferencias` `{eventos {<evento>: {abrangencia, portal, email, automacoes}}, email_destino}` — evento fora do perfil, automação que a pessoa não vê ou e-mail inválido: `422`. `POST /notificacoes/preferencias/padrao` volta ao padrão.
  - Sininho: `GET /notificacoes?limite=&so_nao_lidas=&antes=` (`{avisos [{id, evento, titulo, texto, link, quando, lida, situacao_atual}], nao_lidas, cursor}`), `POST /notificacoes/lidas` `{ids?}` (sem ids: todas), `POST /notificacoes/nao-lidas` `{ids}` e `GET /notificacoes/avisos` (SSE, "mudou" quando algo muda para a pessoa).
  - `POST /auth/trocar-senha` (`{"atual", "nova"}`).
  - `GET /auth/navegadores` e `DELETE /auth/navegadores`.
  - `GET /auth/opcoes` — `{"microsoft": true|false}`: mostra ou não a Conta Microsoft.
  - `GET /auth/microsoft/conta` — `{"ligada", "desde"}` da pessoa logada.
  - `POST /auth/microsoft/ligar` — devolve `{url}` (a Microsoft) e o cookie do pedido; já ligada: 409. A volta (`GET /auth/microsoft/retorno`) manda para `/settings?microsoft=ligada#conta` ou `?microsoft=<motivo>#conta`, e a tela tira o `?microsoft=` do endereço.
  - Com o login Microsoft desligado, as rotas `/auth/microsoft/...` respondem 404.
  - `GET /integrations/github` — as conexões (`auth_kind`: `token`, `oauth` ou `app`; `installation_id` só no App), com `nome`, `account_login`, `account_type`, `token_expira_em`, `validada_em`, `validacao`, `validacao_mensagem`, `situacao` (`ativa`, `vence_em_breve`, `vencida`, `falhou`, `desativada`) e `projetos_vinculados`. Nunca traz o token.
  - `POST /integrations/github/token` (`{nome, token}`) — `201` com a conexão; token clássico, inválido ou recusado pelo GitHub: 422 com o motivo.
  - `PUT /integrations/github/{id}/token` (`{token}`) — troca o token; de outra conta ou conexão que não é por token: 422 com o motivo.
  - `POST /integrations/github/{id}/testar`, `POST /integrations/github/{id}/desativar`, `POST /integrations/github/{id}/reativar` — devolvem a conexão atualizada.
  - `GET /integrations/github/{id}/repositories`, `.../{dono}/{repositorio}/branches` e `.../tags` (`[{nome, commit}]`) — as escolhas da origem GitHub em Publicar automação.
  - `GET /integrations/github/oauth` — `{configurado, origem: "servidor"|"portal"|null, client_id}`.
  - `PUT /integrations/github/oauth` (`{"client_id"}`) — guarda o Client ID colado na tela; inválido: 422; com `GITHUB_OAUTH_CLIENT_ID` no `.env`: 409.
  - `POST /integrations/github/device/inicio` — pede o código ao GitHub: `{id, user_code, verification_uri, expires_in, interval, expira_em}`. Sem Client ID: 400; GitHub recusou (Client ID errado, Device Flow desligado): 422 com o motivo; sem rede: 502.
  - `POST /integrations/github/device/{id}/conferir` — `{situacao: "aguardando"|"conectado"|"vencido"|"negado", interval, conta?}`; pedido de outra pessoa ou inexistente: 404.
  - `POST /integrations/github/connect` — GitHub App: devolve o link de instalação.
  - `DELETE /integrations/github/{id}` — apaga a conexão (só no Portal); com automações ligadas: 409 ("desative em vez de apagar").
  - `GET /integrations/github/callback` — volta do GitHub depois de instalar (sem login; redireciona para `/settings/integrations`).
  - `POST /webhooks/github` — eventos do GitHub.
  - `GET /publicacao/situacao` (admin) — `{segredos: {login, publicacao}, configurada, faltando, cofre, chaves_do_cofre, raiz, declaracao, declaracoes, pedidos_de_declaracao, assinaturas}`; cada segredo é `{ligado, vence_em, dias_restantes, data_invalida}` (dias negativos: já venceu). A tela usa `segredos`, `configurada`, `faltando`, `raiz` e `declaracao`.
  - `POST /publicacao/declaracao/preparar` (admin) — devolve `{url}` (a Microsoft, com `prompt=login`) e o cookie do pedido (`portal_publicacao_fluxo`, `HttpOnly; Secure; SameSite=Lax`, só no caminho do retorno). A volta (`GET /publicacao/microsoft/retorno`) manda para `/settings#publicacao&pedido=<id>` ou `#publicacao&erro=<motivo>` (nunca na consulta). Com a publicação desligada no `.env`: 404.
  - `GET /publicacao/declaracao/pedidos/{id}` (admin) — o `pedido-de-declaracao.json` (anexo).
  - `POST /publicacao/declaracao` (admin, multipart `arquivo`) — `201 {situacao: "recebida", sequencia, valida_ate, chaves}`, `200 {situacao: "ja_valia"}`, `422 {erro, codigo}` (`MANIFESTO_INVALIDO`, `RAIZ_INVALIDA`, `DECLARACAO_VENCIDA`, `DECLARACAO_ANTIGA`), `409` raiz não criada, `413` acima de 64 KB.
- Regras no backend:
  - `backend/modules/telemetry/api/notificacoes.py` e `backend/modules/telemetry/domain/notificacoes.py` (eventos, abrangências, padrões, quem recebe e os textos), `backend/modules/telemetry/application/use_cases/notificacoes.py` (detectar e enviar) e `backend/modules/telemetry/infrastructure/repositories/sqlalchemy_notificacoes.py`; tela do sininho em `frontend/src/components/layout/sino-de-avisos.tsx`
  - `backend/modules/access/api/acesso.py` e `backend/modules/access/application/acesso.py` (trocar senha, navegadores confiáveis)
  - `backend/modules/access/api/login_microsoft.py` e `backend/modules/access/application/login_microsoft.py` (ligar a conta Microsoft; ver [Login](login.md))
  - `backend/modules/catalog/api/github_integrations.py` (conectar por token ou pelo código, testar, trocar, desativar, apagar, callback, `automacoes.gerenciar`)
  - `backend/modules/catalog/infrastructure/github_conexao.py` (token fine-grained: formato, conferência com o GitHub, situação, 15 dias para vencer; e o login pelo código)
  - `backend/modules/orchestration/triggers/api/webhooks.py` (webhook do GitHub)
  - `backend/infrastructure/github/client.py` (cliente do GitHub App, assinatura do webhook)
  - `backend/infrastructure/config.py` (variáveis `GITHUB_APP_*`; publicação: `MICROSOFT_PUBLICACAO_CLIENT_ID`, `MICROSOFT_PUBLICACAO_CLIENT_SECRET`, `PUBLICACAO_KEYVAULT_URL`, `PUBLICACAO_CHAVE_AGENT`, `PUBLICACAO_CHAVE_CONTEUDO`, `PUBLICACAO_OID_DO_PUBLICADOR`, com o `MICROSOFT_TENANT_ID` do login)
  - `backend/modules/catalog/api/publicacao.py`, `backend/modules/catalog/application/publicacao.py`, `backend/modules/catalog/domain/publicacao.py` (publicação assinada, declaração de chaves, situação)
  - `backend/modules/access/application/reautenticacao_microsoft.py` (o login de novo: tenant, conta do publicador, `prompt=login`; o mesmo fluxo de state/PKCE do login)
  - `backend/modules/catalog/infrastructure/publicacao/key_vault.py` (Azure Key Vault por REST, `api-version=7.4`)
  - `backend/modules/shared/infrastructure/confianca.py` (verificação da declaração contra a raiz)
