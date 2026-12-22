# Runtimes

Um runtime é o ambiente em que o Agent roda o pacote de uma automação (por exemplo, `python-desktop`). Nesta tela se cadastram os runtimes e suas versões, e se decide quais versões estão publicadas e podem ser usadas.

A tela tem três abas, que ficam no endereço: **Runtimes** (`/runtimes`, a de sempre), **Python das máquinas** (`/runtimes#python`, o Python assinado que o Portal Biason instala) e **Componentes** (`/runtimes#componentes`, o que as automações pedem das máquinas).

## O que aparece

- **Busca** por nome ou chave e o botão **Novo runtime**.
- Um cartão por runtime com nome, chave, situação (`active` em verde; outros valores em cinza), descrição, quantidade de versões e a versão publicada ("Publicada: 1.0.0" ou "Sem versão publicada").
- **Detalhe do runtime** (painel lateral ao clicar no cartão), com o botão **Nova versão** no rodapé e três abas:
  - **Resumo**: chave, ID, situação, criado em, atualizado em, quantidade de versões e descrição.
  - **Versões**: cada versão com número, situação (rascunho, publicada, depreciada, bloqueada), sistema, arquitetura, Agent mínimo, data de criação, entrypoints, modos de execução e os metadados (quando houver), mais os botões de ação.
  - **Agents**: para cada versão que exige um Agent mínimo, quantos Agents cadastrados estão abaixo dessa versão. É só um aviso: quem decide se a execução é aceita é o Portal e o Agent, não esta aba.

## O que dá para fazer

- **Novo runtime**: chave, nome e descrição. A chave é ajustada enquanto se digita (minúsculas, sem acentos, só letras, números, `_`, `.` e `-`). Chave repetida é recusada ("Runtime already exists"). O runtime nasce `active`.
- **Nova versão** (no detalhe):
  - versão (ex.: `1.0.0`), sistema (padrão `windows`), arquitetura (padrão `x64`) e Agent mínimo (opcional);
  - entrypoints (padrão `python-function`) e modos de execução (padrão `interactive` e `background`): adicione ou remova itens; precisa ter ao menos um de cada;
  - metadados: pares chave/valor, ou um objeto JSON marcando "Editar metadata como JSON".
  - A versão nasce como rascunho.
- **Publicar**: pede confirmação. Disponível para versões que não estão publicadas, depreciadas nem bloqueadas.
- **Depreciar**: pede confirmação. Só para versões publicadas. Novos usos devem preferir outra versão.
- **Bloquear**: pede confirmação e um motivo opcional. Disponível para qualquer versão não bloqueada.
- Versão depreciada ou bloqueada não volta a ser publicada.
- Não há como editar ou apagar um runtime ou uma versão por esta tela.
- Criar runtime e criar versão usam `Idempotency-Key`: clicar duas vezes não cria em dobro.

Criação, publicação, depreciação e bloqueio vão para a auditoria.

## Por que a versão publicada importa

- Uma versão de automação com pacote só pode ser publicada se o runtime que o manifesto pede (`runtime.id` e `runtime.version`) existir e estiver **publicado**. Sem versão de runtime publicada, a publicação da automação é recusada.
- Na hora de distribuir uma execução, o Portal só oferece a versão da automação se a versão de runtime dela continuar publicada. Depreciar ou bloquear o runtime tira essas automações da distribuição.
- Automações em modo direto (entrypoint `externa`, instaladas na própria máquina) não usam runtime do Portal.
- O Catálogo inclui `powershell` `5.1.0` para as automações com scripts do Windows PowerShell. O Agent usa o executável que já vem com o Windows.
- Para uma automação Python enviada a máquinas pela aba **Técnico**, o pacote declara a versão exata em `.python-version`. O Agent baixa e confere o runtime assinado dessa versão e monta o ambiente com as wheels e os hashes do pacote. O andamento aparece na aba temporária **Distribuição** da automação (ADR-095).

## Aba Python das máquinas (`/runtimes#python`)

O ciclo de vida do Python que o Portal Biason instala nas máquinas (Agent 0.5.0, ADR-068): preparar, assinar, ver quem usa, ver os problemas e descontinuar. Qual versão cada automação usa vem do pacote assinado dela (`.python-version`); aqui fica só o que existe para entregar.

### O que aparece

- **Problemas** no alto, quando há: uma versão de automação distribuída pede um Python que não existe, ainda não foi assinado, foi descontinuado ou foi recusado ("O Python 3.12.10 não existe na área Runtimes, mas 1 versão(ões) de automação distribuída(s) precisa(m) dele."), com as automações, as máquinas e **O que fazer**; e implantações que falharam no runtime numa máquina (com o código do catálogo).
- Um cartão por versão, da mais nova para a mais velha:
  - **Situação**: **Pronto para as máquinas** (assinado e conferido pela cadeia inteira, como o Agent confere), **Aguardando assinatura** (preparado), **Descontinuado** (com quando e o motivo) ou **Recusado** (o motivo, o código e O que fazer);
  - tamanho, quantos arquivos e quando foi assinado; preparado, quando e de que arquivo, com o **SHA-256 do arquivo recebido** para conferir com o do lançamento oficial;
  - **Validado em N máquinas**: a implantação de uma automação com essa versão terminou bem na máquina (ambiente criado, dependências instaladas e testes de prontidão aprovados);
  - **Automações que usam** e **Máquinas** (cada uma com Validado na máquina, Falhou na máquina, Esperando a máquina ou Preparando, a automação e a versão).

### O que dá para fazer (quem gerencia runtimes)

- **Preparar versão**: a versão exata (`3.12.10`) e o arquivo oficial `cpython-<versão>+<data>-x86_64-pc-windows-msvc-install_only.tar.gz` do python-build-standalone (até 300 MB). O Portal abre numa pasta temporária (sem link nem caminho para fora), confere a versão pelo `include/patchlevel.h` (nada é executado no servidor), tira o que a máquina não usa (as mesmas regras da ferramenta do PC) e grava o `runtime.zip`. Recusas aparecem na janela: versão diferente da do arquivo, sem `python/python.exe`, arquivo que não abre, versão já assinada ou já preparada.
- **Assinar** (aguardando assinatura): pede a **Senha da chave de conteúdo** e assina com a chave do Portal, como as automações (ADR-066: mesma chave, mesmo limite de 5 senhas erradas em 15 minutos, mesma auditoria, a senha não fica guardada). A versão só fica se passar na conferência de quem entrega às máquinas. Sem a chave no servidor, o botão fica desligado com o motivo.
- **Descartar preparo** (ainda não assinado): apaga o preparo.
- **Descontinuar** (pronto), com motivo opcional: nenhuma máquina nova recebe a versão (a prévia da distribuição avisa e o Agent não baixa); as que já têm continuam com ela. A janela avisa quantas versões de automação usam o Python. **Reativar** volta a entregar.
- Versão assinada não muda: para corrigir, prepare outra versão do Python.

## Aba Componentes (`/runtimes#componentes`)

Os componentes são o que as automações pedem das máquinas no `automation.yaml` (Python, Excel, Chrome...) e como o Portal acha cada um no inventário da máquina. A tela Distribuir usa esse catálogo para dizer se cada máquina atende a versão (ver [automacoes.md](automacoes.md), "Distribuir uma versão"). O Portal Biason instala sozinho só o que é do Portal (hoje, o Python); o resto alguém instala, com as instruções daqui.

### O que aparece

- **Busca** por nome ou chave e o botão **Novo componente** (só para quem gerencia).
- Uma tabela com:
  - **Componente**: nome e chave;
  - **Tipo**: Programa, Navegador, Runtime, Driver ou Serviço;
  - **Instalação**: "Portal · python" (o Portal Biason instala, com o runtime) ou "Manual", com "Precisa de administrador" quando é o caso;
  - **Como achar**: as regras ("Executável excel.exe") ou "Sem regras: não é conferido";
  - **Usado por**: quantas versões publicadas pedem o componente ("Nenhuma", "1 versão", "2 versões");
  - **Situação**: Ativo ou Desativado;
  - para quem gerencia, os ícones **Editar** e, conforme o uso, **Apagar** (ninguém usa) ou **Desativar**/**Reativar** (alguma versão publicada usa).

### O que dá para fazer

- **Novo componente** e **Editar** (mesma janela):
  - **Nome**; a **chave** vem do nome (minúsculas, sem acento, até 64) e não muda depois;
  - **Tipo** e **Descrição** (opcional);
  - **Como achar na máquina**: até 10 regras, cada uma com o tipo e o padrão (até 200 caracteres). Acha se qualquer regra achar. Sem regras, o componente não é conferido e a máquina aparece como Requer intervenção.
    - **Executável**: o nome exato registrado no Windows (ex.: `excel.exe`);
    - **Programa instalado**: expressão regular no nome da lista de programas (ex.: `^Microsoft Office`);
    - **Serviço do Windows**: o nome curto, exato (ex.: `Spooler`);
    - **Driver ODBC**: expressão regular no nome do driver;
    - **Runtime**: a chave do runtime (ex.: `python`);
  - **Instalação**: **Manual** (alguém instala; faltando, a máquina fica como Requer intervenção) ou **Portal Biason instala** (só o que é portátil e assinado pelo Portal), que pede o **Runtime que o Portal instala**;
  - **Instruções** (o que fazer quando falta; aparece na intervenção da máquina), **Origem oficial**, **Licença**, **Atualização**, **Precisa de administrador para instalar** e **Precisa reiniciar depois**;
  - **Onde roda**: o sistema (Windows) e as arquiteturas (`x64`, `x86`, `arm64`; ao menos uma);
  - **Ativo**.
  - A tela confere o mínimo antes de mandar (chave, nome, padrão vazio, runtime quando o Portal instala, arquitetura). O resto o Portal confere: expressão regular que não compila ou que usa o que o Portal não aceita (`(?`, `\1` a `\9`, `\k`, lookaround) volta com a mensagem do Portal no fim da janela, sem fechar.
- **Apagar** (só quando nenhuma versão publicada pede o componente): a janela diz que ele sai do catálogo e que, se uma versão nova pedir a mesma chave, as máquinas aparecem como Requer intervenção até alguém cadastrar de novo. Se o Portal recusar porque passou a ser usado (`409`), a janela oferece **Desativar em vez disso**.
- **Desativar** (componente pedido por versão publicada): a janela diz quantas versões pedem e que ele fica no catálogo como Desativado, com as regras guardadas. **Reativar** volta a valer, com as mesmas regras.

## Quem pode

- **Ver** (`runtimes.ver`, que dá `runtime.read`): mostra o item no menu e abre a tela.
- **Gerenciar** (`runtimes.gerenciar`, que dá `runtime.manage`): é a funcionalidade prevista para cadastrar runtimes.
- Hoje a tela mostra Novo runtime, Nova versão, Publicar, Depreciar e Bloquear para quem abre a tela, e as rotas de runtime no backend só exigem login: não conferem `runtime.read` nem `runtime.manage`.
- **Componentes**: `runtimes.ver` vê a lista (sem Novo componente nem os ícones); `runtimes.gerenciar` cria, edita, desativa e apaga. Aqui o backend confere as duas em cada rota.
- **Python das máquinas**: `runtimes.ver` vê as versões, quem usa e os problemas; `runtimes.gerenciar` prepara, assina (com a senha da chave de conteúdo), descarta, descontinua e reativa. O backend confere em cada rota.
- Admin vê e gerencia tudo.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/runtimes/page.tsx`, `frontend/src/components/runtimes/runtimes-e-componentes.tsx` (as duas abas), `frontend/src/components/runtimes/runtimes-manager.tsx`, `frontend/src/lib/catalog-api.ts`, `frontend/src/lib/catalog-utils.ts`
- Python das máquinas: `frontend/src/components/runtimes/python-das-maquinas.tsx`, `frontend/src/lib/python-das-maquinas.ts`
- Componentes: `frontend/src/components/runtimes/componentes-manager.tsx` (lista, formulário, apagar, desativar), `frontend/src/lib/componentes.ts` (tipos, tipos de regra, conferência mínima, corpo do `POST`/`PUT`)
- API:
  - `GET /runtimes` — lista com as versões.
  - `POST /runtimes` — cria um runtime.
  - `POST /runtimes/{id}/versions` — cria uma versão.
  - `POST /runtime-versions/{id}/publish` — publica.
  - `POST /runtime-versions/{id}/deprecate` — deprecia.
  - `POST /runtime-versions/{id}/block` — bloqueia (com motivo opcional).
  - `GET /agents` — Agents cadastrados, para a aba Agents.
  - `GET /runtimes/python-das-maquinas` (`runtimes.ver`) — `{pasta, assinar_no_portal, versoes: [{chave, versao, situacao, recusa, detalhe, erro_explicado, tamanho, sha256, arquivos, key_id, assinado_em, preparo, descontinuado, automacoes, maquinas}], problemas: [{codigo, python, mensagem, erro_explicado, automacoes, maquinas}]}`; `situacao`: `pronto`, `aguardando_assinatura`, `descontinuado`, `recusado`.
  - `POST /runtimes/python-das-maquinas/preparar` (`runtimes.gerenciar`, multipart `arquivo` + `versao`) — `201` com a versão aguardando assinatura; recusas `{erro, codigo?}`: `409` `JA_PUBLICADA`/`JA_PREPARADA`, `413` grande demais, `422` arquivo ou versão que não confere.
  - `POST /runtimes/python-das-maquinas/{versao}/assinar` `{senha}` (`runtimes.gerenciar`) — a versão pronta. `SEM_CHAVE_NO_PORTAL` retorna `404` sem configuração e `409` se a chave estiver indisponível ou inválida. Outras recusas são `409 CHAVE_DESCONHECIDA`, `422 SENHA_INCORRETA`, `429 MUITAS_TENTATIVAS`, `404 SEM_PREPARO`, `409 HASH_DIFERENTE` e `409` se a assinatura falhar na conferência.
  - `DELETE /runtimes/python-das-maquinas/{versao}/preparo` (`runtimes.gerenciar`) — `204`; assinada: `409 JA_PUBLICADA`.
  - `POST /runtimes/python-das-maquinas/{versao}/descontinuar` `{motivo?}` e `.../reativar` (`runtimes.gerenciar`) — a versão; descontinuar preparo: `409 SEM_ASSINATURA`.
  - `GET /componentes` (`runtimes.ver`) — `[{chave, nome, tipo, descricao, regras [{tipo, padrao}], instalacao, runtime_chave, instrucoes, origem_oficial, licenca, precisa_admin, precisa_reiniciar, politica_de_atualizacao, sistemas, arquiteturas, ativo, criado_em, atualizado_em, usado_por}]`.
  - `POST /componentes` (`runtimes.gerenciar`) — cria (`201`); `422` com a mensagem (regra inválida, chave repetida...).
  - `PUT /componentes/{chave}` (`runtimes.gerenciar`) — a tela manda o componente inteiro (também para desativar e reativar, com `ativo` trocado).
  - `DELETE /componentes/{chave}` (`runtimes.gerenciar`) — `204`; `409` se alguma versão publicada pede o componente.
- Regras no backend:
  - `backend/modules/catalog/api/componentes.py` (rotas dos componentes), `backend/modules/catalog/application/componentes.py`, `backend/modules/catalog/domain/componentes.py` (tipos, regras e a conferência das expressões regulares)
  - `backend/modules/fleet/domain/deteccao.py` (como cada regra acha o componente no inventário) e `backend/modules/fleet/domain/compatibilidade.py` (o que falta vira Requer intervenção ou Compatível com instalação)
  - `backend/modules/catalog/api/python_das_maquinas.py` (rotas do Python das máquinas), `backend/modules/catalog/application/runtimes.py` (listar, preparar, assinar, descontinuar; a pasta `AGENT_RUNTIMES_DIR`), `backend/modules/catalog/infrastructure/runtimes_em_uso.py` (quem usa, de `preparos_de_automacao` e `implantacoes_de_maquina`), `assinar_runtime_no_portal` em `backend/modules/catalog/application/publicacao.py`
  - `backend/modules/catalog/api/routes.py` (rotas)
  - `backend/modules/catalog/application/use_cases/runtimes.py` (chave única, situações, auditoria)
  - `backend/modules/catalog/application/use_cases/versions.py` (publicar automação exige runtime publicado)
  - `backend/modules/catalog/domain/runtime.py`, `backend/modules/catalog/domain/states.py`
  - `backend/modules/dispatch/infrastructure/repositories/sqlalchemy_dispatch.py` (só distribui com runtime publicado)
- Testes de tela: `frontend/e2e/distribuicao.spec.ts` (Componentes: lista, novo com o `422` do Portal, editar, desativar o que está em uso, apagar o que não está, e quem só vê) e `frontend/e2e/python-das-maquinas.spec.ts` (problema, preparar, assinar com senha errada e certa, quem usa, descontinuar e reativar, e quem só vê).
- Testes do backend: `backend/tests/db/test_python_das_maquinas.py` (do arquivo oficial à versão pronta, recusas, auditoria sem a senha, permissões e as regras iguais às da ferramenta do PC).
