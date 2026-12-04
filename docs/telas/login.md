# Login

A entrada do Portal: e-mail e senha e, depois, um código de 6 dígitos que chega por e-mail. Daqui também saem **Esqueci a senha** e a criação da senha pelo convite. Com o login Microsoft ligado no Portal, também **Entrar com Microsoft** (a conta Microsoft da Biason, ligada antes pela própria pessoa em Configurações).

## O que aparece

As telas de acesso têm, à esquerda (em tela larga), a faixa azul com o logo da Biason e três destaques; à direita, o formulário.

### Passo 1: e-mail e senha (`/login`)

- Campos **E-mail** e **Senha** (com o olho para mostrar a senha).
- Link **Esqueci a senha** (leva o e-mail já digitado).
- Botão **Entrar no portal**.
- Com o login Microsoft ligado no Portal: "ou" e o botão **Entrar com Microsoft** (com o símbolo da Microsoft). Desligado (o padrão), o botão não aparece.
- "Primeiro acesso? Use o link 'Crie sua senha' do e-mail de convite."
- Se a sessão venceu: "Sua sessão expirou. Entre de novo para continuar de onde parou."

### Passo 2: código

- "Mandamos um código de 6 dígitos para ..." (o e-mail aparece mascarado, ex.: `jo•••@empresa.com.br`). O código vale 10 minutos.
- Campo **Código** (só números, 6 dígitos).
- **Confiar neste navegador por 30 dias** ("Fica logado neste navegador por 30 dias, sem entrar de novo. Não marque em computador compartilhado."). Na janela da máquina: "Nos próximos 30 dias, entra só com a senha."
- Botão **Entrar**, link **Voltar** e **Reenviar código** (libera depois de 30 segundos, com a contagem).

### Volta da Microsoft (`/login/microsoft`)

- Enquanto confere: "Entrando com a sua conta Microsoft…". Deu certo: vai direto para a tela.
- Recusado: o motivo, em texto simples, e o botão **Voltar ao login**:
  - conta Microsoft sem ligação no Portal: "Esta conta Microsoft não está ligada a ninguém no Portal. Entre com e-mail e senha e ligue a conta em Configurações > Conta e aparência.";
  - pessoa inativa: "Sua conta no Portal está inativa. Fale com quem gerencia os usuários.";
  - conta de outra organização: "Esta conta Microsoft é de outra organização. Use a sua conta da Biason.";
  - demorou mais de 10 minutos, foi aberto em outra janela ou o link já foi usado: "O login com a Microsoft venceu ou foi aberto em outra janela. Tente de novo.";
  - a Microsoft não respondeu ou a pessoa cancelou: "Não foi possível entrar com a Microsoft agora. Tente de novo ou entre com e-mail e senha.";
  - tentativas demais: "Muitas tentativas seguidas. Espere um minuto e tente de novo."

### Esqueci a senha (`/esqueci-senha`)

- Campo **E-mail da sua conta** e botão **Mandar o link**.
- Depois de pedir: "Se o e-mail tiver conta no Portal, mandamos um link para criar uma senha nova. Veja a caixa de entrada. O link vale 1 hora."

### Criar a senha (`/redefinir-senha`)

- Aberta pelo botão do e-mail. Título **Crie sua senha** (convite) ou **Senha nova** (esqueci a senha), com o e-mail da conta.
- Campos **Senha nova** e **Repita a senha**, com as regras marcadas enquanto se digita.
- Link vencido, usado ou incompleto: a mensagem e o botão **Pedir outro link**.

## O que dá para fazer

### Entrar

1. E-mail e senha certos:
   - se este navegador foi marcado como confiável para esta pessoa (há menos de 30 dias), entra direto, sem código;
   - senão, o Portal manda o código por e-mail e mostra o passo 2.
2. O código vale **10 minutos** e aceita **5 tentativas**. A tela diz quantas restam. Acabaram as tentativas ou o tempo do passo (15 minutos): volta ao passo 1.
3. **Reenviar código** manda um código novo (o anterior deixa de valer). No máximo 3 por minuto.
4. Marcando **Confiar neste navegador**, a pessoa **fica logada 30 dias** neste navegador (desde 04/12/2026): abrir o Portal já entra, sem senha nem código, até 30 dias depois de marcar. Ir ao `/login` já logado segue direto para a tela.

O código chega no e-mail **Seu código de acesso**: o código em destaque, o primeiro nome da pessoa, quando foi pedido, o navegador (ex.: "Edge no Windows") e o endereço de onde veio o pedido.

Outras regras:

- **10 senhas erradas seguidas** travam a conta por **15 minutos** ("Conta travada por excesso de tentativas...").
- A mensagem de erro é sempre "E-mail ou senha não conferem": não revela se a conta existe.
- Pessoa inativa, ou que ainda não criou a senha pelo convite, não entra. Usuários de contas de serviço não entram pela tela.
- Sem envio de e-mail ligado no Portal, ou com e-mail que não recebe mensagens (`.local`, `.invalid`, `.test`, `.example`, `.localhost`), não há como mandar o código: a pessoa entra só com a senha, e a auditoria registra o motivo.
- Se o envio do código falhar, a tela pede para tentar de novo em instantes.
- Toda entrada e toda falha vão para a auditoria (`login_succeeded`, `login_failed`, `conta_travada`).

### Entrar com Microsoft

Só aparece com o login Microsoft ligado no Portal (`MICROSOFT_LOGIN_LIGADO=true` e o registro do aplicativo no `.env` do backend). O login por e-mail e senha continua sempre, como contingência.

1. **Entrar com Microsoft** leva à página da Microsoft (a conta da Biason; quem já está conectado na Microsoft nem digita nada). A senha e o MFA são os da Microsoft: o Portal não pede o código por e-mail.
2. A Microsoft volta ao Portal, que confere tudo e manda para a tela de onde a pessoa veio (só telas do Portal; sem lugar para voltar, o Painel).
3. A sessão é **a mesma** do login por senha: 60 minutos, no armazenamento do navegador.

Regras:

- No **primeiro** login, o Portal liga sozinho a conta Microsoft à pessoa cujo e-mail no Portal é o nome de login da Microsoft (o `nome@biason.net` do Entra). Só liga se houver **uma** pessoa ativa com esse e-mail e ela ainda não tiver conta Microsoft; fora disso, recusa com `sem_vinculo`. Desligável com `MICROSOFT_LIGAR_PELO_EMAIL=false`.
- Depois de ligada, o Portal reconhece a pessoa pelo identificador da conta Microsoft dentro da organização, não pelo e-mail. Quem tem o e-mail do Portal diferente do da Microsoft liga a conta em Configurações > Conta e aparência (já logada com e-mail, senha e código).
- Só contas da organização configurada (um locatário só). Conta de outra organização é recusada.
- Pessoa inativa, usuário de conta de serviço ou conta desligada em Usuários: recusa, sem sessão.
- O login começado vale **10 minutos** e **uma vez**, e só no navegador que começou (um cookie só do retorno). A volta vira um código que vale **60 segundos** e **uma vez**, no fim do endereço (`#c=...`, parte que o navegador não manda a servidor nem a registros); a tela tira o código da barra antes de usá-lo.
- No máximo 10 começos, 20 voltas e 20 trocas de código por minuto, por endereço IP.
- Os tokens da Microsoft nunca chegam ao navegador nem a registros: o Portal fica só com o identificador, o nome e o e-mail da conta.
- Vai para a auditoria: entrada (`login_succeeded`, com `via: microsoft`) e recusa (`login_microsoft_recusado`, com o motivo fixo: `sem_vinculo`, `conta_inativa`, `tenant_errado`, `estado_invalido`, `provedor_indisponivel`).

### Sessão

- A sessão dura **60 minutos** a partir do login (`ACCESS_TOKEN_EXPIRE_MINUTES` no `.env` do backend).
- Em navegador confiável, ela é trocada por outra sozinha, 5 minutos antes de vencer (ou no primeiro pedido que encontrar a sessão vencida, que é repetido), até os 30 dias do "Confiar". Cada troca vai para a auditoria (`login_succeeded`, `via: navegador_lembrado`).
- O navegador confiável é guardado **por endereço**: `localhost`, `127.0.0.1` e `192.168.1.109` contam como navegadores diferentes. Use sempre o mesmo endereço do Portal.
- Fora disso, quando a sessão vence, o próximo pedido ao Portal leva a pessoa ao login com o aviso de sessão expirada. Depois de entrar, ela **volta para a tela onde estava** (com os filtros do endereço).
- Abrir um link do Portal sem estar logado (ex.: o botão **Continuar processo** de um e-mail) também leva ao login e, depois, de volta ao link.
- Sem lugar para voltar, entra no Painel. Quem não tem o Painel no papel vai para a primeira tela que o papel dá.
- **Sair** (no menu da pessoa, no topo) apaga a sessão deste navegador e volta ao login. Em navegador confiável, também encerra os 30 dias dele: o próximo login pede o código de novo.
- Trocar ou redefinir a senha encerra os 30 dias de todos os navegadores. **Esquecer todos** (Configurações) também; o navegador em uso sai quando a sessão de agora vencer.

### Esqueci a senha

- Responde sempre igual, exista ou não a conta.
- O link só sai para conta ativa, que não seja de conta de serviço e com e-mail que recebe. No máximo 3 links a cada 15 minutos.
- Quem já tem senha recebe **Redefinir sua senha** (link de 1 hora). Quem ainda não criou a senha recebe o **convite** de novo (48 horas).
- Só o link mais novo vale.

### Convite e criar a senha

- Ao criar uma pessoa em Usuários, o Portal manda **Crie sua senha** com um link que vale **48 horas** e só pode ser usado uma vez. Em Usuários, **Mandar link de senha** manda outro.
- O link leva o código no fim do endereço (`#t=...`), parte que o navegador não manda ao servidor nem a registros; depois de salvar, ele sai da barra de endereço.
- Regras da senha: 8 a 128 caracteres, não ser um caractere repetido, não conter o nome do e-mail.
- Ao salvar: o link é usado, e os outros links, códigos e navegadores confiáveis da pessoa deixam de valer. No primeiro login depois disso, o Portal pede o código. Quem redefiniu recebe um e-mail avisando que a senha foi alterada.
- Vai para a auditoria (`senha.criada`, `senha.redefinida`, `senha.link_enviado`).

## Quem pode

- Login, Esqueci a senha e Criar a senha não pedem login.
- Mandar o convite de novo é de quem tem `usuarios.gerenciar` (tela Usuários).
- Trocar a senha logado e esquecer navegadores ficam em Configurações > Conta e aparência.
- **Entrar com Microsoft**: qualquer pessoa ativa com usuário no Portal, cujo e-mail seja o da Microsoft (liga sozinho no primeiro login) ou que ligou a própria conta em Configurações > Conta e aparência. Desligar a conta de alguém é de quem tem `usuarios.gerenciar` (tela Usuários).

## Por dentro

- Tela: `frontend/src/app/login/page.tsx`, `frontend/src/app/esqueci-senha/page.tsx`, `frontend/src/app/redefinir-senha/page.tsx`, `frontend/src/components/auth/login-form.tsx`, `frontend/src/components/auth/senha.tsx`, `frontend/src/components/auth/tela-de-acesso.tsx`; com `?janela=1` (quem vem da janela da máquina), o mesmo formulário no cartão compacto `frontend/src/components/auth/acesso-da-janela.tsx`
- Sessão no navegador: `frontend/src/lib/auth.ts` (token no armazenamento local), `frontend/src/lib/sessao-lembrada.ts` (navegador confiável: `portal_dispositivos`, `portal_lembrado` e a troca da sessão), `frontend/src/components/auth/auth-provider.tsx` (sessão vencida, troca antes de vencer e para onde voltar), `frontend/src/components/auth/protected-route.tsx` (sem login, guarda o endereço e vai ao login), `frontend/src/lib/api.ts` (resposta 401 = sessão vencida)
- API:
  - `POST /auth/login` (`{email, password, dispositivo?}`) — devolve a sessão ou pede o código.
  - `POST /auth/codigo` (`{desafio, codigo, confiar}`) — confere o código.
  - `POST /auth/codigo/reenviar` (`{desafio}`).
  - `POST /auth/navegador/renovar` (`{dispositivo}`) — navegador confiável: sessão nova (`access_token`, `lembrado_ate`), sem senha nem código. Lembrete vencido, esquecido ou de pessoa inativa: 401.
  - `POST /auth/navegador/sair` (`{dispositivo}`) — **Sair**: o lembrete deixa de valer (204).
  - `POST /auth/esqueci` (`{email}`).
  - `POST /auth/senha/ver` (`{token}`) — confere o link e mostra para quem é.
  - `POST /auth/senha` (`{token, senha}`) — grava a senha.
  - `GET /auth/me` — a pessoa logada (papel e permissões).
  - `GET /auth/opcoes` — `{"microsoft": true|false}`: mostra ou não o botão.
  - `POST /auth/microsoft/inicio` (`{destino?}`) — devolve `{url}` (a página da Microsoft) e o cookie do login começado (`HttpOnly; Secure; SameSite=Lax`, só no caminho do retorno). Destino que não é tela do Portal: 422.
  - `GET /auth/microsoft/retorno` — a Microsoft volta aqui; manda para `/login/microsoft#c=...` ou `/login/microsoft#erro=<motivo>`.
  - `POST /auth/microsoft/troca` (`{c}`) — devolve a sessão (`access_token`) e o `destino`. Código vencido ou usado: 410; conta desligada ou inativa no meio do caminho: 403.
  - Com o login Microsoft desligado, todas as rotas `/auth/microsoft/...` respondem 404.
- Regras no backend:
  - `backend/modules/access/application/acesso.py` (prazos, tentativas, trava, código, navegador confiável e os 30 dias logado, links, regras da senha, modelo dos e-mails de acesso)
  - `backend/modules/access/api/acesso.py` (rotas)
  - `backend/modules/access/infrastructure/authentication/tokens.py` e `backend/infrastructure/config.py` (duração da sessão)
  - Login Microsoft: `backend/modules/access/application/login_microsoft.py` (fluxo, recusas, destino, limite por IP), `backend/modules/access/api/login_microsoft.py` (rotas e cookie), `backend/modules/access/infrastructure/microsoft/provedor_msal.py` (MSAL: Authorization Code + PKCE, um locatário só), `backend/modules/access/infrastructure/repositories/sqlalchemy_login_microsoft.py` (tabelas `acesso_microsoft_fluxos` e `acesso_microsoft_trocas`, colunas `microsoft_*` em `users`), `backend/infrastructure/config.py` (`MICROSOFT_LOGIN_LIGADO`, `MICROSOFT_TENANT_ID`, `MICROSOFT_LOGIN_CLIENT_ID`, `MICROSOFT_LOGIN_CLIENT_SECRET`; retorno em `{BACKEND_PUBLIC_URL}/api/v1/auth/microsoft/retorno`)
- Tela do login Microsoft: `frontend/src/components/auth/login-form.tsx` (botão), `frontend/src/app/login/microsoft/page.tsx` e `frontend/src/components/auth/login-microsoft.tsx` (volta e troca), `frontend/src/lib/auth.ts` (`opcoesDeLogin`, `iniciarLoginMicrosoft`, `trocarCodigoMicrosoft`)
