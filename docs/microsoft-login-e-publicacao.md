# Configurar o login Microsoft e a publicação assinada

Este manual liga duas coisas no Portal:

- **Entrar com Microsoft:** login com a conta da Biason.
- **Publicação assinada:** o botão "Assinar e publicar" pede o seu login Microsoft, e o Azure Key Vault assina a
  versão. Sem essa assinatura, o Agent não instala nada.

Enquanto a configuração não termina, o Portal funciona como hoje, com e-mail, senha e código. Dá para fazer por
partes: a Parte 1 sozinha já liga o login.

**Sem assinatura do Azure:** a publicação não depende do Key Vault. As chaves podem ficar neste PC, cifradas com
senha, e "Assinar e publicar" passa a mostrar os passos para assinar aqui (`tools/publicacao/README.md`, que também
diz como fazer o pedido da declaração). As Partes 2, 3 e 7 e o "Preparar declaração" da Parte 6 são só para o
caminho do Key Vault.

| Parte | O que é | Onde | Tempo |
|---|---|---|---|
| 1 | Registro "Login" | Entra | 15 min |
| 2 | Cofre com as duas chaves | Azure | 15 min |
| 3 | Registro "Publicação" | Entra | 10 min |
| 4 | Colocar no servidor e testar o login | servidor .81 | 10 min |
| 5 | Chave raiz no pendrive | um PC com Python | 10 min |
| 6 | Declaração das chaves | Portal + pendrive | 5 min |
| 7 | Primeira publicação (teste final) | Portal | 5 min |

---

## Antes de começar

- [ ] Você é administrador do Entra, ou tem alguém que cadastre aplicativos e dê consentimento.
- [ ] Tem uma assinatura do Azure. Só o cofre usa, e custa centavos por mês.
- [ ] A conta que vai publicar (a sua) tem o **Microsoft Authenticator** ligado.
- [ ] Tem **dois pendrives** para a chave raiz.
- [ ] O servidor do Portal já está com o código desta versão (`git pull` no .81).
- [ ] O servidor acessa a internet em `login.microsoftonline.com` e `*.vault.azure.net` (porta 443).

A Microsoft **não** precisa enxergar o Portal. Quem volta para o Portal depois do login é o navegador da pessoa,
que está na rede interna.

**O endereço do Portal** neste manual é `https://portaldeautomacoes.intranet.biason.net`. Ele tem de ser igual ao
`BACKEND_PUBLIC_URL` do `backend/.env` do servidor, sem barra no fim.

---

## Folha de anotações

Abra um bloco de notas e vá preenchendo. Os segredos (3 e 6) são senhas: não mande por e-mail nem salve no Git.

| # | O que anotar | Onde aparece | Vai para |
|---|---|---|---|
| 1 | ID do diretório (locatário) | Parte 1, passo 4 | `MICROSOFT_TENANT_ID` |
| 2 | ID do aplicativo **Login** | Parte 1, passo 4 | `MICROSOFT_LOGIN_CLIENT_ID` |
| 3 | Valor do segredo **Login** e data de vencimento | Parte 1, passo 7 | `MICROSOFT_LOGIN_CLIENT_SECRET` e `MICROSOFT_LOGIN_SEGREDO_VENCE_EM` |
| 4 | URI do cofre | Parte 2, passo 14 | `PUBLICACAO_KEYVAULT_URL` |
| 5 | ID do aplicativo **Publicação** | Parte 3, passo 3 | `MICROSOFT_PUBLICACAO_CLIENT_ID` |
| 6 | Valor do segredo **Publicação** e data de vencimento | Parte 3, passo 5 | `MICROSOFT_PUBLICACAO_CLIENT_SECRET` e `MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM` |
| 7 | ID do objeto da sua conta | Parte 3, passo 9 | `PUBLICACAO_OID_DO_PUBLICADOR` |

---

## Parte 1 — Registro "Login" (Entra)

1. Abra **entra.microsoft.com** e digite **Registros de aplicativo** na busca do topo.
2. Clique em **Novo registro** e preencha:

   | Campo | Valor |
   |---|---|
   | Nome | `Biason · Portal de Automações · Login` |
   | Tipos de conta | **Contas somente neste diretório organizacional** (locatário único) |
   | URI de redirecionamento | plataforma **Web**, endereço `https://portaldeautomacoes.intranet.biason.net/api/v1/auth/microsoft/retorno` |

3. Clique em **Registrar**.
4. Na tela que abre (Visão geral), copie para a folha:
   - **ID do diretório (locatário)** → nº 1;
   - **ID do aplicativo (cliente)** → nº 2.
5. No menu da esquerda, abra **Certificados e segredos** e clique em **Novo segredo do cliente**.
6. Descrição `portal`, validade **24 meses**, **Adicionar**.
7. Copie **agora** a coluna **Valor** → nº 3, e anote a data de vencimento. O valor não aparece de novo.
   Cuidado: é o **Valor**, não o "ID do segredo".
8. Abra **Permissões de API**:
   - se houver `User.Read`, clique nos **…** dele → **Remover permissão**;
   - **Adicionar uma permissão → Microsoft Graph → Permissões delegadas**, marque `openid`, `profile` e
     `email` → **Adicionar permissões**;
   - clique em **Conceder consentimento do administrador** → **Sim**.
9. Abra **Autenticação** e confira (normalmente já vem assim):
   - concessão implícita: as duas caixas **desmarcadas**;
   - **Permitir fluxos de cliente público: Não**.

**Recomendado: só quem você escolher entra.**

10. Procure **Aplicativos corporativos** na busca do topo e abra `Biason · Portal de Automações · Login`.
11. **Propriedades → Atribuição necessária: Sim → Salvar**.
12. **Usuários e grupos → Adicionar usuário/grupo**: adicione quem pode entrar no Portal.

---

## Parte 2 — Cofre com as duas chaves (Azure)

**Criar o cofre**

1. Abra **portal.azure.com**, procure **Cofres de chaves** e clique em **Criar**.
2. Aba **Básico**:

   | Campo | Valor |
   |---|---|
   | Grupo de recursos | `rg-biason-portal` (crie se não existir) |
   | Nome do cofre | `kv-biason-publicacao` (se já existir no Azure, acrescente um número) |
   | Região | Brazil South |
   | Tipo de preço | Standard |
   | Proteção contra limpeza | **Habilitar** |

3. Aba **Configuração de acesso**: **Controle de acesso baseado em função do Azure** (RBAC).
4. **Revisar + criar → Criar**. Espere terminar e clique em **Ir para o recurso**.

**Dar a você permissão de criar chaves (só por agora)**

5. No cofre: **Controle de acesso (IAM) → Adicionar → Adicionar atribuição de função**.
6. Escolha **Responsável pela Criptografia do Key Vault** (*Key Vault Crypto Officer*), membro: **você** →
   **Revisar + atribuir**. Pode levar 1 ou 2 minutos para valer.

**Criar as chaves**

7. No cofre: **Objetos → Chaves → Gerar/Importar**.
8. Nome `biason-agent`, tipo **EC**, curva **P-256** → **Criar**.
9. Repita com o nome `biason-conteudo`, também **EC** e **P-256**.

   A `biason-agent` assina as versões do Agent. A `biason-conteudo` assina automações, Python e navegadores.

**Só a sua conta de publicação pode assinar**

10. Abra a chave `biason-agent` → **Controle de acesso (IAM) → Adicionar atribuição de função**.
11. Escolha **Usuário de Criptografia do Key Vault** (*Key Vault Crypto User*), membro: **a conta de
    publicação** (a sua) → **Revisar + atribuir**.
12. Repita os passos 10 e 11 na chave `biason-conteudo`.

    O Portal não recebe papel nenhum no cofre. Ele só assina com o seu login, na hora.

13. Volte ao **Controle de acesso (IAM)** do **cofre**, aba **Atribuições de função**, e **remova** o papel
    "Responsável pela Criptografia" que você recebeu no passo 6. Esse papel também consegue assinar.
14. Na **Visão geral** do cofre, copie o **URI do cofre** → nº 4. Exemplo:
    `https://kv-biason-publicacao.vault.azure.net`.

**Recomendado: e-mail a cada assinatura**

Assim você fica sabendo na hora de qualquer assinatura que não fez.

15. No cofre: **Monitoramento → Configurações de diagnóstico → Adicionar configuração de diagnóstico**. Marque
    **AuditEvent** e envie para um **workspace do Log Analytics** (crie um se não houver).
16. Procure **Monitor → Alertas → Criar → Regra de alerta**:
    - escopo: o workspace do passo 15;
    - sinal: **Pesquisa de logs personalizada**, com a consulta abaixo;
    - avaliar a cada 5 minutos, quando o resultado for **maior que 0**;
    - ação: um grupo de ações que manda e-mail para você.

    ```
    AzureDiagnostics
    | where ResourceProvider == "MICROSOFT.KEYVAULT" and OperationName == "KeySign"
    ```

---

## Parte 3 — Registro "Publicação" (Entra)

É um registro separado do Login porque só ele pede acesso ao cofre.

1. Em **Registros de aplicativo → Novo registro**:

   | Campo | Valor |
   |---|---|
   | Nome | `Biason · Portal de Automações · Publicação` |
   | Tipos de conta | **Contas somente neste diretório organizacional** (locatário único) |
   | URI de redirecionamento | plataforma **Web**, endereço `https://portaldeautomacoes.intranet.biason.net/api/v1/publicacao/microsoft/retorno` |

2. **Registrar**.
3. Na Visão geral, copie o **ID do aplicativo (cliente)** → nº 5. O locatário é o mesmo da Parte 1.
4. **Certificados e segredos → Novo segredo do cliente**, validade 24 meses.
5. Copie o **Valor** → nº 6, e anote o vencimento.
6. Em **Permissões de API**, deixe só estas três (remova o `User.Read`, se houver):
   - **Adicionar uma permissão → APIs da Microsoft → Azure Key Vault → Permissões delegadas →**
     `user_impersonation`;
   - **Adicionar uma permissão → Microsoft Graph → Permissões delegadas →** `openid` e `profile`.
7. **Conceder consentimento do administrador → Sim**.
8. **Autenticação:** confira igual ao passo 9 da Parte 1.
9. Procure **Usuários** na busca do topo, abra a **sua** conta e copie o **ID de objeto** → nº 7. O Portal recusa
   assinatura feita por qualquer outra conta.

**Recomendado:** em **Aplicativos corporativos →** `Biason · Portal de Automações · Publicação` → **Atribuição
necessária: Sim**, e em **Usuários e grupos** adicione só a sua conta.

---

## Parte 4 — Colocar no servidor e testar o login

1. No servidor .81, abra o arquivo de configuração:

   ```
   cd /home/server/projects-dev/portal-de-automacoes
   nano backend/.env
   ```

2. No fim do arquivo, cole o bloco abaixo e troque cada `<n>` pelo número da folha de anotações:

   ```
   MICROSOFT_LOGIN_LIGADO=true
   MICROSOFT_TENANT_ID=<1>
   MICROSOFT_LOGIN_CLIENT_ID=<2>
   MICROSOFT_LOGIN_CLIENT_SECRET=<3, o valor>
   MICROSOFT_LOGIN_SEGREDO_VENCE_EM=<3, a data, como 2028-11-30>

   MICROSOFT_PUBLICACAO_CLIENT_ID=<5>
   MICROSOFT_PUBLICACAO_CLIENT_SECRET=<6, o valor>
   MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM=<6, a data, como 2028-11-30>
   PUBLICACAO_KEYVAULT_URL=<4>
   PUBLICACAO_CHAVE_AGENT=biason-agent
   PUBLICACAO_CHAVE_CONTEUDO=biason-conteudo
   PUBLICACAO_OID_DO_PUBLICADOR=<7>
   ```

   Se alguma dessas linhas já existir mais acima (vazia), apague a de cima.

3. No mesmo arquivo, confira que os dois endereços são os que as pessoas usam:

   ```
   BACKEND_PUBLIC_URL=https://portaldeautomacoes.intranet.biason.net
   FRONTEND_URL=https://portaldeautomacoes.intranet.biason.net
   ```

4. Salve (`Ctrl+O`, `Enter`, `Ctrl+X`).
5. Instale o pacote novo e reinicie:

   ```
   sudo ./scripts/portal.sh setup
   sudo ./scripts/portal.sh restart
   ```

   O restart aplica as migrations do banco (Fases 1 e 2 do Agent). Faça num horário sem automação rodando.

**Testar o login**

6. Abra o Portal: na tela de login aparece o botão **Entrar com Microsoft**.
7. Clique em **Entrar com Microsoft** e entre com a sua conta da Biason. Pronto: a Parte 1 está feita.

Não precisa ligar nada: no primeiro login, o Portal liga sozinho a conta Microsoft à pessoa do Portal que tem o
mesmo e-mail (o nome de login do Entra, como `diego@biason.net`). A pessoa precisa já ter usuário no Portal (o
convite de sempre). Se o e-mail no Portal for diferente, a pessoa entra com e-mail e senha e liga em
**Configurações → Conta e aparência → Ligar conta Microsoft**. Para desfazer o vínculo de alguém, use a tela
**Usuários**.

**Quem pode tentar:** no Entra, em **Aplicativos corporativos → Portal de Automações · Login → Propriedades**,
**Atribuição necessária: Não** deixa qualquer pessoa da Biason passar pela Microsoft; **Sim** deixa só quem estiver
em **Usuários e grupos**. Nos dois casos, só entra no Portal quem tem usuário nele.

**Conferir a publicação**

9. Vá em **Configurações → Publicação** (só administrador vê). Os dois segredos aparecem com a data de
   vencimento. Ainda vai aparecer **Raiz de confiança não criada**: é normal até a Parte 5.

---

## Parte 5 — Chave raiz no pendrive (uma vez)

A raiz diz quais chaves do cofre valem. Ela fica só no pendrive, cifrada com senha, e aparece uma vez por ano.

1. Num PC com Python, instale o pacote necessário:

   ```
   python -m pip install cryptography
   ```

2. Copie `tools/raiz/raiz.py` do repositório para o pendrive (aqui, a unidade `E:`).
3. Crie a raiz:

   ```
   cd /d E:\
   python raiz.py criar --pasta E:\
   ```

   Escolha uma senha de **16 caracteres ou mais**. Ela não aparece enquanto você digita. Guarde a senha **longe
   do pendrive**.

4. Agora o pendrive tem dois arquivos:
   - `raiz.pem`: a parte pública, que vai para o Portal;
   - `raiz-privada.pem`: a parte secreta, cifrada com a senha.
5. Copie `E:\raiz.pem` para `contracts/release/v1/raiz/raiz.pem` no repositório, faça o commit e atualize o
   servidor (`git pull` no .81). Não precisa reiniciar.
6. Em **Configurações → Publicação**, o aviso "Raiz não criada" some.
7. Copie `raiz-privada.pem` para o **segundo pendrive**. Guarde os dois pendrives no cofre.

Mais detalhes: `tools/raiz/README.md`.

---

## Parte 6 — Declaração das chaves (agora e uma vez por ano)

A declaração é a raiz dizendo: "estas duas chaves do cofre podem publicar".

1. No Portal: **Configurações → Publicação → Como renovar a declaração das chaves → Preparar declaração**. Entre
   com a sua conta Microsoft.
2. Clique em **Baixar** para salvar o `pedido-de-declaracao.json`. Leve-o para o PC do pendrive.
3. Rode:

   ```
   python raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\raiz-privada.pem --raiz-publica E:\raiz.pem
   ```

4. A ferramenta mostra cada chave com o seu **key_id**. Compare com o que aparece na tela do Portal. Se for
   igual, digite `SIM` e a senha da raiz.
5. Ela grava o `declaracao.json` ao lado do pedido.
6. No Portal: **Configurações → Publicação → Enviar declaração assinada** e escolha o `declaracao.json`. O
   Portal confere a declaração com a raiz antes de aceitar.

A declaração vale por até 1 ano. **Configurações → Publicação** mostra a data e fica em âmbar a 30 dias do fim:
repita esta parte.

---

## Parte 7 — Primeira publicação (teste final)

1. **Automações →** escolha a automação **→ aba Técnico → Versões**. A versão enviada aparece **aguardando
   assinatura**.
2. Clique em **Assinar e publicar**. O Portal mostra o que vai ser assinado: versão, commit e o código SHA-256 do
   pacote.
3. Confirme. A Microsoft pede **a sua senha e o Authenticator**, sempre, a cada publicação.
4. O cofre assina, o Portal confere e a versão fica **publicada**.
5. A versão fica **Publicada (assinada)** na lista de versões. Se fez o alerta da Parte 2, chega um e-mail em até
   5 minutos.

Versões publicadas antes disso aparecem **sem assinatura**, com o botão **Assinar**. O modo direto (como a
Integração Contábil) não depende da assinatura e continua igual. Só o Agent exige a assinatura.

---

## Se der erro

| Mensagem | O que fazer |
|---|---|
| **AADSTS50011** (URI de redirecionamento) | O endereço no Entra tem de ser igual, letra por letra, ao da Parte 1 (ou da Parte 3), sem barra no fim. |
| **AADSTS50105** (usuário não atribuído) | Adicione a pessoa em **Aplicativos corporativos → Usuários e grupos** do aplicativo. |
| **invalid_client** | No `.env` está o "ID do segredo" em vez do **Valor**, ou o segredo venceu. |
| "Não foi possível falar com o Portal agora" ao clicar em Entrar com Microsoft | A tela e a API estão em portas diferentes (3000 e 8000) e o `.env` tem `ALLOWED_ORIGINS=*`. Liste os endereços da tela, por exemplo `ALLOWED_ORIGINS=http://localhost:3000`, e reinicie. Pelo nginx isso não acontece. |
| Volta para o login com "estado inválido" | O endereço no navegador é diferente do `BACKEND_PUBLIC_URL`. Use sempre o mesmo nome. |
| "Sem vínculo" | Não há usuário no Portal com o e-mail da conta Microsoft (ou há dois), ou ele já tem outra conta Microsoft. Convide a pessoa com o mesmo e-mail, ou ela entra com senha e liga em **Configurações → Conta e aparência**. |
| Publicação recusada: "conta errada" | Quem entrou não é a conta do `PUBLICACAO_OID_DO_PUBLICADOR`. |
| Publicação recusada: "sem permissão no Key Vault" (403) | Falta o papel **Usuário de Criptografia do Key Vault** da sua conta numa das duas chaves (Parte 2, passos 10 a 12). |
| "Raiz não criada" | Falta o `contracts/release/v1/raiz/raiz.pem` no servidor (Parte 5). |
| "Declaração vencida" | Refaça a Parte 6. |

## Trocar um segredo antes de vencer

**Configurações → Publicação** mostra quando cada segredo vence e fica em âmbar a 30 dias do fim.

1. No registro do Entra, crie um segredo novo **sem apagar o antigo**.
2. Troque o valor e a data (`..._SEGREDO_VENCE_EM`) no `backend/.env` e rode o `restart`.
3. Teste um login (ou uma publicação).
4. Só então apague o segredo antigo no Entra.
